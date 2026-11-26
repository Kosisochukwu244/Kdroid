from __future__ import annotations

import mimetypes
import os
from datetime import datetime, timezone

import requests
from supabase import Client, create_client

try:
    from supabase.lib.client_options import SyncClientOptions
except Exception:  # pragma: no cover
    SyncClientOptions = None

from kdroid.config import config
from kdroid.local_store import LocalStore, ScoutRecord
from kdroid.vlm_parser import map_status_for_dashboard

CONNECTIVITY_TIMEOUT_S = 5
STORAGE_BUCKET = "scout-images"
FARM_ID = config.farm_id
ROBOT_ID = config.robot_id


def is_online() -> bool:
    if not config.supabase_url:
        return False
    try:
        resp = requests.head(
            config.supabase_url.rstrip("/") + "/rest/v1/",
            timeout=CONNECTIVITY_TIMEOUT_S,
        )
        return resp.status_code < 500
    except requests.RequestException:
        return False


def get_supabase_client() -> Client | None:
    if not config.supabase_url or not config.supabase_service_role_key:
        print("Supabase credentials missing from config/.env -- cannot sync.")
        return None
    if SyncClientOptions is not None:
        try:
            opts = SyncClientOptions(postgrest_client_timeout=5, storage_client_timeout=10)
            return create_client(config.supabase_url, config.supabase_service_role_key, options=opts)
        except Exception:
            pass
    return create_client(config.supabase_url, config.supabase_service_role_key)


def ensure_farm_and_robot(
    supabase: Client,
    farm_id: str | None = None,
    robot_id: str | None = None,
) -> None:
    fid = farm_id or config.farm_id
    rid = robot_id or config.robot_id
    supabase.table("farms").upsert(
        {"farm_id": fid, "name": "Green Valley Farm"},
        on_conflict="farm_id",
        ignore_duplicates=True,
    ).execute()
    supabase.table("robots").upsert(
        {"robot_id": rid, "name": "Kdroid #1", "farm_id": fid, "state": "IDLE"},
        on_conflict="robot_id",
        ignore_duplicates=True,
    ).execute()


def upload_image(supabase: Client, record: ScoutRecord) -> str | None:
    if not record.image_path or not os.path.exists(record.image_path):
        print(f"  No local image found for {record.capture_id}, skipping upload.")
        return None
    storage_path = f"{record.capture_id}.jpg"
    content_type = mimetypes.guess_type(record.image_path)[0] or "image/jpeg"
    try:
        with open(record.image_path, "rb") as f:
            image_bytes = f.read()
        supabase.storage.from_(STORAGE_BUCKET).upload(
            path=storage_path,
            file=image_bytes,
            file_options={"content-type": content_type, "upsert": "true"},
        )
        return supabase.storage.from_(STORAGE_BUCKET).get_public_url(storage_path)
    except Exception as e:
        print(f"  Image upload failed for {record.capture_id}: {e}")
        return None


def push_to_dashboard(supabase: Client, record: ScoutRecord) -> bool:
    image_url = upload_image(supabase, record)
    if image_url is None:
        return False
    row = {
        "capture_id": record.capture_id,
        "robot_id": config.robot_id,
        "farm_id": config.farm_id,
        "captured_at": datetime.fromtimestamp(record.timestamp, tz=timezone.utc).isoformat(),
        "row_number": record.row,
        "plant_index": record.plant_index,
        "crop": record.crop,
        "status": map_status_for_dashboard(record.status, record.is_target_crop),
        "disease_guess": record.disease_guess,
        "ripeness": record.ripeness,
        "confidence": record.confidence,
        "notes": record.notes,
        "soil_moisture_pct": record.soil_moisture_pct,
        "temperature_c": record.temperature_c,
        "humidity_pct": record.humidity_pct,
        "image_url": image_url,
        "command_id": record.command_id,
        "scout_run_id": record.scout_run_id,
        "seq": record.seq,
        "distance_m": record.distance_m,
    }
    try:
        supabase.table("scout_records").upsert(row, on_conflict="capture_id").execute()
        return True
    except Exception as e:
        print(f"  Insert failed for {record.capture_id}: {e}")
        return False


def sync_one(
    record: ScoutRecord,
    supabase: Client | None = None,
    store: LocalStore | None = None,
) -> bool:
    sb = supabase or get_supabase_client()
    if sb is None:
        return False
    local = store or LocalStore()
    if push_to_dashboard(sb, record):
        local.mark_synced(record.capture_id)
        return True
    return False


def sync_pending(
    supabase: Client | None = None,
    store: LocalStore | None = None,
) -> None:
    if not is_online():
        print("Offline -- skipping sync.")
        return
    sb = supabase or get_supabase_client()
    if sb is None:
        return
    local = store or LocalStore()
    unsynced = local.list_unsynced()
    if not unsynced:
        print("Nothing to sync.")
        return
    for record in unsynced:
        if push_to_dashboard(sb, record):
            local.mark_synced(record.capture_id)
            print(f"    Synced: {record.capture_id}")
        else:
            print(f"    Failed, will retry next run: {record.capture_id}")


if __name__ == "__main__":
    sync_pending()
