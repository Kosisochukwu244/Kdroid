from __future__ import annotations

import base64
import time
from dataclasses import dataclass
import requests
from kdroid.config import config

CYBERWAVE_API_BASE = "https://api.cyberwave.com/api/v1"
GPT_5_4_MODEL_UUID = "b46f01c6-be38-4936-806b-cf398329e96c"


@dataclass
class WorkflowResult:
    run_uuid: str
    prompt: str
    triggered_at: float
    raw_response: str


class WorkflowTrigger:
    def __init__(self):
        self._session = requests.Session()
        self._session.headers.update({"Authorization": f"Bearer {config.cyberwave_api_key}"})

    def trigger(self, frame_bytes: bytes, prompt: str | None = None, timeout: float = 25.0) -> WorkflowResult:
        prompt = prompt or config.default_prompt
        encoded = base64.b64encode(frame_bytes).decode("ascii")
        resp = self._session.post(
            f"{CYBERWAVE_API_BASE}/mlmodels/{GPT_5_4_MODEL_UUID}/run",
            json={"prompt": prompt, "image_base64": encoded},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        return WorkflowResult(
            run_uuid=data.get("workload_uuid", ""),
            prompt=prompt,
            triggered_at=time.time(),
            raw_response=data.get("result") or data.get("output") or str(data),
        )
