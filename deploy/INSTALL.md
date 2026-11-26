# Installing `kdroid-agent` on Raspberry Pi 5

## 1. Stop Waveshare default app (it holds `/dev/ttyAMA0` and camera)
```bash
sudo pkill -f app.py || true
sudo systemctl disable --now ugv_rpi.service 2>/dev/null || true
```

## 2. Install package dependencies and verify `.env`
```bash
cd /home/ws/Kdroid
source kdroid-env/bin/activate
pip install -r requirements.txt
pip install -e .
cp -n .env.example .env
```
Fill in `.env` with `CYBERWAVE_API_KEY`, `CYBERWAVE_ASSET_ID`, `CYBERWAVE_TWIN_ID`, `CYBERWAVE_ENVIRONMENT_ID`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `ROBOT_ID=kdroid-1`, `FARM_ID=green-valley`, `CROP_NAME=tomato`.

## 3. Install and enable the systemd service
```bash
sudo cp deploy/kdroid-agent.service /etc/systemd/system/kdroid-agent.service
sudo systemctl daemon-reload
sudo systemctl enable --now kdroid-agent
sudo systemctl status kdroid-agent --no-pager
```

## 4. Useful commands
- Follow live logs: `journalctl -u kdroid-agent -f`
- Restart after pulling code: `sudo systemctl restart kdroid-agent`
- Stop before running `scripts/gamepad_control.py`: `sudo systemctl stop kdroid-agent`
  (`/dev/ttyAMA0` can only be opened by one process at a time.)
