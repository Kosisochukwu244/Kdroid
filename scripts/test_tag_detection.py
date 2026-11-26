"""
Standalone test: can we detect a printed AprilTag using repeated MQTT
frame captures? No movement, no classification — just proving detection
works before wiring it into the navigation loop.

NOTE: uses source="remote_edge" (MQTT round-trip), not direct local OpenCV
capture — the Cyberwave edge driver container holds exclusive access to
/dev/video0, so cv2.VideoCapture(0) doesn't work while it's running (see
docs/session_notes.md). This means each detection check has real network
latency, not instant local capture — a known limitation to keep in mind
for how "live" tag tracking can actually be in the navigation loop.

Usage:
    python scripts/test_tag_detection.py
"""
from __future__ import annotations

import cv2

from kdroid.robot_control import BeastController

# DICT_4X4_50: 50 possible tags, 4x4 bit grid — good balance of range vs.
# reliable detection at a distance for a printed tag.
ARUCO_DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
ARUCO_PARAMS = cv2.aruco.DetectorParameters()
DETECTOR = cv2.aruco.ArucoDetector(ARUCO_DICT, ARUCO_PARAMS)


def detect_tags(image_path: str) -> list[int]:
    """Returns a list of detected tag IDs in the given image (empty if none)."""
    frame = cv2.imread(image_path)
    if frame is None:
        print(f"  Could not read image: {image_path}")
        return []

    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    corners, ids, _ = DETECTOR.detectMarkers(gray)

    if ids is None:
        return []
    return [int(i) for i in ids.flatten()]


def main():
    print("Connecting to Beast (live mode)...")
    beast = BeastController(simulate=False)

    print("Point the camera at a printed AprilTag.")
    print("Will capture and check for tags every few seconds. Ctrl+C to stop.\n")

    attempt = 0
    try:
        while True:
            attempt += 1
            print(f"[{attempt}] Capturing frame...")
            frame_path = beast.get_frame_path(source="remote_edge")

            tag_ids = detect_tags(frame_path)
            if tag_ids:
                print(f"  ✅ Detected tag(s): {tag_ids}")
            else:
                print("  No tags detected.")

    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
