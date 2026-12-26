"""Opt-in AimDK v3.2 adapter; verified external status/permission gate mandatory.

The HTTP fields are from the official v3.2 skill playback interface. The status
provider is an application callback, NOT an invented vendor SDK API.
"""
import asyncio
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .core import NAMES

SUFFIX = "/rpc/aimdk.protocol.MotionCommandService/SendMotionCommand"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, "Redirect forbidden", headers, fp)


def load_config(path):
    cfg = json.loads(Path(path).read_text())
    if cfg.get("firmware") != "3.2.x" or cfg.get("approved") is not True:
        raise ValueError("Confirm installed firmware and event-team approval")
    url = urlparse(cfg.get("motion_url", ""))
    if (url.scheme not in ("http", "https") or not url.hostname
            or url.username or url.password or url.query or url.fragment or url.path != SUFFIX):
        raise ValueError("Provide verified exact motion RPC URL")
    resources = cfg.get("resources", {})
    if not resources:
        raise ValueError("No approved motion resources")
    for name, resource in resources.items():
        if (name not in NAMES or not isinstance(resource["motion_id"], str)
                or not resource["motion_id"].startswith("/")
                or not resource["motion_id"].endswith(".mcap")
                or ".." in resource["motion_id"].split("/")
                or not isinstance(resource["duration_ms"], int)
                or not 100 <= resource["duration_ms"] <= 5000):
            raise ValueError(f"Invalid approved resource: {name}")
    return cfg


class AimDKAdapter:
    """Only a fresh provider of actual safety state can authorize each action.

    status() must be async and return 'ready' (safe/owned/neutral), 'busy'
    (our action executing), or 'unsafe'. Never substitute a constant.
    """
    def __init__(self, cfg, status):
        self.cfg = cfg
        self.status = status
        self.allowed = frozenset(cfg["resources"])
        self.disarmed = False
        self.owned = False

    async def is_ready(self):
        return not self.disarmed and not self.owned and await self.status() == "ready"

    def _send(self, payload):
        req = Request(self.cfg["motion_url"], data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
        with build_opener(NoRedirect).open(req, timeout=2) as response:
            result = json.loads(response.read(65536))
        if (result.get("state") != "CommonState_SUCCESS"
                or str(result.get("header", {}).get("code")) != "0"):
            raise RuntimeError("Motion RPC not acknowledged")

    async def execute(self, name):
        if name not in self.allowed or not await self.is_ready():
            raise RuntimeError("Motion not authorized or ready")
        resource = self.cfg["resources"][name]
        self.owned = True
        try:
            await asyncio.to_thread(self._send, {
                "motion_id": resource["motion_id"], "duration_ms": resource["duration_ms"],
                "cmd_end": True, "cmd_pause": False, "cmd_reset": False, "cmd_repeat": False,
            })
            # Acknowledgement is NOT completion. Observe busy followed by verified idle.
            seen_busy = False
            deadline = asyncio.get_running_loop().time() + resource["duration_ms"]/1000 + 2
            while asyncio.get_running_loop().time() < deadline:
                state = await self.status()
                if state == "unsafe":
                    raise RuntimeError("Unsafe/unknown motion state")
                if state == "busy":
                    seen_busy = True
                elif state == "ready" and seen_busy:
                    self.owned = False
                    return
                elif state != "ready":
                    raise RuntimeError("Unexpected status")
                await asyncio.sleep(.05)
            raise TimeoutError("Motion completion not verified")
        except BaseException:
            self.disarmed = True
            raise

    async def cancel(self):
        # Network cancellation cannot undo an accepted physical command.
        # Do not invent a safe reset procedure; disarm and request operator intervention.
        self.disarmed = True
        print("MOTION DISARMED: operator must verify the robot's approved safe state.",
              flush=True)
