from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_check_angles(raw: str) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for part in raw.split(","):
        if ":" in part:
            p, t = part.split(":", 1)
            out.append((float(p.strip()), float(t.strip())))
    return out or [(0.0, 0.0), (-30.0, 10.0), (30.0, 10.0)]


@dataclass
class KdroidConfig:
    cyberwave_api_key: str = os.getenv("CYBERWAVE_API_KEY", "")
    cyberwave_asset_id: str = os.getenv("CYBERWAVE_ASSET_ID", "")
    cyberwave_twin_id: str = os.getenv("CYBERWAVE_TWIN_ID", "")
    cyberwave_environment_id: str = os.getenv("CYBERWAVE_ENVIRONMENT_ID", "")
    cyberwave_workflow_id: str = os.getenv("CYBERWAVE_WORKFLOW_ID", "")
    supabase_url: str = os.getenv("SUPABASE_URL", "")
    supabase_service_role_key: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    robot_id: str = os.getenv("ROBOT_ID", "kdroid-1")
    farm_id: str = os.getenv("FARM_ID", "green-valley")
    raspi_ip: str = os.getenv("RASPI_IP", "")
    base_serial_port: str = os.getenv("BASE_SERIAL_PORT", "/dev/ttyAMA0")
    ugv_rpi_path: str = os.getenv("UGV_RPI_PATH", "/home/ws/ugv_rpi")
    mqtt_broker_host: str = os.getenv("MQTT_BROKER_HOST", "localhost")
    mqtt_broker_port: int = int(os.getenv("MQTT_BROKER_PORT", "1883"))
    mqtt_sensor_topic: str = os.getenv("MQTT_SENSOR_TOPIC", "kdroid/esp32/sensors")
    waypoint_trigger_radius_m: float = float(os.getenv("WAYPOINT_TRIGGER_RADIUS_M", "0.5"))
    waypoint_cooldown_s: float = float(os.getenv("WAYPOINT_COOLDOWN_S", "60"))
    crop_name: str = os.getenv("CROP_NAME", "tomato")
    default_prompt: str = os.getenv("DEFAULT_PROMPT", "")
    drive_distance_m: float = float(os.getenv("DRIVE_DISTANCE_M", "1.0"))
    drive_burst_m: float = float(os.getenv("DRIVE_BURST_M", "0.3"))
    spacing_m: float = float(os.getenv("SPACING_M", "0.4"))
    turn_rad: float = float(os.getenv("TURN_RAD", "0.6"))
    turn_direction: str = os.getenv("TURN_DIRECTION", "alternate").strip().lower()
    check_angles_raw: str = os.getenv("CHECK_ANGLES", "0:0,-30:10,30:10")
    autodrive_max_runtime_s: float = float(os.getenv("AUTODRIVE_MAX_RUNTIME_S", "300"))
    max_captures_per_run: int = int(os.getenv("MAX_CAPTURES_PER_RUN", "20"))
    use_depth_check: bool = _env_bool("USE_DEPTH_CHECK", False)
    track_width_m: float = float(os.getenv("TRACK_WIDTH_M", "0.17"))
    hard_max_wheel_mps: float = float(os.getenv("HARD_MAX_WHEEL_MPS", "0.35"))
    turn_sign: int = -1 if os.getenv("TURN_SIGN", "1").strip() == "-1" else 1
    comms_loss_stop_s: float = float(os.getenv("COMMS_LOSS_STOP_S", "15"))
    dry_motors: bool = _env_bool("DRY_MOTORS", False)
    sim: bool = _env_bool("SIM", False)
    local_data_dir: str = os.path.expanduser(os.getenv("LOCAL_DATA_DIR", "~/kdroid_data"))
    local_db_path: str = os.getenv("LOCAL_DB_PATH", "kdroid_local.sqlite3")

    @property
    def check_angles(self) -> list[tuple[float, float]]:
        return _parse_check_angles(self.check_angles_raw)

    def __post_init__(self):
        if not self.default_prompt:
            self.default_prompt = (
                f"You are inspecting a camera frame for a farmer, looking specifically for a "
                f"{self.crop_name} plant or {self.crop_name} fruit. Respond with ONLY a JSON object, "
                f"no other text, matching this schema: "
                f'{{"is_target_crop": true | false, "status": "healthy" | "diseased" | "not_applicable", '
                f'"disease_guess": string or null, "ripeness": "ripe" | "unripe" | "not_applicable", '
                f'"confidence": "high" | "medium" | "low", "notes": short plain-language explanation, 1 sentence max}}'
            )


config = KdroidConfig()
