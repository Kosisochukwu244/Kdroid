"""
Manual gamepad control via direct serial to the ESP32 -- bypasses Cyberwave
entirely, so this works even with no network/internet at all. This is the
"physical safety net" control path: if the autonomous scout loop misbehaves
or connectivity drops, this still works.

Left stick vertical    -> forward/backward speed
Left stick horizontal  -> turning
Right stick             -> camera pan/tilt (CMD_GIMBAL_CTRL_SIMPLE, T:133)
A button (index 0)      -> dead-man's switch: MUST be held for DRIVE to
                            apply. Release it and the robot stops driving,
                            regardless of stick position. Camera control is
                            NOT gated by this -- panning the camera doesn't
                            need the same safety restriction as driving.
                            Second, independent safety layer on top of the
                            ESP32's own built-in 3-second no-command
                            auto-stop (CMD_HEART_BEAT_SET, confirmed in
                            ugv_rpi's JSON command docs).
Shoulder buttons         -> speed adjustment: raise/lower max drive speed
                            on the fly for different terrain.

TODO: SPEED_UP_BUTTON / SPEED_DOWN_BUTTON indices are guesses (common
shoulder-button numbering) -- NOT yet confirmed against this specific
controller via test_gamepad.py. Confirm before trusting in the field,
same as we had to correct the deadman button (turned out to be X, index 0,
not A, on this controller).

Usage:
    python scripts/gamepad_control.py
"""
from __future__ import annotations

import sys
import time

import pygame

sys.path.insert(0, "/home/ws/ugv_rpi")  # base_ctrl.py lives here, not in Kdroid
from base_ctrl import BaseController

# --- Drive axes (confirmed via test_gamepad.py) ---
AXIS_FORWARD_BACK = 1
AXIS_TURN = 0
DEADMAN_BUTTON = 0  # confirmed: this is physically the X button on this pad

# --- Camera axes (unconfirmed -- likely axes 3/4 based on earlier testing,
# where moving the right stick changed both axis 3 and 4 together) ---
AXIS_CAM_PAN = 3    # TODO: confirm -- horizontal, right stick
AXIS_CAM_TILT = 4   # TODO: confirm -- vertical, right stick

# --- Speed adjustment (unconfirmed button indices) ---
SPEED_UP_BUTTON = 5
SPEED_DOWN_BUTTON = 4
MIN_SPEED_MPS = 0.3
MAX_SPEED_CAP = 0.8
SPEED_STEP = 0.1
SPEED_ADJUST_COOLDOWN_S = 0.3

# --- Camera pan/tilt tuning ---
CAM_PAN_RANGE = 180     # X: -180 to 180 per CMD_GIMBAL_CTRL_SIMPLE spec
CAM_TILT_MIN = -30      # Y: -30 (down) to 90 (up) per spec
CAM_TILT_MAX = 90
CAM_STEP_DEG = 5         # degrees moved per loop tick while stick is held
CAM_SEND_INTERVAL_S = 0.15  # camera commands sent less often than drive

DEADZONE = 0.15
SEND_INTERVAL_S = 0.1


def apply_deadzone(value: float) -> float:
    return 0.0 if abs(value) < DEADZONE else value


def main():
    pygame.init()
    pygame.joystick.init()

    if pygame.joystick.get_count() == 0:
        print("No gamepad detected.")
        return

    joy = pygame.joystick.Joystick(0)
    joy.init()
    print(f"Using: {joy.get_name()}")

    base = BaseController("/dev/ttyAMA0", 115200)
    print("Connected to robot.")
    print("Hold A (button 0) to enable driving.")
    print("Right stick pans/tilts the camera (no deadman needed).")
    print("Shoulder buttons adjust drive speed.")
    print("Ctrl+C to stop.\n")

    current_max_speed = 0.3
    last_speed_adjust = 0.0
    last_cam_send = 0.0
    cam_pan = 0.0    # tracked position, since gimbal commands are absolute
    cam_tilt = 0.0

    try:
        while True:
            pygame.event.pump()
            now = time.monotonic()

            # --- speed adjustment ---
            if now - last_speed_adjust > SPEED_ADJUST_COOLDOWN_S:
                if joy.get_button(SPEED_UP_BUTTON):
                    current_max_speed = min(MAX_SPEED_CAP, current_max_speed + SPEED_STEP)
                    last_speed_adjust = now
                    print(f"\nSpeed: {current_max_speed:.1f} m/s              ")
                elif joy.get_button(SPEED_DOWN_BUTTON):
                    current_max_speed = max(MIN_SPEED_MPS, current_max_speed - SPEED_STEP)
                    last_speed_adjust = now
                    print(f"\nSpeed: {current_max_speed:.1f} m/s              ")

            # --- drive (gated by deadman) ---
            deadman_held = joy.get_button(DEADMAN_BUTTON) == 1
            forward_back = apply_deadzone(joy.get_axis(AXIS_FORWARD_BACK))
            turn = apply_deadzone(joy.get_axis(AXIS_TURN))

            if not deadman_held:
                base.send_command({"T": 1, "L": 0, "R": 0})
                status = f"Idle (hold A) | Speed: {current_max_speed:.1f} m/s"
            else:
                speed = -forward_back * current_max_speed
                left = speed - (turn * current_max_speed)
                right = speed + (turn * current_max_speed)
                left = max(-current_max_speed, min(current_max_speed, left))
                right = max(-current_max_speed, min(current_max_speed, right))
                base.send_command({"T": 1, "L": left, "R": right})
                status = f"L={left:.2f} R={right:.2f} | Speed: {current_max_speed:.1f} m/s"

            # --- camera pan/tilt (independent of deadman) ---
            if now - last_cam_send > CAM_SEND_INTERVAL_S:
                pan_input = apply_deadzone(joy.get_axis(AXIS_CAM_PAN))
                tilt_input = apply_deadzone(joy.get_axis(AXIS_CAM_TILT))

                if pan_input != 0.0 or tilt_input != 0.0:
                    cam_pan += pan_input * CAM_STEP_DEG
                    # tilt_input is typically negative when pushed up -- invert
                    cam_tilt += -tilt_input * CAM_STEP_DEG

                    cam_pan = max(-CAM_PAN_RANGE, min(CAM_PAN_RANGE, cam_pan))
                    cam_tilt = max(CAM_TILT_MIN, min(CAM_TILT_MAX, cam_tilt))

                    base.send_command({
                        "T": 133, "X": cam_pan, "Y": cam_tilt, "SPD": 0, "ACC": 0
                    })
                    status += f" | Cam pan={cam_pan:.0f} tilt={cam_tilt:.0f}"

                last_cam_send = now

            print(status + "          ", end="\r")
            time.sleep(SEND_INTERVAL_S)

    except KeyboardInterrupt:
        print("\nStopping robot...")
        base.send_command({"T": 1, "L": 0, "R": 0})
        print("Stopped.")


if __name__ == "__main__":
    main()
