# Kdroid — Session Notes (updated: waypoint nav + gamepad control complete)

Reference this at the start of any new chat to avoid re-discovering things.

## Confirmed IDs / credentials (non-secret UUIDs — .env holds the real key)

- CYBERWAVE_ENVIRONMENT_ID: d2c1134c-ab14-4940-a923-1d6592ca3347 (ugv-live)
- CYBERWAVE_TWIN_ID: d2639885-cfda-4f5c-918a-d482fb28e357 (UGV Beast)
- CYBERWAVE_ASSET_ID: 6be88314-bd1b-4fba-809a-448c4aedbf4a (waveshare/ugv-beast)
- CYBERWAVE_WORKFLOW_ID: 9c6a40c3-1e30-4209-8d53-3975bb1ba28d (Studio workflow —
  NOT used by running code; see architecture note below)
- GPT-5.4 model UUID (Cyberwave catalog): b46f01c6-be38-4936-806b-cf398329e96c
- Pi SSH: user `ws`, password `ws` (Waveshare default — required to stay `ws`/`ws`
  or the product's own auto-run breaks). SSH confirmed working from phone + laptop,
  independent of Jupyter. IP via `hostname -I` on the Pi (changes — check fresh
  each session, or use `ssh ws@ugvrpi.local` which resolves via mDNS instead).

## What works right now (proven on real hardware)

1. **Single-capture classification** (`test_single_capture.py`) — camera → MQTT
   capture → GPT-5.4 classify → local save. Fully working, tested on a real
   pepper and correctly rejecting non-crop objects (see prompt fix below).
2. **Autonomous waypoint scouting** (`run_scout_loop.py` + `waypoint_manager.py`)
   — AprilTag (DICT_4X4_50) detection triggers the capture/classify/save
   sequence automatically while the robot moves forward in small increments.
   Calibrated with a REAL printed tag (not simulated): area ~12675px² at
   intended stop distance, `min_tag_area_px` set to 10140 (~80% of that).
   Detection tested reliable across multiple consecutive reads at real
   distance/angle variation. NOT YET run as a full field test — that's
   tomorrow. Safety cutoffs in place: MAX_ITERATIONS, MAX_RUNTIME_S — lower
   MAX_ITERATIONS for first cautious real run.
3. **Manual gamepad override** (`gamepad_control.py`) — direct serial to ESP32
   via `base_ctrl.py`'s `BaseController`, completely independent of Cyberwave/
   MQTT/internet. Confirmed working end-to-end: real movement, correct
   direction. Controller is a generic Xbox-360-emulating clone (reports as
   "Xbox 360 Controller" / "TGZ Controller" depending on session), NOT a real
   Xbox pad — has ON/OFF switch on back, no real pairing button; power-cycle +
   HOME button was what got it detecting. Confirmed axis mapping:
   axis 0 = left stick horizontal, axis 1 = left stick vertical (both -1 to 1).
   Deadman button is index 0, which is physically the X button on this
   controller (NOT A — button layout differs from real Xbox pads). ESP32
   firmware has its own built-in 3s no-command auto-stop as a second safety
   layer beyond the deadman button.
4. **Local storage + sync mechanism** — `local_store.py` (flat files, NOT
   SQLite — deliberate design choice, documented in the file itself) +
   `sync_to_dashboard.py` (connectivity check, push-unsynced loop, stubbed
   dashboard push since dashboard/ doesn't exist yet). Both proven working.

## Known bugs / dead ends — don't re-discover these

- SDK bug: `cyberwave` v0.6.0's `client.mlmodels.run()` → `playground.py`
  calls `api.param_serialize(...)` but should be `api.api_client.param_serialize(...)`.
  Workaround: call `POST /api/v1/mlmodels/{uuid}/run` directly via `requests`,
  with body `{"prompt":..., "image_base64":..., "image_url":...}`
  (confirmed schema: MLModelRunSchema in cyberwave/rest/models/ml_model_run_schema.py).
- Workflow/trigger system (Studio workflows, Manual/Camera Frame trigger nodes)
  never got working — Manual trigger has no image payload path, Camera Frame
  trigger needs `run_on_edge` deployment that never fired visibly in Executions.
  DECISION: bypassed entirely, call the model directly per above. The
  generated worker code (Studio > workflow > "Python worker" tab) was what
  revealed the real underlying `client.mlmodels.run(uuid, prompt=, image=,
  image_url=)` call shape — useful reference if revisiting workflows later.
- `/dev/video0` is exclusively locked by the `cyberwaveos/ugv-driver` Docker
  container (device passthrough) — direct `cv2.VideoCapture(0)` NEVER works
  while that container runs, confirmed multiple times including after
  Cyberwave fixed their dashboard's live-feed bug (that fix was
  display-only, did not change the device lock). ALL local frame access
  (including AprilTag detection) goes through `source="remote_edge"` (MQTT
  round-trip) — real latency cost, no way around it without stopping the
  driver container.
- `waypoint_manager.py`'s `check_frame()` had an OpenCV shape-compat bug:
  `ids` can come back flat `(N,)` instead of nested `(N,1)` depending on
  OpenCV version — fixed by using `ids.flatten()` before iterating, don't
  index into `tag_id_arr[0]`.
- `config.py` tilde-expansion bug: `os.getenv("LOCAL_DATA_DIR",
  os.path.expanduser(...))` only expands `~` in the fallback default, not
  when `.env` sets the var explicitly. Fixed: wrap the whole getenv() call
  in expanduser().
- `base_ctrl.py` (in ~/ugv_rpi/, imported via sys.path insert since it's
  outside the Kdroid package) needs `pyserial` installed separately in
  kdroid-env — it's not a Kdroid dependency, easy to forget.
- pipewire/wireplumbd can grab audio/video devices — kill + `systemctl
  --user mask` if they respawn and cause "device busy" errors.
- ugv_rpi is the plain Flask/JSON-command variant of Waveshare's software,
  NOT the ROS2 variant — no `teleop_twist_joy`, no `/home/ws/ugv_ws`, no
  ROS2 packages anywhere on this Pi. Don't follow ROS2-based Waveshare docs
  for this install; use `base_ctrl.py`'s direct serial JSON commands instead
  (`{"T":1,"L":<float>,"R":<float>}` for wheel speed, confirmed working).

## Config/prompt changes made

- `config.py`: `load_dotenv()` added, tilde bug fixed, `default_prompt` made
  dynamic via `__post_init__` (built from `crop_name`, not hardcoded
  "pepper"), added `is_target_crop` gate — tested and confirmed working
  (a red ball is now correctly flagged not_applicable instead of
  misclassified as a ripe pepper).

## Architecture decisions, deferred work (each is its own future session)

1. **Offline/edge inference** — current pipeline is 100% cloud-dependent
   (MQTT capture + cloud VLM classification). Deferred. Lead to check first:
   `src_app_api_mlmodels_list_edge_runtimes` in the SDK's default_api.py —
   unexplored, may indicate real edge model deployment support.
2. **Voice control** — architecture decided: local Whisper.cpp (STT) +
   Piper (TTS) for genuine offline operation, cloud GPT-5.4 for intent
   parsing when online with a simple keyword-matching fallback offline.
   whisper.cpp installed and built successfully (~/whisper.cpp,
   models/ggml-base.en.bin downloaded, binary confirmed working via -h).
   NOT yet tested with real transcription — mic gain on card3 (onboard
   mic) was measured near-silent earlier (max amplitude ~53, rms ~7) and
   needs an alsamixer -c 3 capture-level check before trusting STT results.
   NOTE: a `voice_control` folder already exists on the Pi
   (~/voice_robot and/or ~/Kdroid/voice_control per file listings seen) —
   UNCONFIRMED what's in it, check before assuming a fresh start.
3. **Obstacle avoidance** — checked `assets_capabilities.json`:
   `navigation_obstacle_avoidance: true` for waveshare/ugv-beast, but
   sensors list shows camera-only (no lidar/proximity) — flag is likely
   unverified/aspirational for this specific hardware config. NOT tested
   physically (planned test: move_forward with a real obstacle in the way,
   watch if it stops on its own — never actually run). Do this test before
   trusting the capability. Real vision-based (monocular) obstacle
   avoidance would be a genuinely hard CV problem — don't build from
   scratch without the physical test first.
4. **Farmer dashboard** — planning discussion held (not yet built).
   Key decisions: photo-first display per plant, red/yellow/green status
   over text, confidence shown honestly (not hidden), row/plant-index
   grid layout matching physical field, trend-over-time view once
   multiple scouting runs exist, sync status shown ("last synced: Xh ago").

## Next planned work (in order)

1. **Tomorrow: real field test of `run_scout_loop.py`** — first time running
   the full autonomous loop outside calibration tests. Safety checklist:
   physical kill switch location confirmed, gamepad override tested as
   backup, SSH-from-phone confirmed as backup access path (all done tonight).
   Lower MAX_ITERATIONS for the first cautious run.
2. Fix `/tmp` frame persistence for captured images used mid-pipeline (minor,
   still outstanding from earlier — frames vanish on reboot since capture
   happens before the copy into local_data_dir in some paths).
3. `sensor_bridge.py` — ESP32 → MQTT sensor fusion (soil/temp/humidity
   fields already stubbed in ScoutRecord).
4. Build the farmer dashboard per the planning notes above.
5. Offline/edge-inference architecture (see deferred work #1).
6. Voice control — pick up from whisper.cpp being built; next concrete step
   is a real transcription test after fixing card3 mic gain.
7. Real obstacle-avoidance test (see deferred work #3) — cheap to check,
   do this before assuming it works either way.
