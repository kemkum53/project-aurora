"""A real hub and real devices on localhost over TLS: pairing, calls, events, ask, unpairing from both sides."""

import asyncio
import ssl

import pytest
from websockets.asyncio.client import connect

import adp
from adp import crypto, store, tls
from adp.pairing import Identity


async def until(cond, timeout=10.0):
    end = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("timed out waiting")
        await asyncio.sleep(0.02)


def make_device(st=None, **kw):
    dev = adp.Device(kind="camera", name="Living room camera", ui="http://127.0.0.1:8091/", sw="test 1",
                     store=st or store.MemoryStore(), wants=kw.pop("wants", ["ask", "notify"]))

    @dev.tool("Turn the camera", risk="medium")
    def turn(direction: adp.Enum("left", "right"), degrees: int = 30):
        return f"turned {direction} {degrees}"

    @dev.tool("Open the door", risk="high")
    async def open_door():
        return "opened"

    @dev.tool("Breaks")
    def broken():
        raise RuntimeError("motor stuck")

    dev.event("motion", "Motion in view")
    return dev


class Rig:
    """A hub that approves every request as told, plus helpers."""

    def __init__(self, tmp_path, scopes=None):
        self.hub = adp.Hub(store.FileStore(tmp_path / "hub"), host="127.0.0.1", port=0, name="Test hub")
        self.scopes, self.events, self.notes, self.pending = scopes, [], [], []
        self.hub.on_pending = self._pending
        self.hub.on_event = lambda d, n, data: self.events.append((d, n, data))
        self.hub.on_notify = lambda d, title, text: self.notes.append((d, title, text))
        self.hub.on_ask = self._ask

    def _pending(self, req):
        self.pending.append(req)
        self.hub.approve(req["pair_id"], scopes=self.scopes)

    async def _ask(self, device_id, text, via, opts=None):
        return f"{device_id} asked ({via}): {text}"

    @property
    def addr(self):
        return f"127.0.0.1:{self.hub.port}"


async def paired(rig, dev):
    task = asyncio.ensure_future(dev.serve())
    await until(lambda: dev._loop is not None)
    dev.pair(rig.addr)
    await until(lambda: dev.status()["state"] == "connected")
    await until(lambda: (rig.hub.devices.get(dev.identity.device_id) or {}).get("manifest"))
    return task


async def finish(dev, task):
    await dev.stop()
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass


def test_pair_call_event_ask(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        dev = make_device()
        codes = []
        dev.on_status = lambda st: st["code"] and codes.append(st["code"])
        task = await paired(rig, dev)
        assert codes and codes[0] == rig.pending[0]["code"]          # the same code on both screens
        did = dev.identity.device_id
        assert did == "camera" and sorted(dev.identity.scopes) == ["ask", "event:motion", "notify"]

        assert await rig.hub.call(did, "turn", {"direction": "left"}) == [{"type": "text", "text": "turned left 30"}]
        with pytest.raises(adp.AdpError) as e:
            await rig.hub.call(did, "turn", {"direction": "up"})
        assert e.value.code == "bad_request"
        with pytest.raises(adp.AdpError) as e:
            await rig.hub.call(did, "fly")                            # not in the manifest
        assert e.value.code == "denied"
        with pytest.raises(adp.AdpError) as e:
            await rig.hub.call(did, "open_door")                      # high risk: ask the user first
        assert e.value.code == "needs_confirmation"
        assert (await rig.hub.call(did, "open_door", confirmed=True))[0]["text"] == "opened"
        with pytest.raises(adp.AdpError) as e:
            await rig.hub.call(did, "broken")
        assert e.value.code == "failed" and "motor stuck" in str(e.value)
        assert [t["name"] for t in rig.hub.tools(did)] == ["turn", "open_door", "broken"]

        await dev.emit_async("motion", {"zone": "door"})
        await dev.notify_async("Camera", "Someone is at the door")
        await until(lambda: rig.events and rig.notes)
        assert rig.events == [("camera", "motion", {"zone": "door"})]
        assert await dev.ask_async("turn on the light", via="voice") == "camera asked (voice): turn on the light"

        listed = rig.hub.device_list()[0]
        assert listed["online"] and listed["ui"] == "http://127.0.0.1:8091/"
        assert {t["name"]: t["permission"] for t in listed["tools"]} == {
            "turn": "allow", "open_door": "ask", "broken": "allow"}
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_scopes_are_enforced(tmp_path):
    async def main():
        rig = Rig(tmp_path, scopes=[])                                # the user granted nothing
        await rig.hub.start()
        dev = make_device()
        task = await paired(rig, dev)
        await dev.emit_async("motion", {})
        with pytest.raises(PermissionError):
            await dev.ask_async("open the door")
        await asyncio.sleep(0.2)
        assert rig.events == []
        rig.hub.devices["camera"]["tools"]["turn"] = "deny"            # the user switched a tool off
        with pytest.raises(adp.AdpError) as e:
            await rig.hub.call("camera", "turn", {"direction": "left"})
        assert e.value.code == "denied"
        assert "turn" not in [t["name"] for t in rig.hub.tools("camera")]
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_unpair_from_hub_while_connected(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        dev = make_device()
        told = []
        dev.on_unpaired = lambda: told.append(True)
        task = await paired(rig, dev)
        await rig.hub.revoke("camera")
        await until(lambda: dev.status()["state"] == "unpaired")
        assert told and dev.identity is None and Identity.load(dev.store) is None
        assert rig.hub.devices["camera"]["revoked"]
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_unpair_from_device(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        dev = make_device()
        task = await paired(rig, dev)
        await dev.unpair_async()
        await until(lambda: rig.hub.devices["camera"]["revoked"])
        assert dev.status()["state"] == "unpaired"
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_revoked_while_offline_and_restart(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        st = store.FileStore(tmp_path / "dev")
        dev = make_device(st)
        task = await paired(rig, dev)
        await finish(dev, task)

        again = make_device(st)                       # restart: the saved identity reconnects by itself
        assert again.status()["state"] == "connecting"
        t2 = asyncio.ensure_future(again.serve())
        await until(lambda: again.status()["state"] == "connected")
        await finish(again, t2)

        await rig.hub.revoke("camera")                # while it is off
        third = make_device(st)
        t3 = asyncio.ensure_future(third.serve())
        await until(lambda: third.status()["state"] == "unpaired")
        assert Identity.load(st) is None
        await finish(third, t3)
        await rig.hub.stop()
    asyncio.run(main())


def test_strangers_cannot_open_the_channel(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        url = f"wss://{rig.addr}/adp/v1/channel"

        # no client certificate: refused
        async with connect(url, ssl=tls.pairing_context(), subprotocols=["adp.v1"]) as ws:
            with pytest.raises(Exception):
                await asyncio.wait_for(ws.recv(), 5)
            assert ws.close_code == 4403

        # a certificate from another authority: the TLS handshake fails
        other_key, other_ca = crypto.new_ca("evil")
        key = crypto.new_key()
        fake = Identity(device_id="camera", key=key, cert=crypto.issue_device(other_key, other_ca, key, "camera", "camera"),
                        hub_ca=rig.hub.ca_cert, scopes=[])
        with pytest.raises((ssl.SSLError, OSError, Exception)):
            async with connect(url, ssl=tls.channel_context(fake), subprotocols=["adp.v1"]) as ws:
                await ws.send('{"t": "hello", "versions": [1]}')
                await asyncio.wait_for(ws.recv(), 5)

        # a hub with another authority: the device refuses it (pinned CA)
        other = adp.Hub(store.MemoryStore(), host="127.0.0.1", port=0)
        await other.start()
        dev = make_device()
        rig.hub.on_pending = lambda req: rig.hub.approve(req["pair_id"])
        task = await paired(rig, dev)
        await finish(dev, task)
        dev.identity.hub_addr = f"127.0.0.1:{other.port}"
        t2 = asyncio.ensure_future(dev.serve())
        await until(lambda: dev.status()["state"] == "offline")
        await finish(dev, t2)
        await other.stop()
        await rig.hub.stop()
    asyncio.run(main())


def test_wrong_path_is_404(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        with pytest.raises(Exception) as e:
            async with connect(f"wss://{rig.addr}/admin", ssl=tls.pairing_context()):
                pass
        assert "404" in str(e.value)
        await rig.hub.stop()
    asyncio.run(main())


def test_hub_set_up_again_then_pair_again(tmp_path):
    """The hub was installed again at the same address (a new home CA): the device says so and keeps its pairing
    (a wrong certificate alone must not unpair it); repair() pairs it with the new hub."""
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        dev = make_device()
        task = await paired(rig, dev)
        port = rig.hub.port
        await finish(dev, task)
        await rig.hub.stop()

        new = Rig(tmp_path / "again")
        new.hub = adp.Hub(store.FileStore(tmp_path / "hub2"), host="127.0.0.1", port=port, name="New hub")
        new.hub.on_pending = new._pending
        await new.hub.start()
        dev2 = make_device(dev.store)
        t2 = asyncio.ensure_future(dev2.serve())
        await until(lambda: dev2.status()["state"] == "hub_changed")
        assert dev2.identity is not None and "another home CA" in dev2.status()["error"]
        await dev2.repair_async()
        await until(lambda: dev2.status()["state"] == "connected")
        assert dev2.identity.hub_name == "New hub" and new.pending
        await finish(dev2, t2)
        await new.hub.stop()
    asyncio.run(main())
