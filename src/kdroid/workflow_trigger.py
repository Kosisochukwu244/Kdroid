"""
Runs GPT-5.4 (via Cyberwave's ML model catalog) directly against a captured
camera frame for VLM plant-health assessment.

Calls POST /api/v1/mlmodels/{uuid}/run directly with `requests`, bypassing
the `cyberwave` SDK's `mlmodels.run()` / playground wrapper — that path has
a confirmed bug in this SDK version (playground.py calls
`api.param_serialize(...)` on the wrong object; should be
`api.api_client.param_serialize(...)`). Endpoint and payload schema
(MLModelRunSchema: prompt / image_base64 / image_url) confirmed directly
from the installed SDK's generated REST client source
(cyberwave/rest/api/default_api.py, cyberwave/rest/models/ml_model_run_schema.py).
See docs/ROADMAP.md Phase 1 notes for the full debugging trail.
"""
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
        self._session.headers.update(
            {"Authorization": f"Bearer {config.cyberwave_api_key}"}
        )

    def trigger(self, frame_bytes: bytes, prompt: str | None = None) -> WorkflowResult:
        prompt = prompt or config.default_prompt
        encoded_image = base64.b64encode(frame_bytes).decode("ascii")

        resp = self._session.post(
            f"{CYBERWAVE_API_BASE}/mlmodels/{GPT_5_4_MODEL_UUID}/run",
            json={
                "prompt": prompt,
                "image_base64": encoded_image,
            },
        )
        resp.raise_for_status()
        data = resp.json()

        return WorkflowResult(
            run_uuid=data.get("workload_uuid", ""),
            prompt=prompt,
            triggered_at=time.time(),
            raw_response=data.get("result") or data.get("output") or str(data),
        )


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("Usage: python -m kdroid.workflow_trigger <path_to_test_image.jpg>")
        sys.exit(1)

    with open(sys.argv[1], "rb") as f:
        image_bytes = f.read()

    trigger = WorkflowTrigger()
    result = trigger.trigger(image_bytes)
    print(f"Model call complete (workload_uuid={result.run_uuid})")
    print(f"Raw response:\n{result.raw_response}")
