from __future__ import annotations

import json
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Optional
from kdroid.config import config


@dataclass
class ScoutRecord:
    capture_id: str
    timestamp: float
    row: Optional[int]
    plant_index: Optional[int]
    crop: str
    status: str
    disease_guess: Optional[str]
    ripeness: str
    confidence: str
    notes: str
    soil_moisture_pct: Optional[float] = None
    temperature_c: Optional[float] = None
    humidity_pct: Optional[float] = None
    image_path: Optional[str] = None
    synced_to_cyberwave: bool = False
    command_id: Optional[str] = None
    scout_run_id: Optional[str] = None
    seq: Optional[int] = None
    distance_m: Optional[float] = None
    is_target_crop: Optional[bool] = None

    @classmethod
    def from_dict(cls, data: dict) -> "ScoutRecord":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


class LocalStore:
    def __init__(self, base_dir: str | None = None):
        self.base_dir = Path(base_dir or config.local_data_dir)
        self.images_dir = self.base_dir / "images"
        self.results_dir = self.base_dir / "results"
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.results_dir.mkdir(parents=True, exist_ok=True)

    def new_capture_id(self) -> str:
        return f"{int(time.time())}-{uuid.uuid4().hex[:8]}"

    def save_image(self, capture_id: str, source_frame_path: str) -> str:
        dest = self.images_dir / f"{capture_id}.jpg"
        shutil.copy(source_frame_path, dest)
        return str(dest)

    def save_result(self, record: ScoutRecord) -> str:
        dest = self.results_dir / f"{record.capture_id}.json"
        with open(dest, "w") as f:
            json.dump(asdict(record), f, indent=2)
        return str(dest)

    def list_unsynced(self) -> list[ScoutRecord]:
        unsynced: list[ScoutRecord] = []
        for result_file in sorted(self.results_dir.glob("*.json")):
            with open(result_file) as f:
                data = json.load(f)
            if not data.get("synced_to_cyberwave", False):
                unsynced.append(ScoutRecord.from_dict(data))
        return unsynced

    def mark_synced(self, capture_id: str) -> None:
        result_file = self.results_dir / f"{capture_id}.json"
        if not result_file.exists():
            return
        with open(result_file) as f:
            data = json.load(f)
        data["synced_to_cyberwave"] = True
        with open(result_file, "w") as f:
            json.dump(data, f, indent=2)
