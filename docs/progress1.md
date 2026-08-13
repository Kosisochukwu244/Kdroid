# Kdroid — Session Notes (Phase 1 completion, July 30 2026)

Working notes from the session that got single-capture classification working
end-to-end. Reference this before continuing work in a new chat.

## Confirmed IDs / credentials (non-secret UUIDs only — .env holds the real key)

- CYBERWAVE_ENVIRONMENT_ID: d2c1134c-ab14-4940-a923-1d6592ca3347 (ugv-live)
- CYBERWAVE_TWIN_ID: d2639885-cfda-4f5c-918a-d482fb28e357 (UGV Beast)
- CYBERWAVE_ASSET_ID: 6be88314-bd1b-4fba-809a-448c4aedbf4a (waveshare/ugv-beast)
- CYBERWAVE_WORKFLOW_ID: 9c6a40c3-1e30-4209-8d53-3975bb1ba28d (image-classification
  workflow in Studio — currently unused by the running code, see below)
- GPT-5.4 model UUID (Cyberwave catalog): b46f01c6-be38-4936-806b-cf398329e96c

## What actually works right now (proven, tested on real hardware)

1. `BeastController.get_frame_path(source="remote_edge")` — captures a real
   camera frame via MQTT round-trip (broker=mqtt.cyberwave.com). This is the
   ONLY working capture path. `source="local"` (direct OpenCV /dev/video0)
   does NOT work — the Cyberwave edge driver container
   (`cyberwaveos/ugv-driver`, container name `cyberwave-driver-d2639885`)
   holds exclusive passthrough access to /dev/video0 via Docker `--device`,
   which blocks any other process (even root) from opening it directly.
2. `WorkflowTrigger.trigger(frame_bytes, prompt)` — calls
   `POST https://api.cyberwave.com/api/v1/mlmodels/{model_uuid}/run` directly
   via `requests`, bypassing the SDK's `client.mlmodels.run()` wrapper.
3. `LocalStore` — flat-file storage (~/kdroid_data/images/, results/),
   deliberately not SQLite yet (design choice, documented in the file itself).
4. `sync_to_dashboard.py` — connectivity check + push-unsynced-records loop.
   The actual dashboard push is a stub (dashboard/ doesn't exist yet).

## Known bugs / dead ends — don't re-discover these

- **SDK bug**: `cyberwave` package v0.6.0's `client.mlmodels.run()` →
  `playground.py`'s `invoke_mlmodel_run()` calls `api.param_serialize(...)`
  but that method doesn't exist on `DefaultApi` — it's actually
  `api.api_client.param_serialize(...)`. This is why we call the REST
  endpoint directly with `requests` instead of the SDK wrapper.
- **Workflow triggers don't work as designed**: Manual trigger node has no
  way to carry an image payload (only outputs `trigger_time`/`triggered_by`).
  Camera Frame trigger requires `run_on_edge: true` deployment we never got
  working (execution_target kept reverting between simulation/live/cloud
  with no visible Executions). The generated worker code
  (Studio > workflow > "Python worker" tab) revealed the real underlying
  call is `client.mlmodels.run(model_uuid, prompt=, image=, image_url=)` —
  that's what led to calling the model directly instead of the workflow.
- **MLModelRunSchema real fields** (confirmed from SDK source,
  cyberwave/rest/models/ml_model_run_schema.py): `prompt`, `image_base64`
  (NOT `image_bytes`), `image_url`, plus unused-so-far `audio_base64`,
  `audio_url`, `language`, `task` — relevant for the future voice-control
  feature, since it's the same endpoint.
- **`.env` tilde bug**: `os.getenv("LOCAL_DATA_DIR", os.path.expanduser(...))`
  only expands `~` in the fallback default, not when `.env` sets the var
  explicitly — fixed by wrapping the whole getenv call in expanduser().
- **Camera troubleshooting dead ends**: pipewire/wireplumbd can grab
  /dev/video0 (kill with `sudo kill`, or `systemctl --user mask` to stop
  respawning). 30+ /dev/videoN nodes exist on this Pi but only video0/video1
  belong to the actual USB camera (per `v4l2-ctl --list-devices`).

## Config changes made today

- `config.py`: added `load_dotenv()`, fixed tilde-expansion bug, made
  `default_prompt` dynamic via `__post_init__` (built from `crop_name`
  instead of hardcoded "pepper"), added `is_target_crop` gate to reject
  false positives (tested: a red ball is now correctly flagged
  `not_applicable` instead of misclassified as a ripe pepper).

## Architecture decision: cloud-only for now, offline path deferred

Current pipeline (capture + inference) is 100% cloud-dependent — MQTT to
Cyberwave's broker for capture, HTTP to Cyberwave→OpenAI for classification.
Deliberately deferring the "offline/edge-inference" architecture (local
model, local capture without the driver container, connectivity-aware mode
switching) as a SEPARATE later build, once the online path + waypoint
navigation are solid. `list_edge_runtimes` SDK method
(`src_app_api_mlmodels_list_edge_runtimes` in default_api.py) is an unexplored
lead for genuine edge model deployment via Cyberwave — check this first when
resuming that work.

## Audio findings (for future voice-control feature)

- Card 2 "USB Camera": webcam's own audio chip, has speaker output
  (confirmed working via aplay), unclear mic quality.
- Card 3 "USB PnP Audio Device": Waveshare's dedicated audio board
  (matches product spec: "dual-track speaker and onboard microphone").
  Recording test showed near-silent levels (max amplitude ~53, rms ~7) —
  needs alsamixer capture-level check (`alsamixer -c 3`, F4 for capture
  view) before assuming the mic itself is broken.

## Next planned work (in order)

1. `waypoint_manager.py` — AprilTag detection (cv2.aruco) + autonomous
   multi-plant scouting loop, tying together the already-working
   capture/classify/store pipeline. IN PROGRESS as of this recap.
2. `sensor_bridge.py` — ESP32 → MQTT sensor fusion (soil/temp/humidity
   fields already exist as stubs in `ScoutRecord`).
3. `dashboard/` — real farmer-facing endpoint for `sync_to_dashboard.py`
   to push to.
4. Offline/edge-inference architecture (deferred, see above).
5. Voice control — mic input → speech-to-text → intent parsing → robot
   command, output → TTS. Same `mlmodels.run()` endpoint likely supports
   audio (see MLModelRunSchema fields above).