from __future__ import annotations

import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _install_missing_optional_stubs() -> None:
    if "dotenv" not in sys.modules:
        dotenv_stub = types.ModuleType("dotenv")
        dotenv_stub.load_dotenv = lambda *a, **kw: False
        sys.modules["dotenv"] = dotenv_stub
    if "requests" not in sys.modules:
        req_stub = types.ModuleType("requests")
        req_stub.RequestException = Exception
        req_stub.head = lambda *a, **kw: None
        req_stub.Session = lambda: types.SimpleNamespace(headers={}, post=lambda *a, **kw: None)
        sys.modules["requests"] = req_stub
    if "supabase" not in sys.modules:
        sb_stub = types.ModuleType("supabase")
        sb_stub.Client = object
        sb_stub.create_client = lambda *a, **kw: None
        sys.modules["supabase"] = sb_stub


_install_missing_optional_stubs()

from kdroid.agent import (  # noqa: E402
    DriveLeaseTracker,
    KdroidAgent,
    SimBaseController,
    SimBeastController,
    SimWorkflowTrigger,
    claim_command_atomically,
    compute_wheel_speeds,
)
from kdroid.config import KdroidConfig  # noqa: E402
from kdroid.local_store import LocalStore, ScoutRecord  # noqa: E402
from kdroid.vlm_parser import is_crop_detected, map_status_for_dashboard  # noqa: E402


class _Response:
    def __init__(self, data):
        self.data = data


class FakeSupabase:
    def __init__(self):
        self.lock = threading.Lock()
        self.commands = {}
        self.robots = {}
        self.events = []

    def table(self, name: str):
        return _FakeTable(self, name)


class _FakeTable:
    def __init__(self, db: FakeSupabase, name: str):
        self.db = db
        self.name = name
        self._op = None
        self._payload = None
        self._filters = []
        self._on_conflict = None

    def select(self, *_cols):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def upsert(self, payload, on_conflict=None, ignore_duplicates=False):
        self._op = "upsert"
        self._payload = payload
        self._on_conflict = on_conflict
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def execute(self):
        with self.db.lock:
            if self.name == "robot_commands" and self._op == "update":
                updated = []
                for cmd in self.db.commands.values():
                    if all(cmd.get(c) == v for c, v in self._filters):
                        cmd.update(self._payload)
                        updated.append(dict(cmd))
                return _Response(updated)
            if self.name == "robot_events" and self._op == "insert":
                self.db.events.append(dict(self._payload))
                return _Response([self._payload])
            if self.name == "robots" and self._op == "upsert":
                rid = self._payload["robot_id"]
                self.db.robots[rid] = dict(self._payload)
                return _Response([self._payload])
            return _Response([])


class AgentCoreTests(unittest.TestCase):
    def _make_agent(self, tmpdir: str, fake_db: FakeSupabase | None = None):
        cfg = KdroidConfig(
            robot_id="kdroid-1",
            farm_id="green-valley",
            crop_name="tomato",
            drive_distance_m=0.2,
            drive_burst_m=0.2,
            spacing_m=0.1,
            turn_rad=0.4,
            check_angles_raw="0:0",
            autodrive_max_runtime_s=5.0,
            max_captures_per_run=1,
            sim=True,
            dry_motors=False,
            local_data_dir=tmpdir,
        )
        db = fake_db or FakeSupabase()
        base = SimBaseController("/dev/ttyAMA0", 115200)
        beast = SimBeastController(simulate=True)
        trigger = SimWorkflowTrigger()
        store = LocalStore(tmpdir)
        agent = KdroidAgent(cfg=cfg, supabase_client=db, beast=beast, base_ctrl=base, trigger=trigger, store=store)
        return agent, db, base, beast

    def test_command_claim_atomic_single_winner(self):
        db = FakeSupabase()
        db.commands["cmd-1"] = {"id": "cmd-1", "status": "pending", "command": "snap_and_classify"}
        self.assertTrue(claim_command_atomically(db, "cmd-1"))
        self.assertFalse(claim_command_atomically(db, "cmd-1"))
        self.assertEqual(db.commands["cmd-1"]["status"], "acked")

    def test_drive_lease_expires_and_seq_monotonic(self):
        tracker = DriveLeaseTracker()
        self.assertEqual(tracker.evaluate_row({"x": 0.6, "z": 0.0, "seq": 1, "lease_ms": 600}, 10.0), (0.6, 0.0, "active_new_seq"))
        self.assertEqual(tracker.evaluate_row({"x": 0.6, "z": 0.0, "seq": 1, "lease_ms": 600}, 10.4), (0.6, 0.0, "active_lease"))
        self.assertEqual(tracker.evaluate_row({"x": 0.6, "z": 0.0, "seq": 1, "lease_ms": 600}, 10.7), (0.0, 0.0, "lease_expired"))
        self.assertEqual(tracker.evaluate_row({"x": 0.8, "z": 0.0, "seq": 0, "lease_ms": 600}, 10.8), (0.0, 0.0, "lease_expired"))

    def test_estop_latch_rejects_motion_until_cleared(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            agent, db, base, _ = self._make_agent(tmpdir)
            db.commands["e1"] = {"id": "e1", "status": "acked", "command": "estop"}
            db.commands["s1"] = {"id": "s1", "status": "acked", "command": "snap_and_classify"}
            db.commands["c1"] = {"id": "c1", "status": "acked", "command": "clear_estop"}
            agent.handle_immediate_command(db.commands["e1"])
            self.assertEqual(agent.state, "ESTOPPED")
            self.assertEqual(base.commands[-1], {"T": 1, "L": 0, "R": 0})
            agent._run_snap_and_classify("s1")
            self.assertEqual(db.commands["s1"]["status"], "failed")
            agent._run_clear_estop("c1")
            self.assertEqual(agent.state, "IDLE")
            self.assertEqual(db.commands["c1"]["status"], "done")

    def test_autodrive_branches_on_target_crop_vs_non_target(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            agent, db, _, _ = self._make_agent(tmpdir)
            turns: list[str] = []
            agent.beast.turn_left = lambda r: turns.append(f"left:{r}")
            agent.beast.turn_right = lambda r: turns.append(f"right:{r}")
            responses = [
                {"is_target_crop": False, "status": "not_applicable", "ripeness": "not_applicable", "confidence": "high", "notes": "No crop"},
                {"is_target_crop": True, "status": "healthy", "ripeness": "ripe", "confidence": "high", "notes": "Tomato found"},
            ]
            with patch("kdroid.agent.sync_one", return_value=True):
                agent.trigger.trigger = lambda *a, **kw: types.SimpleNamespace(
                    run_uuid="r", prompt="", triggered_at=0.0, raw_response=__import__("json").dumps(responses.pop(0))
                )
                db.commands["a1"] = {"id": "a1", "status": "acked", "command": "deploy_autodrive"}
                agent._run_autodrive("a1")
            self.assertEqual(len(turns), 1)
            self.assertEqual(db.commands["a1"]["status"], "done")
            self.assertEqual(len(list((Path(tmpdir) / "results").glob("*.json"))), 1)

    def test_wheel_math_clamps_and_rejects_nan(self):
        self.assertEqual(compute_wheel_speeds("nan", 0.5, 0.2, 0.8), (0.0, 0.0))
        self.assertEqual(compute_wheel_speeds(2.0, 0.0, 0.5, 0.8, hard_max_wheel_mps=0.35), (0.35, 0.35))
        left_pos, right_pos = compute_wheel_speeds(0.0, 1.0, 0.2, 0.8, track_width_m=0.17, turn_sign=1)
        self.assertLess(left_pos, 0.0)
        self.assertGreater(right_pos, 0.0)
        left_neg, right_neg = compute_wheel_speeds(0.0, 1.0, 0.2, 0.8, track_width_m=0.17, turn_sign=-1)
        self.assertEqual((left_neg, right_neg), (right_pos, left_pos))

    def test_scout_record_backward_compat_and_status_mapping(self):
        legacy = {
            "capture_id": "1700000-abc123",
            "timestamp": 1700000000.0,
            "row": 1,
            "plant_index": 2,
            "crop": "tomato",
            "status": "not_applicable",
            "disease_guess": None,
            "ripeness": "not_applicable",
            "confidence": "high",
            "notes": "Old record",
            "unknown_future_field": "ignored",
        }
        rec = ScoutRecord.from_dict(legacy)
        self.assertIsNone(rec.command_id)
        self.assertEqual(map_status_for_dashboard(rec.status, is_target_crop=False), "not_target")
        self.assertFalse(is_crop_detected({"is_target_crop": False, "status": "not_applicable"}))


if __name__ == "__main__":
    unittest.main()
