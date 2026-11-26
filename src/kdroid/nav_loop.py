"""
Minimal autonomous navigation test loop for Kdroid.

Reuses the existing WorkflowTrigger (direct requests call to
POST /api/v1/mlmodels/{uuid}/run, bypassing the buggy SDK playground path)
with a navigation-specific prompt instead of the plant-health prompt.

Captures a frame, sends it to GPT-5.4 with a forward/stop instruction,
parses the response, and writes the resulting command to the ESP32 over
serial. Fails safe to "stop" on any parse ambiguity or request error.
"""
from __future__ import annotations

import time

from kdroid.robot_control import BeastController
from kdroid.workflow_trigger import WorkflowTrigger  # reuse as-is

STOP_DISTANCE_CM = 40  # start conservative; tune down toward your ~15cm target
                        # once you've seen how accurate the model's estimates are

NAV_PROMPT_DEBUG = (
    "You are the navigation vision system for a small ground robot. The "
    "'path' is the ground area directly ahead of the robot. Ignore "
    "background objects, walls in the distance, or anything off to the "
    "side that isn't directly blocking forward movement. "
    "Estimate the distance in centimeters from the robot to the nearest "
    "genuine obstacle directly in that path. If there is no obstacle "
    "within about 3 meters, say the path is clear. "
    "Respond in this exact format on one line: "
    "distance_cm=<number|clear> reason=<one short phrase>"
)

NAV_PROMPT = (
    "You are the navigation vision system for a small ground robot. The "
    "'path' is the ground area directly ahead of the robot. Ignore "
    "background objects, walls in the distance, or anything off to the "
    "side that isn't directly blocking forward movement. "
    "Estimate the distance in centimeters from the robot to the nearest "
    "genuine obstacle directly in that path. If there is no obstacle "
    "within about 3 meters, respond with exactly: clear. Otherwise "
    "respond with only the number, nothing else, no units, no punctuation."
)

DEBUG_REASONING = True  # flip to False once calibrated — adds latency + tokens

STEP_METERS = 0.1  # distance per "forward" tick — tune based on how it feels
LOOP_INTERVAL_S = 0.3  # tune based on observed GPT-5.4 round-trip latency


def parse_action(raw_response: str) -> tuple[str, str]:
    """Distance-based decision: stop only once estimated distance to the
    nearest obstacle drops below STOP_DISTANCE_CM. Any parse failure or
    ambiguity fails safe to 'stop'. Returns (action, reason)."""
    cleaned = raw_response.strip().lower()

    reason = ""
    if DEBUG_REASONING and "reason=" in cleaned:
        reason = cleaned.split("reason=", 1)[1].strip()
        cleaned = cleaned.split("reason=", 1)[0]

    if "distance_cm=" in cleaned:
        cleaned = cleaned.split("distance_cm=", 1)[1].strip()

    cleaned = cleaned.strip()

    if "clear" in cleaned:
        return "forward", reason

    # extract leading number, ignore any stray text/units the model adds
    digits = "".join(ch for ch in cleaned.split()[0] if ch.isdigit() or ch == ".") if cleaned else ""
    try:
        distance_cm = float(digits)
    except ValueError:
        return "stop", reason or "unparseable response, failing safe"

    action = "forward" if distance_cm >= STOP_DISTANCE_CM else "stop"
    if not reason:
        reason = f"estimated {distance_cm:.0f}cm"
    return action, reason


def capture_frame(robot: BeastController) -> bytes:
    """get_frame_path returns a path, not bytes — read it off disk.
    Using source="remote_edge": /dev/video0 is already held exclusively by
    PipeWire/WirePlumber (which feeds the Cyberwave dashboard stream), so a
    fresh OpenCV "local" open fails. remote_edge asks the edge driver that
    already owns the camera for its latest frame over MQTT instead.
    """
    frame_path = robot.get_frame_path(source="remote_edge")
    with open(frame_path, "rb") as f:
        return f.read()


def main() -> None:
    trigger = WorkflowTrigger()
    robot = BeastController(simulate=False)  # set True to dry-run without motion
    # Note: hand_to_code()/hand_to_human() called an SDK method (use_controller)
    # that no longer exists — the current SDK handles controller readiness
    # automatically on every movement call via _ensure_controller_ready().

    print("Starting nav loop. Ctrl+C to stop.")
    try:
        while True:
            try:
                frame_bytes = capture_frame(robot)
                active_prompt = NAV_PROMPT_DEBUG if DEBUG_REASONING else NAV_PROMPT
                result = trigger.trigger(frame_bytes, prompt=active_prompt)
                action, reason = parse_action(result.raw_response)
            except Exception as exc:  # noqa: BLE001 - fail safe on any error
                print(f"[warn] request failed ({exc}), defaulting to stop")
                action, reason = "stop", ""

            if action == "forward":
                robot.move_forward(STEP_METERS)
            else:
                robot.stop()

            print(f"action={action}" + (f"  reason={reason}" if reason else ""))
            time.sleep(LOOP_INTERVAL_S)
    except KeyboardInterrupt:
        print("Stopped by user.")
        robot.stop()


if __name__ == "__main__":
    main()
