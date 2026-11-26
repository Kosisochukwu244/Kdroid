<div align="center">

#  Kdroid

**An autonomous crop-scouting robot that walks the field and reports plant health data so farmers don't have to.**

This project is Built on the Waveshare UGV Beast, powered by the Cyberwave SDK and GPT- 5.4, and  deployed for smallholder farms around the globe.

[Live Dashboard](https://kdroid-dashboard.vercel.app) · [Demo Video](https://drive.google.com/file/d/1FYjowy6LXo8gFM0FhB_yiWRwpf1ZrdWn/view?usp=drivesdk) · [Architecture](./ARCHITECTURE.md)

</div>

---

## 📷 Meet Kdroid

<!-- IMAGE SECTION 1 -->
<!-- Add a real photo of the UGV Beast here, ideally out in the field -->
<p align="center">
  <img src="./img_assets/ugv_l1_ed.jpg" alt="Kdroid — the UGV Beast in the field" width="700">
</p>

<p align="center"><em>Kdroid, mid-scout — an Unmanned Ground Vehicle carrying a Raspberry Pi 5, an onboard camera, and a farmer's trust that it'll actually find the sick plant.</em></p>

---
<p align="center">
  <img src="./img_assets/ugv_l3.jpg" alt="Kdroid — the UGV Beast in the field" width="700">
</p>

<p align="center"><em>Kdroid in Scouting Operation for a Tomatoe farm</em></p>
---

## Why this exists

You see, Smallholder farmers often don't have the luxury of walking every row, every day, checking every leaf or crop - i mean, that could be tiring. A pest outbreak or an early blight infection can go unnoticed for days — by the time it's visible, it's already spread. 
I talked with farmers in Nigeria, and one of them said "Some plants like tomatoe crop show different defiency at different stages of their growth; some stages happen too fast (within days) and before they get to the farm, it is a disaster already 

<p align="center">
  <img src="./img_assets/conversation.jpg" alt="Kdroid — the UGV Beast in the field" width="700">
</p>

<p align="center"><em>A farmer in Nigeria narrating to me her problem</em></p>

Kdroid is our answer to that gap: a small ground robot that does the walking, the looking, and the deciding, and turns "something's wrong with the pepper plant three rows in" into a photo, a diagnosis, and a plain-language note sitting on a farmer's phone before they've even walked out there themselves. COOL?🤭

This isn't a lab demo running on a pristine dataset. It's a robot that got its camera locked by a Docker container at 2am😅, found its own SDK's bug by reading raw source code, and still made it into a real farm to look at real tomatoes. That process — as much as the final result — is the actual story of Kdroid.

---

## What it does, end to end

1. **Kdroid moves.** It drives forward in short, controlled bursts across a row.
2. **Kdroid looks.** Periodically, it stops, turns left, checks what's in frame; if nothing's there, it turns right and checks again. The moment it spots a pepper or tomato, it stops searching and locks in. 
    * *(worth noting is that it also uses AprilTag detection for navigation)*
3. **Kdroid decides.** The frame goes to CYBERWAVE's Workflow with a structured prompt: is this actually the target crop, is it healthy or diseased, is it ripe, and how confident is the model in its own answer. No hallucinated diagnoses on things that aren't even crops — Kdroid was explicitly taught to say "I don't see a pepper here" rather than guess.

![Workflow](./img_assets/cyberwave_workflow.png)

4. **Kdroid remembers.** Every capture and every result is written straight to local storage on the robot, before anything else happens. If the connection drops mid-field, nothing is lost.
5. **Kdroid reports.** The moment it has connectivity, it syncs everything it's found — photo included — to a live dashboard a farmer can open from their phone.

And if something goes wrong — the autonomous loop misbehaves, or there's simply no signal at all — a human can pick up a gamepad and drive it directly, no internet required, just a direct line to the robot's own motors.

---

## 🖼️ Kdroid in action

<!-- IMAGE SECTION 2 -->
<!-- Add real screenshots here: a captured classification result, the Field Map view,
     the Needs Attention view, the Overview donut chart, etc. -->

<p align="center">
  <img src="./img_assets/result_classification.png" alt="A real Kdroid classification result" width="45%">
  <img src="./img_assets/mapview.png" alt="Kdroid dashboard — Field Map view" width="45%">
  <img src="./img_assets/result_classification_2.png" alt="Kdroid dashboard — Field Map view" width="45%">
</p>

<p align="center"><em>Left: a real capture and classification straight from the field. Right: field map view of the farm. Below: another classification result for a pepper.</em></p>

---

## 🎬 See it in action

<!-- IMAGE SECTION 3 -->
<!-- Drop a GIF of Kdroid scouting/turning/capturing here, and link the full demo video below -->

<p align="center">
  <img src="./img_assets/kdroid-demo.gif" alt="Kdroid autonomously scouting a row" width="700">
</p>

<p align="center">
  <strong><a href="PASTE_YOUR_DEMO_VIDEO_LINK_HERE">▶ Watch the full demo</a></strong>
</p>

---

## Architecture

Kdroid's design changed more than once today, and each change was earned the hard way — worth understanding *why* it looks like this, not just what it looks like.

```
┌─────────────────┐     MQTT capture      ┌──────────────────────┐
│   UGV Beast      │ ───────────────────▶  │  Cyberwave Edge      │
│  (camera, motors,│                        │  Driver (Docker)     │
│   ESP32 base)    │ ◀─────────────────    │                       │
└─────────────────┘   direct serial (T:1)  └──────────┬───────────┘
        ▲                for manual/                   │
        │                gamepad control                │ image_base64 + prompt
        │                                                ▼
┌───────┴─────────┐                          ┌──────────────────────┐
│ Raspberry Pi 5   │                          │  Cyberwave API        │
│  run_scout_loop  │                          │  → GPT-5.4             │
│  gamepad_control │                          │  (direct REST call)    │
│  local_store      │ ◀────── JSON result ────┤                        │
└───────┬──────────┘                          └────────────────────────┘
        │
        │ sync (when online)
        ▼
┌──────────────────┐
│  Supabase          │
│  (Postgres + Storage) │
└─────────┬──────────┘
          │
          ▼
┌──────────────────┐
│  Kdroid Dashboard   │
│  (Next.js, Vercel)  │
└──────────────────┘
```

```mermaid
flowchart TD
    subgraph Robot["UGV Beast (Field)"]
        CAM[Camera]
        ESP[ESP32 Sub-controller<br/>Soil / Temp / Humidity]
        MOT[Track Motors]
    end

    subgraph Edge["Raspberry Pi (Host Controller)"]
        SDK[Cyberwave SDK<br/>Twin: waveshare/ugv-beast]
        TAG[AprilTag Waypoint Detector]
        BRIDGE[Sensor Bridge<br/>MQTT]
    end

    subgraph Cloud["Cyberwave Cloud"]
        WF[Workflow Engine<br/>Call-Model Node]
        VLM[Vision-Language Model<br/>Plant Health Assessment]
        STORE[Twin State + Telemetry Store]
    end

    subgraph App["Kdroid App Layer"]
        FUSE[Fusion Service<br/>Vision + Sensor → Diagnosis]
        DASH[Farmer Dashboard]
    end

    CAM -->|Video frame| SDK
    ESP -->|Sensor data| BRIDGE
    BRIDGE -->|MQTT| STORE

    SDK -->|Navigation data| TAG
    TAG -->|Waypoint reached| WF
    SDK -->|Frame + prompt| WF

    WF --> VLM
    VLM --> STORE
    STORE --> FUSE
    FUSE --> DASH

    SDK -->|Motor commands| MOT
```

**A few decisions worth knowing the reasoning behind:**

- **Capture goes through MQTT, not a direct camera read.** Cyberwave's own edge driver holds exclusive access to the camera hardware — so instead of fighting that, Kdroid asks the driver for a frame over MQTT. Slower than a raw local read, but it's the path that actually works reliably.
- **Classification calls GPT-5.4 d
  through Cyberwave Studio workflow.** We built the workflow-based version first. It didn't work — trigger nodes with no way to carry an image payload, an edge-deployment path that never fired. Reading the SDK's own generated code showed us the real underlying call, and we built directly against that instead. Sometimes the honest path is the one you find by debugging, not the one in the docs.
- **Navigation scans instead of relying on fixed landmarks.** Kdroid originally used AprilTags staked in the field as waypoints — precise, but it depends on tags actually being visible and well-lit. In practice, that was fragile. The current version instead actively looks left and right as it drives, the way a person scanning a row would, and only stops once it's actually confident something's there.
- **Manual control never touches the cloud.** The gamepad fallback talks straight to the robot's ESP32 over serial. No Cyberwave, no MQTT, no internet — because the one time you need a manual override is exactly the moment you can't trust any of those to be working.

Full technical breakdown, including the specific bugs we hit and how we found them, lives in [`ARCHITECTURE.md`](./ARCHITECTURE.md) and [`docs/session_notes.md`](./docs/session_notes.md).

---

## Features

- 🚶 **Autonomous scanning navigation** — drives, pauses, looks left and right, captures the moment it finds a crop.
- 🧠 **Grounded VLM classification** — GPT-5.4 assesses health, ripeness, and disease, with an explicit "is this actually the crop I'm looking for" gate to prevent confidently wrong answers on things that simply aren't peppers.
- 💾 **Local-first, connectivity-optional storage** — every result is saved to the robot's own storage the instant it's captured, sync or no sync.
- ☁️ **Automatic dashboard sync** — the moment the robot has a connection, unsynced results push themselves to a live, farmer-facing dashboard. No manual step.
- 🎮 **Offline manual override** — a gamepad with a dead-man's switch, adjustable drive speed for different terrain, and camera pan/tilt, running entirely over direct serial with zero cloud dependency.
- 📱 **Mobile-first farmer dashboard** — built to be opened on a phone in a field, not a desktop in an office. Overview, Needs Attention, Field Map, and photo Gallery views, deployed on Vercel and backed by Supabase.
- 🔌 **Graceful degradation everywhere** — SSH access that survives IP changes, a physical kill switch, a working fallback at every layer of the system.

---

## Repo layout

```
Kdroid/
├── src/kdroid/
│   ├── robot_control.py       # Cyberwave twin pairing + movement
│   ├── waypoint_manager.py    # AprilTag detection (earlier navigation approach, kept for reference)
│   ├── workflow_trigger.py    # direct GPT-5.4 classification calls
│   ├── local_store.py         # local-first capture/result storage
│   ├── sync_to_dashboard.py   # Supabase sync (image upload + record insert)
│   └── config.py              # env / dynamic crop-aware prompt construction
├── scripts/
│   ├── run_scout_loop.py      # autonomous scan-and-scout loop (current navigation)
│   ├── gamepad_control.py     # offline manual override, drive + camera + speed control
│   ├── test_single_capture.py # one-shot manual capture/classify/save test
│   ├── test_tag_detection.py  # standalone AprilTag detection test
│   └── kdroid.py              # single menu entry point tying every mode together
├── dashboard/                  # Next.js + Supabase farmer dashboard
├── workflows/
│   └── plant_health_workflow.md
├── docs/
│   ├── ROADMAP.md
│   └── session_notes.md        # the real debugging trail — bugs found, dead ends, fixes
├── ARCHITECTURE.md
├── requirements.txt
└── .env.example
```

---

## Getting started

```bash
git clone https://github.com/Kosisochukwu244/Kdroid.git
cd Kdroid
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
cp .env.example .env   # fill in Cyberwave + Supabase credentials
```

**Everything runs on the robot's Raspberry Pi.** Run one command, then choose a mode:

```bash
python scripts/kdroid.py
```

```
========================================
  KDROID CONTROL
========================================
  1) Autonomous scouting (scan-and-search)
  2) Manual gamepad control
  3) Single capture (test one plant)
  4) Sync to dashboard now
  5) Quit
========================================
```

The dashboard (`dashboard/`) is a separate Next.js app — see [`dashboard/README.md`](./dashboard/README.md) for setup, and [`docs/session_notes.md`](./docs/session_notes.md) for the full Supabase configuration steps.

---

## What's next

Kdroid works today — capture, classify, store, sync, and a live dashboard, all proven on real hardware against real peppers. What's still ahead:

- **True edge inference.** Right now, classification calls out to a cloud VLM. For farms with genuinely poor connectivity, a lightweight on-device model is the honest next step — we've started scoping this, not yet built it.
- **Voice control.** Local speech-to-text and text-to-speech are already running on-device (Whisper.cpp, Piper); wiring them into full conversational robot control is next.
- **Sensor fusion.** Soil moisture, temperature, and humidity fields already exist in every record — an ESP32 sensor bridge to actually populate them is the next hardware integration.
- **Real GPS field mapping.** The dashboard's Field Map is a clean, functional grid today; a true satellite-map view with estimated plant positions is a planned visual upgrade.

The honest list of what's proven versus what's still aspirational lives in [`docs/ROADMAP.md`](./docs/ROADMAP.md) — we'd rather be precise about that than oversell.

---

## Built for

Cyberwave Builders Program - cohort 2.

## License

MIT — see [`LICENSE`](./LICENSE).

---

<p align="center"><em>Kdroid was built, broken, debugged, and rebuilt in the course of 8 weeks + — and it still made it to a real field to look at a real pepper. That's the whole point. haha😅</em></p>

---
# special thanks

Special thanks to the Cyberwave team for the opportunity to build Kdroid — you guys are awesome 💯. Thank you Khushi for your guidence and to my cohort mentor, Francesco - Many Thanks! 

- Thank you also to my Professor, Engr. Ozoemena Ani for his idea on CO-Design with farmers. 

- Thank you Chinemeogo (my camera/video editor)
- Thank you Joshua George 
- Thank you Charles Ani
- Thank you Chiemezie ( my brother )
- Thank you Favour ( my brother )
- Thank you mom ❤️(she always believes in me and prays for me.)
- Thank you Victor ( my brother,you're solely the reason i built Kdroid today )

and everyone, we built Kdroid together 🚀🔥💯❤️.

## Robot Agent Service (`kdroid-agent`)

`python -m kdroid.agent` connects the Raspberry Pi 5 to the Supabase dashboard:
- **Heartbeat (5 s):** upserts `robots` (`state`, `battery_pct`, `last_error`, `last_seen_at`).
- **Command Poller (1 s):** atomically claims `snap_and_classify`, `deploy_autodrive`, `test_drive_start`, `test_drive_stop`, `stop`, `estop`, `clear_estop`.
- **Manual Test Drive (10 Hz):** reads `robot_drive` (`x`, `z`, `seq`, `lease_ms`) and `demo_settings` speed caps with a fail-safe lease timeout and lock-guarded `/dev/ttyAMA0` motor commands.
- **Safety:** stops motors on startup, `SIGINT`/`SIGTERM`, `stop`, `estop`, or any exception. Stop `kdroid-agent` (`sudo systemctl stop kdroid-agent`) before using `scripts/gamepad_control.py`.

See [`deploy/INSTALL.md`](deploy/INSTALL.md) for systemd installation and [`docs/ROBOT_TEST_PLAN.md`](docs/ROBOT_TEST_PLAN.md) for safe step-by-step verification (`SIM=1`, `DRY_MOTORS=1`, and hardware tests).
