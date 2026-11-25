"""Panels on Aurora's home screen over ADP (docs/SCREEN.md): show and hide need the "show" scope (a Level 1 device
may have it), and a button pressed on a panel comes back to its device as an action."""

import asyncio

import pytest

import adp

from test_channel import finish, paired, until
from test_voice_level2 import Rig, speaker


class ShowRig(Rig):
    def __init__(self, tmp_path, scopes=None):
        super().__init__(tmp_path, scopes)
        self.shown = []

    async def _request(self, device_id, op, args):
        if op in ("show", "hide"):
            self.shown.append((device_id, op, args))
            return {"ok": True, "key": f"{device_id}:{args.get('id')}", "errors": []}
        return await super()._request(device_id, op, args)


def test_show_needs_its_scope_and_actions_come_back(tmp_path):
    async def main():
        rig = ShowRig(tmp_path, scopes=["show"])
        await rig.hub.start()
        dev = speaker(wants=["show"])
        pressed = []
        dev.on_action = lambda panel, button, label: pressed.append((panel, button, label))
        task = await paired(rig, dev)
        panel = {"id": "kapi", "title": "Doorbell", "pop": 30, "blocks": [{"text": "Someone at the door"},
                                                                          {"buttons": ["Open"]}]}
        r = await dev.request_async("show", panel)
        assert r == {"ok": True, "key": "camera:kapi", "errors": []}
        assert rig.shown[-1] == ("camera", "show", panel)
        await dev.request_async("hide", {"id": "kapi"})
        assert rig.shown[-1][1] == "hide"
        # the hub sends a press back
        assert await rig.hub.send("camera", {"t": "action", "panel": "kapi", "button": "Open", "label": "Open"})
        await until(lambda: pressed)
        assert pressed == [("kapi", "Open", "Open")]
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_show_without_the_scope_is_denied(tmp_path):
    async def main():
        rig = ShowRig(tmp_path, scopes=["listen"])
        await rig.hub.start()
        dev = speaker()
        task = await paired(rig, dev)
        with pytest.raises(adp.AdpError) as e:
            await dev.request_async("show", {"id": "x", "blocks": [{"text": "hi"}]})
        assert e.value.code == "denied"
        assert rig.shown == []
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())
