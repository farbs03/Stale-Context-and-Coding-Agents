"""Model-endpoint readiness and outage handling for the cluster vLLM server.

The server runs as a chain of ~4 h Slurm standby jobs (phase2/cluster/LAPTOP_HANDOFF.md), so
it disappears for several minutes (longer if the queue is busy) every few hours. A model call
that fails because the server is gone is not an agent failure: the model wrapper below waits
until the endpoint answers again and re-sends the same request, so the run continues in its
still-running container. Every outage is recorded and excluded from the run's active time.
If the server stays away longer than the configured limit, the run ends as `EndpointOutage`,
which the runner classifies as an infrastructure error (retried later, never scored).
"""

from __future__ import annotations

import os
import time
from typing import Any, Callable

import requests

POLL_SECONDS = 30
# Exception class names that mean "the server is unreachable or broken", not "the request was bad".
OUTAGE_EXCEPTION_NAMES = {"APIConnectionError", "APITimeoutError", "Timeout",
                          "ServiceUnavailableError", "InternalServerError", "BadGatewayError"}
# How many times a request may fail with an outage-type error while the endpoint looks healthy.
MAX_HEALTHY_FAILURES = 3


class EndpointOutage(RuntimeError):
    """The model endpoint stayed unreachable longer than the configured limit."""


def _headers(cfg: dict[str, Any]) -> dict[str, str]:
    key = os.environ.get(cfg["model"]["api_key_env"], "")
    return {"Authorization": f"Bearer {key}"} if key else {}


def endpoint_ok(cfg: dict[str, Any]) -> bool:
    """True when GET /v1/models answers 200 and lists the configured model id."""
    m = cfg["model"]
    try:
        r = requests.get(m["api_base"].rstrip("/") + "/models", timeout=15, headers=_headers(cfg))
        return r.status_code == 200 and m["hf_id"] in [x["id"] for x in r.json().get("data", [])]
    except (requests.RequestException, ValueError):
        return False


def server_version(cfg: dict[str, Any]) -> str | None:
    """vLLM version from GET /version at the server root, or None if unavailable."""
    base = cfg["model"]["api_base"].rstrip("/").removesuffix("/v1")
    try:
        r = requests.get(base + "/version", timeout=15, headers=_headers(cfg))
        return r.json().get("version") if r.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return None


def wait_for_endpoint(probe: Callable[[], bool], max_wait_s: float,
                      poll_s: float = POLL_SECONDS, sleep: Callable[[float], None] = time.sleep,
                      clock: Callable[[], float] = time.monotonic) -> float:
    """Block until probe() is true. Returns seconds waited; raises EndpointOutage on timeout."""
    t0 = clock()
    while not probe():
        waited = clock() - t0
        if waited >= max_wait_s:
            raise EndpointOutage(f"model endpoint unreachable for {waited / 60:.0f} min")
        sleep(min(poll_s, max(1.0, max_wait_s - waited)))
    return clock() - t0


def is_outage_error(e: BaseException) -> bool:
    return any(c.__name__ in OUTAGE_EXCEPTION_NAMES for c in type(e).__mro__)


def make_model_class(probe: Callable[[], bool], max_wait_s: float,
                     sleep: Callable[[float], None] = time.sleep):
    """LitellmModel subclass whose query() survives server restarts.

    mini-swe-agent's own retry (tenacity, MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT attempts) runs
    first; if the error that escapes it is outage-type, wait for the endpoint and resend.
    """
    from minisweagent.models.litellm_model import LitellmModel

    class OutageTolerantModel(LitellmModel):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.outages: list[dict[str, Any]] = []

        def query(self, messages, **kwargs) -> dict:
            healthy_failures = 0
            while True:
                try:
                    return super().query(messages, **kwargs)
                except Exception as e:  # noqa: BLE001 - re-raised unless it is an outage
                    if not is_outage_error(e):
                        raise
                    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
                    t0 = time.monotonic()
                    up = probe()
                    if up:
                        healthy_failures += 1
                        if healthy_failures > MAX_HEALTHY_FAILURES:
                            raise
                    else:
                        wait_for_endpoint(probe, max_wait_s, sleep=sleep)
                    self.outages.append({"started_at": started, "error": type(e).__name__,
                                         "endpoint_was_up": up,
                                         "wait_s": round(time.monotonic() - t0, 1)})

    return OutageTolerantModel
