"""
Checks for connectivity, pushes any unsynced scout records to the Kdroid
dashboard (Supabase), and marks them synced on success. Safe to run
repeatedly (e.g. via cron every few minutes) -- does nothing if offline or
nothing's pending.

Replaces the earlier stub now that the dashboard (Next.js + Supabase) exists.
Uploads the captured image to the `scout-images` Storage bucket first, then
inserts a row into `scout_records` referencing that image's public URL --
same schema the dashboard's seed script (scripts/seed.ts) already writes to,
so records from the robot show up identically to the seeded demo data.

Requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env (the service-role
key bypasses RLS -- this is server-side/robot-side only, never expose it to
the dashboard's frontend).
"""
from __future__ import annotations

import mimetypes
import os

import requests
from supabase import create_client, Client

from kdroid.config import config
from kdroid.local_store import LocalStore, ScoutRecord

CONNECTIVITY_CHECK_URL = "https://api.cyberwave.com/api/v1/environments"
CONNECTIVITY_TIMEOUT_S = 5

STORAGE_BUCKET = "scout-images"

# TODO: these must match values already seeded/known to the dashboard's
# farms/robots tables (see dashboard/scripts/seed.ts). If this robot or
# farm doesn't exist yet in Supabase, the insert will fail on the foreign
# key constraint -- create the rows manually via Supabase's table editor,
# or extend this script to upsert them the way seed.ts does.
FARM_ID = "green-valley"
ROBOT_ID = "kdroid-1"


def is_online() -> bool:
    try:
        requests.head(CONNECTIVITY_CHECK_URL, timeout=CONNECTIVITY_TIMEOUT_S)
        return True
    except requests.RequestException:
        return False


def get_supabase_client() -> Client | None:
    if not config.supabase_url or not config.supabase_service_role_key:
        print("Supabase credentials missing from config/.env -- cannot sync.")
        return None
    return create_client(config.supabase_url, config.supabase_service_role_key)


def upload_image(supabase: Client, record: ScoutRecord) -> str | None:
    """
    Uploads the record's local image to the scout-images bucket. Returns
    the public URL on success, None on failure (caller treats this as a
    sync failure -- don't insert a row with a broken image reference).
    """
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
        public_url = supabase.storage.from_(STORAGE_BUCKET).get_public_url(storage_path)
        return public_url
    except Exception as e:
        print(f"  Image upload failed for {record.capture_id}: {e}")
        return None


def push_to_dashboard(supabase: Client, record: ScoutRecord) -> bool:
    """
    Uploads the image, then inserts a row into scout_records matching the
    dashboard's schema. Returns True on success, False on failure -- caller
    only marks the record synced if this returns True.
    """
    image_url = upload_image(supabase, record)
    if image_url is None:
        return False

    row = {
        "capture_id": record.capture_id,
        "robot_id": ROBOT_ID,
        "farm_id": FARM_ID,
        "captured_at": _to_iso(record.timestamp),
        "row_number": record.row,
        "plant_index": record.plant_index,
        "crop": record.crop,
        "status": record.status,
        "disease_guess": record.disease_guess,
        "ripeness": record.ripeness,
        "confidence": record.confidence,
        "notes": record.notes,
        "soil_moisture_pct": record.soil_moisture_pct,
        "temperature_c": record.temperature_c,
        "humidity_pct": record.humidity_pct,
        "image_url": image_url,
    }

    try:
        # upsert on capture_id so a retried/duplicate sync doesn't error
        # out on the unique constraint -- matches seed.ts's own approach.
        supabase.table("scout_records").upsert(row, on_conflict="capture_id").execute()
        return True
    except Exception as e:
        print(f"  Insert failed for {record.capture_id}: {e}")
        return False


def _to_iso(unix_timestamp: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(unix_timestamp, tz=timezone.utc).isoformat()


def sync_pending() -> None:
    if not is_online():
        print("Offline -- skipping sync.")
        return

    supabase = get_supabase_client()
    if supabase is None:
        return

    store = LocalStore()
    unsynced = store.list_unsynced()
    if not unsynced:
        print("Nothing to sync.")
        return

    print(f"Found {len(unsynced)} unsynced record(s).")
    for record in unsynced:
        print(f"  Syncing {record.capture_id}...")
        if push_to_dashboard(supabase, record):
            store.mark_synced(record.capture_id)
            print(f"    Synced: {record.capture_id}")
        else:
            print(f"    Failed, will retry next run: {record.capture_id}")


if __name__ == "__main__":
    sync_pending()
