"""Long-running Kdroid robot service connecting Waveshare UGV Beast to Supabase."""

from __future__ import annotations

import concurrent.futures
import json
import logging
import math
import os
import queue
import signal
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from kdroid.config import KdroidConfig, config as default_config
from kdroid.local_store import LocalStore, ScoutRecord
from kdroid.sync_to_dashboard import ensure_farm_and_robot, get_supabase_client, sync_one, sync_pending
from kdroid.vlm_parser import is_crop_detected, parse_vlm_response
from kdroid.workflow_trigger import WorkflowResult, WorkflowTrigger

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("kdroid.agent")

VALID_STATES = {
    "IDLE", "DRIVING", "CHECKING", "CAPTURING", "ANALYSING",
    "TURNING", "MANUAL", "BLOCKED", "STOPPED", "ESTOPPED",
}

_SIM_JPEG_BYTES = bytes.fromhex(
    "ffd8ffe000104a46494600010101004800480000ffdb00430003020203020203030303"
    "04030304050805050404050a070706080c0a0c0c0b0a0b0b0d0e12100d0e110e0b0b10"
    "16101113141515150c0f171816141812141514ffc0000b080001000101011100ffc400"
    "14000100000000000000000000000000000009ffc40014100100000000000000000000"
    "000000000000ffda0008010100003f00d2cf20ffd9"
)


def sanitize_drive_value(val: Any) -> Optional[float]:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return max(-1.0, min(1.0, f))


def compute_wheel_speeds(
    x: Any,
    z: Any,
    v_max_db: float,
    w_max_db: float,
    track_width_m: float = 0.17,
    hard_max_wheel_mps: float = 0.35,
    turn_sign: int = 1,
) -> tuple[float, float]:
    sx, sz = sanitize_drive_value(x), sanitize_drive_value(z)
    if sx is None or sz is None or (sx == 0.0 and sz == 0.0):
        return 0.0, 0.0
    v_cap = max(0.0, min(float(v_max_db), float(hard_max_wheel_mps)))
    w_cap = max(0.0, float(w_max_db))
    sign = -1 if int(turn_sign) < 0 else 1
    v_x, w_z = sx * v_cap, sz * w_cap
    left = v_x - sign * w_z * (track_width_m / 2.0)
    right = v_x + sign * w_z * (track_width_m / 2.0)
    limit = min(v_cap, float(hard_max_wheel_mps))
    return round(max(-limit, min(limit, left)), 4), round(max(-limit, min(limit, right)), 4)


def voltage_to_battery_pct(voltage: Any) -> Optional[int]:
    try:
        v = float(voltage)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v) or v <= 0.5:
        return None
    return int(round(max(0.0, min(100.0, ((v - 9.0) / 3.6) * 100.0))))


def claim_command_atomically(supabase: Any, command_id: str) -> bool:
    now_iso = datetime.now(timezone.utc).isoformat()
    res = (
        supabase.table("robot_commands")
        .update({"status": "acked", "updated_at": now_iso})
        .eq("id", command_id)
        .eq("status", "pending")
        .execute()
    )
    return len(getattr(res, "data", None) or []) == 1


@dataclass
class DriveLeaseState:
    last_seq: int = -1
    observed_monotonic: float = 0.0
    lease_ms: int = 600
    x: float = 0.0
    z: float = 0.0


class DriveLeaseTracker:
    def __init__(self) -> None:
        self.state = DriveLeaseState()

    def reset(self) -> None:
        self.state = DriveLeaseState()

    def evaluate_row(self, row: Optional[dict[str, Any]], now_monotonic: float) -> tuple[float, float, str]:
        if not row:
            return 0.0, 0.0, "unreadable_row"
        try:
            seq = int(row.get("seq", -1))
            lease_ms = max(50, int(row.get("lease_ms", 600)))
        except (TypeError, ValueError):
            return 0.0, 0.0, "invalid_row"
        sx, sz = sanitize_drive_value(row.get("x")), sanitize_drive_value(row.get("z"))
        if sx is None or sz is None:
            return 0.0, 0.0, "invalid_intent"
        if seq > self.state.last_seq:
            self.state.last_seq = seq
            self.state.observed_monotonic = now_monotonic
            self.state.lease_ms = lease_ms
            self.state.x, self.state.z = sx, sz
            return (0.0, 0.0, "zero_intent") if (sx == 0.0 and sz == 0.0) else (sx, sz, "active_new_seq")
        if self.state.last_seq < 0:
            return 0.0, 0.0, "no_seq_yet"
        if self.state.x == 0.0 and self.state.z == 0.0:
            return 0.0, 0.0, "zero_intent"
        if (now_monotonic - self.state.observed_monotonic) * 1000.0 > float(self.state.lease_ms):
            return 0.0, 0.0, "lease_expired"
        return self.state.x, self.state.z, "active_lease"


class EventRateLimiter:
    def __init__(self, window_s: float = 10.0) -> None:
        self._window_s = window_s
        self._last_sent: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def should_emit(self, level: str, message: str, now_monotonic: float) -> bool:
        key = (level, message)
        with self._lock:
            prev = self._last_sent.get(key)
            if prev is not None and (now_monotonic - prev) < self._window_s:
                return False
            self._last_sent[key] = now_monotonic
            return True


class SimBaseController:
    def __init__(self, port: str, baud: int) -> None:
        self.port, self.baud = port, baud
        self.commands: list[dict[str, Any]] = []

    def send_command(self, cmd: dict[str, Any]) -> None:
        self.commands.append(cmd)
        if cmd.get("T") == 1:
            logger.info("[SIM base_ctrl] wheels L=%s R=%s", cmd.get("L"), cmd.get("R"))
        elif cmd.get("T") == 133:
            logger.info("[SIM base_ctrl] gimbal pan=%s tilt=%s", cmd.get("X"), cmd.get("Y"))


class SimBeastController:
    def __init__(self, simulate: bool = True) -> None:
        self.simulate = simulate
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="kdroid-sim-"))
        self._frame_count = 0

    def move_forward(self, meters: float) -> None:
        logger.info("[SIM beast] move_forward(%.2fm)", meters)
        time.sleep(0.15)

    def move_backward(self, meters: float) -> None:
        logger.info("[SIM beast] move_backward(%.2fm)", meters)
        time.sleep(0.15)

    def turn_left(self, radians: float) -> None:
        logger.info("[SIM beast] turn_left(%.2frad)", radians)
        time.sleep(0.15)

    def turn_right(self, radians: float) -> None:
        logger.info("[SIM beast] turn_right(%.2frad)", radians)
        time.sleep(0.15)

    def stop(self) -> None:
        logger.info("[SIM beast] stop()")

    def get_frame_path(self, source: str = "remote_edge") -> str:
        self._frame_count += 1
        p = self._tmp_dir / f"sim_frame_{self._frame_count}.jpg"
        p.write_bytes(_SIM_JPEG_BYTES)
        return str(p)


class SimWorkflowTrigger:
    _SAMPLES = [
        {"is_target_crop": True, "status": "healthy", "disease_guess": None, "ripeness": "ripe", "confidence": "high", "notes": "[SIM] Healthy tomato cluster."},
        {"is_target_crop": True, "status": "diseased", "disease_guess": "Early Blight", "ripeness": "unripe", "confidence": "high", "notes": "[SIM] Target spots on lower leaf."},
        {"is_target_crop": False, "status": "not_applicable", "disease_guess": None, "ripeness": "not_applicable", "confidence": "high", "notes": "[SIM] No tomato visible."},
    ]

    def __init__(self) -> None:
        self._idx = 0

    def trigger(self, frame_bytes: bytes, prompt: str | None = None, timeout: float = 25.0) -> WorkflowResult:
        del frame_bytes, timeout
        sample = self._SAMPLES[self._idx % len(self._SAMPLES)]
        self._idx += 1
        return WorkflowResult(run_uuid=f"sim-{uuid.uuid4().hex[:8]}", prompt=prompt or "", triggered_at=time.time(), raw_response=json.dumps(sample))


_TIMEOUT_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="kdroid-io")


def _call_with_timeout(fn: Callable[[], Any], timeout_s: float) -> Any:
    return _TIMEOUT_POOL.submit(fn).result(timeout=timeout_s)


class KdroidAgent:
    def __init__(self, cfg: Optional[KdroidConfig] = None, supabase_client: Any = None, beast: Any = None, base_ctrl: Any = None, trigger: Any = None, store: Optional[LocalStore] = None) -> None:
        self.cfg = cfg or default_config
        self.supabase = supabase_client if supabase_client is not None else get_supabase_client()
        self.store = store or LocalStore(self.cfg.local_data_dir)
        self._serial_lock = threading.Lock()
        self._motion_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._job_queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self._shutdown_event = threading.Event()
        self._stop_event = threading.Event()
        self._estop_latched = False
        self._autodrive_active = False
        self._manual_active = False
        self._state = "IDLE"
        self._last_error: Optional[str] = None
        self._battery_note_logged = False
        self._event_limiter = EventRateLimiter(window_s=10.0)
        self._lease_tracker = DriveLeaseTracker()
        self._turn_toggle = 0
        self._lease_expired_logged = False
        self.beast = beast or self._build_beast()
        self.base_ctrl = base_ctrl or self._build_base_ctrl()
        self.trigger = trigger or self._build_trigger()
        self._threads: list[threading.Thread] = []

    def _build_beast(self) -> Any:
        if self.cfg.sim:
            return SimBeastController(simulate=True)
        from kdroid.robot_control import BeastController
        return BeastController(simulate=False)

    def _build_base_ctrl(self) -> Any:
        if self.cfg.sim or self.cfg.dry_motors:
            return SimBaseController(self.cfg.base_serial_port, 115200)
        if self.cfg.ugv_rpi_path not in sys.path:
            sys.path.insert(0, self.cfg.ugv_rpi_path)
        from base_ctrl import BaseController
        return BaseController(self.cfg.base_serial_port, 115200)

    def _build_trigger(self) -> Any:
        return SimWorkflowTrigger() if self.cfg.sim else WorkflowTrigger()

    @property
    def state(self) -> str:
        with self._state_lock:
            return self._state

    @state.setter
    def state(self, value: str) -> None:
        if value not in VALID_STATES:
            raise ValueError(f"Invalid state: {value}")
        with self._state_lock:
            self._state = value

    def _send_serial(self, payload: dict[str, Any]) -> None:
        if self.cfg.dry_motors and not self.cfg.sim:
            logger.info("[DRY_MOTORS] serial=%s", payload)
            return
        with self._serial_lock:
            self.base_ctrl.send_command(payload)

    def zero_motors(self, repeats: int = 1, interval_s: float = 0.05) -> None:
        for i in range(max(1, repeats)):
            try:
                self._send_serial({"T": 1, "L": 0, "R": 0})
            except Exception as exc:
                logger.warning("Failed to zero serial motors: %s", exc)
            if i < repeats - 1:
                time.sleep(interval_s)

    def point_gimbal(self, pan: float, tilt: float) -> None:
        self._send_serial({"T": 133, "X": pan, "Y": tilt, "SPD": 0, "ACC": 0})

    def _beast_move_forward(self, meters: float) -> None:
        if self._estop_latched or self._stop_event.is_set():
            return
        if self.cfg.dry_motors and not self.cfg.sim:
            logger.info("[DRY_MOTORS] beast.move_forward(%.2fm)", meters)
            time.sleep(0.1)
            return
        self.beast.move_forward(meters)

    def _beast_turn(self, direction: str, radians: float) -> None:
        if self._estop_latched or self._stop_event.is_set():
            return
        if self.cfg.dry_motors and not self.cfg.sim:
            logger.info("[DRY_MOTORS] beast.turn_%s(%.2frad)", direction, radians)
            time.sleep(0.1)
            return
        (self.beast.turn_left if direction == "left" else self.beast.turn_right)(radians)

    def _beast_stop(self) -> None:
        if self.cfg.dry_motors and not self.cfg.sim:
            logger.info("[DRY_MOTORS] beast.stop()")
            return
        try:
            self.beast.stop()
        except Exception as exc:
            logger.warning("beast.stop() failed: %s", exc)

    def read_battery_pct(self) -> Optional[int]:
        if self.cfg.sim:
            return 92
        for attr in ("base_data", "info", "feedback", "status_data"):
            data = getattr(self.base_ctrl, attr, None)
            if isinstance(data, dict):
                for key in ("v", "voltage", "battery_v", "bat_v"):
                    if key in data:
                        pct = voltage_to_battery_pct(data[key])
                        if pct is not None:
                            return pct
        for key in ("voltage", "battery_voltage"):
            pct = voltage_to_battery_pct(getattr(self.base_ctrl, key, None))
            if pct is not None:
                return pct
        if not self._battery_note_logged:
            self._battery_note_logged = True
            logger.info("Battery voltage unavailable from base_ctrl; reporting None.")
        return None

    def log_event(self, level: str, message: str) -> None:
        lvl = level if level in ("info", "warn", "error") else "info"
        if not self._event_limiter.should_emit(lvl, message, time.monotonic()):
            return
        logger.info("event [%s]: %s", lvl, message)
        if self.supabase:
            try:
                _call_with_timeout(lambda: self.supabase.table("robot_events").insert({"robot_id": self.cfg.robot_id, "level": lvl, "message": message[:500]}).execute(), 5.0)
            except Exception as exc:
                logger.warning("Failed to insert robot_event: %s", exc)

    def send_heartbeat(self) -> bool:
        if not self.supabase:
            return False
        payload = {
            "robot_id": self.cfg.robot_id,
            "name": "Kdroid #1",
            "farm_id": self.cfg.farm_id,
            "last_seen_at": datetime.now(timezone.utc).isoformat(),
            "state": self.state,
            "battery_pct": self.read_battery_pct(),
            "last_error": self._last_error,
        }
        try:
            _call_with_timeout(lambda: self.supabase.table("robots").upsert(payload, on_conflict="robot_id").execute(), 5.0)
            return True
        except Exception as exc:
            logger.warning("Heartbeat failed: %s", exc)
            return False

    def _update_command(self, cmd_id: str, status: Optional[str] = None, stage: Optional[str] = None, result: Optional[str] = None) -> None:
        if not self.supabase:
            return
        patch: dict[str, Any] = {"updated_at": datetime.now(timezone.utc).isoformat()}
        if status is not None:
            patch["status"] = status
        if stage is not None:
            patch["stage"] = stage
        if result is not None:
            patch["result"] = result
        try:
            _call_with_timeout(lambda: self.supabase.table("robot_commands").update(patch).eq("id", cmd_id).execute(), 5.0)
        except Exception as exc:
            logger.warning("Failed updating command %s: %s", cmd_id, exc)

    def _handle_motion_exception(self, context: str, exc: Exception) -> None:
        self.zero_motors()
        self._beast_stop()
        self._autodrive_active = False
        self._manual_active = False
        if not self._estop_latched:
            self.state = "STOPPED"
        self._last_error = f"Motion error ({context}): {exc}"[:300]
        self.log_event("error", self._last_error)

    def _capture_and_classify(self) -> tuple[str, bytes, dict[str, Any]]:
        frame_path = _call_with_timeout(lambda: self.beast.get_frame_path(source="remote_edge"), 20.0)
        with open(frame_path, "rb") as f:
            frame_bytes = f.read()
        last_err: Optional[Exception] = None
        for _ in range(2):
            try:
                res = _call_with_timeout(lambda: self.trigger.trigger(frame_bytes, timeout=25.0), 26.0)
                return frame_path, frame_bytes, parse_vlm_response(res.raw_response)
            except Exception as exc:
                last_err = exc
        raise RuntimeError(f"Classification failed after retry: {last_err}")

    def _save_and_sync_record(self, frame_path: str, parsed: dict[str, Any], command_id: Optional[str] = None, scout_run_id: Optional[str] = None, seq: Optional[int] = None, distance_m: Optional[float] = None) -> tuple[ScoutRecord, bool]:
        capture_id = self.store.new_capture_id()
        saved_image = self.store.save_image(capture_id, frame_path)
        detected = is_crop_detected(parsed)
        record = ScoutRecord(
            capture_id=capture_id,
            timestamp=time.time(),
            row=None,
            plant_index=None,
            crop=self.cfg.crop_name,
            status=str(parsed.get("status", "not_applicable" if not detected else "healthy")),
            disease_guess=parsed.get("disease_guess"),
            ripeness=str(parsed.get("ripeness", "not_applicable")),
            confidence=str(parsed.get("confidence", "low")),
            notes=str(parsed.get("notes", "")),
            image_path=saved_image,
            command_id=command_id,
            scout_run_id=scout_run_id,
            seq=seq,
            distance_m=distance_m,
            is_target_crop=detected,
        )
        self.store.save_result(record)
        return record, sync_one(record, supabase=self.supabase, store=self.store)

    def trigger_estop(self, cmd_id: Optional[str] = None) -> None:
        self._estop_latched = True
        self._stop_event.set()
        self._autodrive_active = False
        self._manual_active = False
        self.zero_motors(repeats=3, interval_s=0.05)
        self._beast_stop()
        self.state = "ESTOPPED"
        self._last_error = "Emergency stop latched"
        self.send_heartbeat()
        self.log_event("warn", "Emergency stop latched")
        if cmd_id:
            self._update_command(cmd_id, status="done", result="ESTOPPED")

    def trigger_stop(self, cmd_id: Optional[str] = None, reason: str = "Stop requested") -> None:
        self._stop_event.set()
        self._autodrive_active = False
        self._manual_active = False
        self.zero_motors()
        self._beast_stop()
        if not self._estop_latched:
            self.state = "STOPPED"
            self.send_heartbeat()
        self.log_event("info", reason)
        if cmd_id:
            self._update_command(cmd_id, status="done", result="STOPPED")

    def _run_snap_and_classify(self, cmd_id: str) -> None:
        t0 = time.monotonic()
        if self._estop_latched:
            self._update_command(cmd_id, status="failed", result="Robot is ESTOPPED")
            return
        if self._manual_active or self.state == "MANUAL":
            self._update_command(cmd_id, status="failed", result="Exit test drive first")
            return
        if self._autodrive_active:
            self._update_command(cmd_id, status="failed", result="Stop autodrive first")
            return
        with self._motion_lock:
            try:
                self.state = "CAPTURING"
                self._update_command(cmd_id, stage="capturing")
                self.point_gimbal(0, 0)
                frame_path = _call_with_timeout(lambda: self.beast.get_frame_path(source="remote_edge"), 20.0)
                with open(frame_path, "rb") as f:
                    frame_bytes = f.read()
                self.state = "ANALYSING"
                self._update_command(cmd_id, stage="analysing")
                last_err: Optional[Exception] = None
                parsed: Optional[dict[str, Any]] = None
                for _ in range(2):
                    try:
                        res = _call_with_timeout(lambda: self.trigger.trigger(frame_bytes, timeout=25.0), 26.0)
                        parsed = parse_vlm_response(res.raw_response)
                        break
                    except Exception as exc:
                        last_err = exc
                if parsed is None:
                    raise RuntimeError(f"Model classification failed: {last_err}")
                self._update_command(cmd_id, stage="syncing")
                record, synced = self._save_and_sync_record(frame_path=frame_path, parsed=parsed, command_id=cmd_id)
                elapsed = time.monotonic() - t0
                if not synced:
                    self._update_command(cmd_id, status="failed", stage="syncing", result="Saved locally; Supabase sync failed")
                    self.log_event("warn", f"Snap {record.capture_id} sync failed ({elapsed:.1f}s)")
                else:
                    self._update_command(cmd_id, status="done", stage="syncing", result=record.capture_id)
                    self.log_event("info", f"Snap {record.capture_id}: {record.status} ({elapsed:.1f}s)")
                threading.Thread(target=sync_pending, kwargs={"supabase": self.supabase, "store": self.store}, daemon=True).start()
            except Exception as exc:
                self._handle_motion_exception("snap_and_classify", exc)
                self._update_command(cmd_id, status="failed", result=str(exc)[:180])
            finally:
                if not self._estop_latched:
                    self.state = "IDLE"
                    self.send_heartbeat()

    def _check_optional_obstacle(self) -> bool:
        if not self.cfg.use_depth_check:
            return False
        try:
            import depth_check  # type: ignore[import-not-found]
        except ImportError:
            self.log_event("warn", "USE_DEPTH_CHECK=1 set, but depth_check.py not found; skipping")
            return False
        fn = getattr(depth_check, "is_blocked", None) or getattr(depth_check, "check", None)
        return bool(callable(fn) and fn())

    def _choose_turn_direction(self) -> str:
        if self.cfg.turn_direction in ("left", "right"):
            return self.cfg.turn_direction
        d = "left" if (self._turn_toggle % 2 == 0) else "right"
        self._turn_toggle += 1
        return d

    def _run_autodrive(self, cmd_id: str) -> None:
        if self._estop_latched:
            self._update_command(cmd_id, status="failed", result="Robot is ESTOPPED")
            return
        if self._manual_active or self.state == "MANUAL":
            self._update_command(cmd_id, status="failed", result="Exit test drive first")
            return
        if self._autodrive_active:
            self._update_command(cmd_id, status="failed", result="Autodrive already running")
            return
        with self._motion_lock:
            self._stop_event.clear()
            self._autodrive_active = True
            run_id = f"run-{uuid.uuid4().hex[:6]}"
            self._update_command(cmd_id, status="done", result=run_id)
            self.log_event("info", f"Autodrive started ({run_id})")
            start_t, seq, distance_m, errs = time.monotonic(), 0, 0.0, 0
            try:
                while not self._shutdown_event.is_set() and not self._stop_event.is_set() and not self._estop_latched:
                    if (time.monotonic() - start_t) >= self.cfg.autodrive_max_runtime_s or seq >= self.cfg.max_captures_per_run:
                        break
                    self.state = "DRIVING"
                    driven = 0.0
                    while driven < self.cfg.drive_distance_m and not self._stop_event.is_set() and not self._estop_latched:
                        if self._check_optional_obstacle():
                            self.state = "BLOCKED"
                            self.log_event("warn", "Close obstacle detected — waiting 3s")
                            self._stop_event.wait(3.0)
                            self.state = "DRIVING"
                            continue
                        burst = min(self.cfg.drive_burst_m, self.cfg.drive_distance_m - driven)
                        self._beast_move_forward(burst)
                        driven += burst
                        distance_m = round(distance_m + burst, 3)
                    if self._stop_event.is_set() or self._estop_latched:
                        break
                    self._beast_stop()
                    self.state = "CHECKING"
                    hit: Optional[tuple[str, dict[str, Any]]] = None
                    try:
                        for pan, tilt in self.cfg.check_angles:
                            if self._stop_event.is_set() or self._estop_latched:
                                break
                            self.point_gimbal(pan, tilt)
                            time.sleep(0.5)
                            frame_path, _bytes, parsed = self._capture_and_classify()
                            if is_crop_detected(parsed):
                                hit = (frame_path, parsed)
                                break
                        self.point_gimbal(0, 0)
                        errs = 0
                    except Exception as exc:
                        errs += 1
                        self.log_event("warn", f"Autodrive check error ({errs}/3): {exc}")
                        if errs >= 3:
                            self._last_error = f"Autodrive aborted after 3 consecutive errors: {exc}"[:300]
                            self.log_event("error", self._last_error)
                            break
                        continue
                    if self._stop_event.is_set() or self._estop_latched:
                        break
                    if hit is not None:
                        frame_path, parsed = hit
                        self.state = "CAPTURING"
                        self.state = "ANALYSING"
                        seq += 1
                        record, _ = self._save_and_sync_record(frame_path=frame_path, parsed=parsed, scout_run_id=run_id, seq=seq, distance_m=distance_m)
                        self.log_event("info", f"{self.cfg.crop_name.capitalize()}: {record.status}, {record.confidence} confidence")
                        if not self._stop_event.is_set() and not self._estop_latched and self.cfg.spacing_m > 0:
                            self.state = "DRIVING"
                            self._beast_move_forward(self.cfg.spacing_m)
                            distance_m = round(distance_m + self.cfg.spacing_m, 3)
                    else:
                        self.state = "TURNING"
                        self._beast_turn(self._choose_turn_direction(), self.cfg.turn_rad)
            except Exception as exc:
                self._handle_motion_exception("deploy_autodrive", exc)
            finally:
                self._autodrive_active = False
                self._beast_stop()
                self.zero_motors()
                try:
                    self.point_gimbal(0, 0)
                except Exception:
                    pass
                if not self._estop_latched:
                    self.state = "STOPPED"
                    self.send_heartbeat()
                    self._shutdown_event.wait(2.0)
                    if not self._estop_latched and not self._manual_active and not self._autodrive_active:
                        self.state = "IDLE"
                        self.send_heartbeat()

    def _run_test_drive_start(self, cmd_id: str) -> None:
        if self._estop_latched:
            self._update_command(cmd_id, status="failed", result="Robot is ESTOPPED")
            return
        if self._autodrive_active:
            self._update_command(cmd_id, status="failed", result="Stop autodrive first")
            return
        self._stop_event.clear()
        self._lease_tracker.reset()
        self._lease_expired_logged = False
        existing_row = self._fetch_drive_row()
        if existing_row and "seq" in existing_row:
            try:
                self._lease_tracker.state.last_seq = int(existing_row["seq"])
            except (TypeError, ValueError):
                pass
        self._manual_active = True
        self.state = "MANUAL"
        self.zero_motors()
        self.send_heartbeat()
        self.log_event("info", "Entered MANUAL test drive")
        self._update_command(cmd_id, status="done", result="MANUAL")

    def _run_clear_estop(self, cmd_id: str) -> None:
        self._estop_latched = False
        self._stop_event.clear()
        self._last_error = None
        self.zero_motors()
        self.state = "IDLE"
        self.send_heartbeat()
        self.log_event("info", "Emergency stop cleared")
        self._update_command(cmd_id, status="done", result="IDLE")

    def handle_immediate_command(self, cmd: dict[str, Any]) -> bool:
        name, cmd_id = cmd.get("command"), str(cmd["id"])
        if name == "estop":
            self.trigger_estop(cmd_id=cmd_id)
            return True
        if name == "stop":
            self.trigger_stop(cmd_id=cmd_id, reason="Stop executed")
            return True
        if name == "test_drive_stop":
            self._manual_active = False
            self._lease_tracker.reset()
            self.zero_motors()
            if not self._estop_latched:
                self.state = "IDLE"
                self.send_heartbeat()
            self.log_event("info", "Exited MANUAL test drive")
            self._update_command(cmd_id, status="done", result="IDLE")
            return True
        return False

    def _heartbeat_loop(self) -> None:
        while not self._shutdown_event.is_set():
            self.send_heartbeat()
            self._shutdown_event.wait(5.0)

    def _poller_loop(self) -> None:
        last_ok, comms_lost_logged = time.monotonic(), False
        while not self._shutdown_event.is_set():
            if self.supabase:
                try:
                    res = _call_with_timeout(
                        lambda: self.supabase.table("robot_commands")
                        .select("id, command, payload, created_at")
                        .eq("robot_id", self.cfg.robot_id)
                        .eq("status", "pending")
                        .order("created_at", desc=False)
                        .limit(5)
                        .execute(),
                        5.0,
                    )
                    last_ok = time.monotonic()
                    if comms_lost_logged:
                        comms_lost_logged = False
                        self.log_event("info", "Supabase connectivity restored")
                    for cmd in (getattr(res, "data", None) or []):
                        if claim_command_atomically(self.supabase, str(cmd["id"])):
                            if not self.handle_immediate_command(cmd):
                                self._job_queue.put(cmd)
                except Exception as exc:
                    elapsed_lost = time.monotonic() - last_ok
                    logger.warning("Command poll failed (%.1fs): %s", elapsed_lost, exc)
                    if self._autodrive_active and elapsed_lost >= self.cfg.comms_loss_stop_s and not comms_lost_logged:
                        comms_lost_logged = True
                        self._last_error = f"Comms lost for {elapsed_lost:.0f}s during autodrive"
                        self.trigger_stop(reason=self._last_error)
            self._shutdown_event.wait(1.0)

    def _executor_loop(self) -> None:
        while not self._shutdown_event.is_set():
            try:
                cmd = self._job_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            cmd_id, name = str(cmd["id"]), cmd.get("command")
            try:
                if name == "clear_estop":
                    self._run_clear_estop(cmd_id)
                elif name == "snap_and_classify":
                    self._run_snap_and_classify(cmd_id)
                elif name == "deploy_autodrive":
                    self._run_autodrive(cmd_id)
                elif name == "test_drive_start":
                    self._run_test_drive_start(cmd_id)
                else:
                    self._update_command(cmd_id, status="failed", result=f"Unsupported command: {name}")
            except Exception as exc:
                self._handle_motion_exception(str(name), exc)
                self._update_command(cmd_id, status="failed", result=str(exc)[:180])

    def _fetch_drive_row(self) -> Optional[dict[str, Any]]:
        if not self.supabase:
            return None
        try:
            res = _call_with_timeout(lambda: self.supabase.table("robot_drive").select("x, z, seq, lease_ms").eq("robot_id", self.cfg.robot_id).maybe_single().execute(), 5.0)
            return getattr(res, "data", None)
        except Exception:
            return None

    def _fetch_drive_caps(self, fallback: tuple[float, float]) -> tuple[float, float]:
        if not self.supabase:
            return fallback
        try:
            res = _call_with_timeout(lambda: self.supabase.table("demo_settings").select("test_drive_max_mps, test_drive_max_rad_s").eq("id", 1).maybe_single().execute(), 5.0)
            data = getattr(res, "data", None)
            if isinstance(data, dict):
                return float(data.get("test_drive_max_mps", fallback[0])), float(data.get("test_drive_max_rad_s", fallback[1]))
        except Exception:
            pass
        return fallback

    def _test_drive_loop(self) -> None:
        v_max, w_max = 0.2, 0.8
        last_row_read, last_caps_read, last_row = 0.0, 0.0, None
        while not self._shutdown_event.is_set():
            if not self._manual_active or self._estop_latched or self.state != "MANUAL":
                self._shutdown_event.wait(0.1)
                continue
            now = time.monotonic()
            if (now - last_caps_read) >= 5.0:
                v_max, w_max = self._fetch_drive_caps((v_max, w_max))
                last_caps_read = now
            if (now - last_row_read) >= 0.16:
                last_row = self._fetch_drive_row()
                last_row_read = now
            x, z, reason = self._lease_tracker.evaluate_row(last_row, now)
            if x == 0.0 and z == 0.0:
                if reason == "lease_expired" and not self._lease_expired_logged:
                    self._lease_expired_logged = True
                    self.log_event("info", "Manual drive lease expired — halting motors")
                self.zero_motors()
            else:
                self._lease_expired_logged = False
                left, right = compute_wheel_speeds(x, z, v_max, w_max, self.cfg.track_width_m, self.cfg.hard_max_wheel_mps, self.cfg.turn_sign)
                try:
                    self._send_serial({"T": 1, "L": left, "R": right})
                except Exception as exc:
                    self._handle_motion_exception("test_drive", exc)
            self._shutdown_event.wait(0.1)

    def start(self) -> None:
        logger.info("Starting kdroid-agent (robot=%s farm=%s sim=%s dry_motors=%s)", self.cfg.robot_id, self.cfg.farm_id, self.cfg.sim, self.cfg.dry_motors)
        self.zero_motors()
        if self.supabase:
            try:
                ensure_farm_and_robot(self.supabase, self.cfg.farm_id, self.cfg.robot_id)
            except Exception as exc:
                logger.warning("Startup farm/robot upsert warning: %s", exc)
        self.send_heartbeat()
        for name, fn in [("heartbeat", self._heartbeat_loop), ("poller", self._poller_loop), ("executor", self._executor_loop), ("test_drive", self._test_drive_loop)]:
            t = threading.Thread(target=fn, name=f"kdroid-{name}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop_event.set()
        self._manual_active = False
        self._autodrive_active = False
        self._shutdown_event.set()
        self.zero_motors()
        self._beast_stop()


def main() -> None:
    agent = KdroidAgent()

    def _on_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s; exiting safely.", signum)
        agent.stop()

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    agent.start()
    try:
        while not agent._shutdown_event.is_set():
            time.sleep(0.5)
    finally:
        agent.stop()


if __name__ == "__main__":
    main()
