"""
Autonomous scouting loop: moves forward in small increments, checks each
frame for a known AprilTag waypoint, and on arrival SEARCHES for the target
crop by panning the camera through a few angles (rather than one blind
capture) before committing to a final result -- then triggers the full
capture -> classify -> save pipeline.

This is a straight-line "landmark scavenger hunt," not real SLAM/path
planning -- see docs/ARCHITECTURE.md and session_notes.md for why. The
robot has no notion of position; it just reacts to tags as they appear.

Camera pan/tilt uses CMD_GIMBAL_CTRL_SIMPLE ({"T":133,"X":...,"Y":...}),
confirmed from ugv_rpi's own JSON Command Set docs. Sent via direct serial
through base_ctrl.py's BaseController -- the same proven, tested channel
gamepad_control.py already uses for movement -- NOT through Cyberwave's
SDK/twin (no gimbal method on BeastController has been built or tested;
don't guess at one under demo-day time pressure).

Usage:
    python scripts/run_scout_loop.py
"""
from __future__ import annotations

import json
import sys
import time

import cv2

from kdroid.config import config
from kdroid.local_store import LocalStore, ScoutRecord
from kdroid.robot_control import BeastController
from kdroid.waypoint_manager import WaypointManager
from kdroid.workflow_trigger import WorkflowTrigger
from kdroid.sync_to_dashboard import sync_pending

sys.path.insert(0, "/home/ws/ugv_rpi")  # base_ctrl.py lives here, not in Kdroid
from base_ctrl import BaseController

# --- Route definition ---------------------------------------------------
# TODO: expand as you stake more tags in the field. tag_id must match
# what you printed/registered with the AprilTag generator.
ROUTE = [
    {"tag_id": 1, "row": 1, "plant_index": 1},
]

MOVE_STEP_M = 0.1
MAX_ITERATIONS = 20        # kept low for a cautious first real run
MAX_RUNTIME_S = 600

# --- Camera search behavior ----------------------------------------------
# (pan, tilt) degrees to try at each waypoint, in order. Stops early the
# moment the target crop is confirmed present.
CAM_SEARCH_ANGLES = [(0, 0), (-30, 10), (30, 10), (0, 20)]


def parse_vlm_response(raw_text: str) -> dict:
    try:
        start = raw_text.index("{")
        end = raw_text.rindex("}") + 1
        return json.loads(raw_text[start:end])
    except (ValueError, Exception):
        return {
            "status": "unknown",
            "disease_guess": None,
            "ripeness": "not_applicable",
            "confidence": "low",
            "notes": f"Could not parse model response: {raw_text[:200]}",
        }


def point_camera(serial_base: BaseController, pan: float, tilt: float) -> None:
    """CMD_GIMBAL_CTRL_SIMPLE -- confirmed command shape from ugv_rpi's
    JSON Command Set docs. X: -180..180 (horizontal), Y: -30..90
    (vertical). SPD/ACC 0 = fastest."""
    serial_base.send_command({"T": 133, "X": pan, "Y": tilt, "SPD": 0, "ACC": 0})


def inspect_at_waypoint(beast, serial_base, trigger, store, waypoint) -> None:
    """
    Searches for the target crop by panning through CAM_SEARCH_ANGLES,
    stopping early once found (status != "not_applicable"). If nothing is
    found after every angle, saves the last attempt anyway -- an honest
    "not_applicable" result is still useful, nothing is silently dropped.
    """
    print(f"  Arrived at row={waypoint.row} plant={waypoint.plant_index} "
          f"(tag {waypoint.tag_id}) -- searching for crop...")

    beast.stop()

    best_parsed = None
    best_frame_path = None
    found = False

    for i, (pan, tilt) in enumerate(CAM_SEARCH_ANGLES):
        point_camera(serial_base, pan, tilt)
        time.sleep(0.5)  # give the gimbal a moment to actually move before capturing

        print(f"    [{i+1}/{len(CAM_SEARCH_ANGLES)}] checking pan={pan} tilt={tilt}...")

        frame_path = beast.get_frame_path(source="remote_edge")
        with open(frame_path, "rb") as f:
            frame_bytes = f.read()

        result = trigger.trigger(frame_bytes)
        parsed = parse_vlm_response(result.raw_response)

        best_parsed, best_frame_path = parsed, frame_path

        if parsed.get("status") != "not_applicable":
            print(f"    Found it: {parsed.get('status')} / {parsed.get('ripeness')}")
            found = True
            break

    if not found:
        print("    No fruit found after full search -- saving last attempt.")

    # Return camera to forward-facing default before resuming movement.
    point_camera(serial_base, 0, 0)

    capture_id = store.new_capture_id()
    saved_image_path = store.save_image(capture_id, best_frame_path)

    record = ScoutRecord(
        capture_id=capture_id,
        timestamp=time.time(),
        row=waypoint.row,
        plant_index=waypoint.plant_index,
        crop=config.crop_name,
        status=best_parsed.get("status", "unknown"),
        disease_guess=best_parsed.get("disease_guess"),
        ripeness=best_parsed.get("ripeness", "not_applicable"),
        confidence=best_parsed.get("confidence", "low"),
        notes=best_parsed.get("notes", ""),
        image_path=saved_image_path,
    )
    store.save_result(record)

    print(f"    Status: {record.status} | Ripeness: {record.ripeness} | "
          f"Confidence: {record.confidence}")
    print(f"    Notes: {record.notes}")

    print("    Syncing to dashboard...")
    sync_pending()


def main():
    print(f"Connecting to Beast (live mode), crop target: {config.crop_name}...")
    beast = BeastController(simulate=False)
    serial_base = BaseController("/dev/ttyAMA0", 115200)
    trigger = WorkflowTrigger()
    store = LocalStore()

    wm = WaypointManager()
    for wp in ROUTE:
        wm.register_waypoint(
            tag_id=wp["tag_id"], row=wp["row"], plant_index=wp["plant_index"],
            prompt=config.default_prompt,
        )

    print(f"Registered {len(ROUTE)} waypoint(s). Starting scout loop.")
    print("Ctrl+C to stop early.\n")

    start_time = time.monotonic()
    iteration = 0

    try:
        while iteration < MAX_ITERATIONS:
            iteration += 1
            elapsed = time.monotonic() - start_time
            if elapsed > MAX_RUNTIME_S:
                print(f"Hit max runtime ({MAX_RUNTIME_S}s) -- stopping.")
                break

            frame_path = beast.get_frame_path(source="remote_edge")
            frame = cv2.imread(frame_path)
            if frame is None:
                print(f"[{iteration}] Could not read frame, skipping check.")
            else:
                waypoint = wm.check_frame(frame)
                if waypoint is not None:
                    inspect_at_waypoint(beast, serial_base, trigger, store, waypoint)

            print(f"[{iteration}] Moving forward {MOVE_STEP_M}m...")
            beast.move_forward(MOVE_STEP_M)

    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        beast.stop()
        print(f"\nScout run complete. {iteration} iteration(s), "
              f"{time.monotonic() - start_time:.0f}s elapsed.")


if __name__ == "__main__":
    main()
