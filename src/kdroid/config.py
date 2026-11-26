"""
Central config for Kdroid. Loads from environment variables (see
.env.example) so nothing sensitive is hardcoded.
"""
import os
from dotenv import load_dotenv
from dataclasses import dataclass
load_dotenv()


@dataclass
class KdroidConfig:
    # Cyberwave — the SDK's cw.twin() call needs all three of these.
    # Get them via `cyberwave twin show <your-twin-uuid>`:
    #   Asset:       -> CYBERWAVE_ASSET_ID
    #   UUID:        -> CYBERWAVE_TWIN_ID
    #   Environment: -> CYBERWAVE_ENVIRONMENT_ID
    cyberwave_api_key: str = os.getenv("CYBERWAVE_API_KEY", "")
    cyberwave_asset_id: str = os.getenv("CYBERWAVE_ASSET_ID", "")
    cyberwave_twin_id: str = os.getenv("CYBERWAVE_TWIN_ID", "")
    cyberwave_environment_id: str = os.getenv("CYBERWAVE_ENVIRONMENT_ID", "")
    cyberwave_workflow_id: str = os.getenv("CYBERWAVE_WORKFLOW_ID", "")

    # supabase envs
    supabase_url: str = os.getenv("SUPABASE_URL", "")
    supabase_service_role_key: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

    # Robot / networking
    raspi_ip: str = os.getenv("RASPI_IP", "")

    # Sensor bridge (ESP32 -> MQTT)
    mqtt_broker_host: str = os.getenv("MQTT_BROKER_HOST", "localhost")
    mqtt_broker_port: int = int(os.getenv("MQTT_BROKER_PORT", "1883"))
    mqtt_sensor_topic: str = os.getenv("MQTT_SENSOR_TOPIC", "kdroid/esp32/sensors")

    # Waypoint behaviour
    waypoint_trigger_radius_m: float = float(os.getenv("WAYPOINT_TRIGGER_RADIUS_M", "0.5"))
    waypoint_cooldown_s: float = float(os.getenv("WAYPOINT_COOLDOWN_S", "60"))

    # Target crop for this build — set via CROP_NAME to scout other fruits
    # (tomato, cassava, maize, etc.) without touching code.
    crop_name: str = os.getenv("CROP_NAME", "pepper")
    default_prompt: str = os.getenv("DEFAULT_PROMPT", "")

    def __post_init__(self):
        if not self.default_prompt:
            self.default_prompt = (
                f"You are inspecting a camera frame for a farmer, looking "
                f"specifically for a {self.crop_name} plant or {self.crop_name} "
                f"fruit. Respond with ONLY a JSON object, no other text, "
                f"matching this schema: "
                f'{{"is_target_crop": true | false (true only if a real '
                f"{self.crop_name} plant or fruit is clearly visible; false "
                f"for any other object, including similar-looking objects "
                f"that are not {self.crop_name}), "
                f'"status": "healthy" | "diseased" | "not_applicable" (use '
                f'not_applicable if is_target_crop is false), '
                f'"disease_guess": string or null (name the most likely '
                f"disease/pest if status is diseased, else null), "
                f'"ripeness": "ripe" | "unripe" | "not_applicable" (use '
                f"not_applicable if is_target_crop is false or no fruit is "
                f"visible, only leaves/stem), "
                f'"confidence": "high" | "medium" | "low", '
                f'"notes": short plain-language explanation, 1 sentence max}}'
            )
    # Local-first data — SD-card storage on the Pi. Every capture + result
    # is written here regardless of whether the Cyberwave sync succeeds,
    # so nothing is lost if connectivity drops mid-scout.
    local_data_dir: str = os.path.expanduser(os.getenv("LOCAL_DATA_DIR", "~/kdroid_data"))
    local_db_path: str = os.getenv("LOCAL_DB_PATH", "kdroid_local.sqlite3")


config = KdroidConfig()
