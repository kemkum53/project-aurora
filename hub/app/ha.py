"""A small Home Assistant REST client: presence tells it home or away (sensor.aurora_home). Nothing else: the
home's devices are reached through Home Assistant's own MCP server (mcphost.home_assistant), and it is not a
notification channel (user, 2026-11-19)."""

import json
import logging
import os
import urllib.request

log = logging.getLogger("ha")

HA_URL = os.environ.get("HA_URL", "http://127.0.0.1:8123").rstrip("/")
HA_TOKEN = os.environ.get("HA_TOKEN", "")

class HomeAssistant:
    def __init__(self, url=HA_URL, token=HA_TOKEN):
        self.url, self.token = url, token
        self._states, self._at = [], 0.0

    @property
    def enabled(self):
        return bool(self.token)

    def _req(self, method, path, body=None, timeout=8):
        req = urllib.request.Request(f"{self.url}/api/{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        return json.loads(raw) if raw else None
