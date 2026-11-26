# Kdroid Robot Test Plan (Pi 5 + Dashboard)

Run these steps in order before allowing an audience member onto the dashboard.

## Level 1 — Unit & Simulator Test (No hardware motion)
```bash
cd /home/ws/Kdroid && source kdroid-env/bin/activate
pytest -q
SIM=1 python -m kdroid.agent
```
Expected: `robots` row `kdroid-1` updates `last_seen_at` within 5 s, dashboard shows **Online / IDLE**, Snap & Classify creates a sample capture, and Test Drive logs `[SIM base_ctrl]` wheel speeds.

## Level 2 — Dry-Run Hardware Connectivity (`DRY_MOTORS=1`)
```bash
DRY_MOTORS=1 SIM=0 python -m kdroid.agent
```
Expected: Real Supabase + Cyberwave MQTT camera + Cyberwave VLM call execute with real photos, while serial wheel & Cyberwave motion calls are logged without moving tracks.

## Level 3 — Real Gimbal & Wheel Smoke Test (Robot propped / open floor)
1. Stop service if running: `sudo systemctl stop kdroid-agent`
2. Run `python -m kdroid.agent` with `DRY_MOTORS=0 SIM=0`.
3. In the dashboard Admin Console:
   - Click **Test Drive**: press **Forward** briefly -> both tracks move forward.
   - Press **Left**: confirm tracks turn left. If it turns right instead, set `TURN_SIGN=-1` in `.env` and restart.
   - Release buttons -> wheels stop within ~600 ms (`Manual drive lease expired`).
   - Click **Snap & Classify** -> camera levels, captures tomato frame, uploads photo to dashboard.
   - Click **Deploy Autodrive** briefly, then press **Stop** and **Emergency Stop (E-Stop)** -> motors halt immediately (`ESTOPPED`), and **Clear E-Stop** returns robot to `IDLE`.
