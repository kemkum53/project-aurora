import json
import sys

import pytest

from adp import crypto, store
from adp.pairing import (DevicePairing, Identity, PairingDesk, PairingError, PENDING_S, b64, suggest_id, unb64)


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def hub():
    ca_key, ca_cert = crypto.new_ca()
    clock = Clock()
    return PairingDesk(ca_key, ca_cert, hub_name="Test hub", clock=clock), clock


def device(clock, **kw):
    return DevicePairing(crypto.new_key(), kw.pop("kind", "camera"), kw.pop("name", "Living room camera"),
                         ui="http://192.168.1.50:8091/", wants=kw.pop("wants", ["event:motion", "notify"]),
                         clock=clock, **kw)


def test_whole_pairing(hub):
    desk, clock = hub
    dev = device(clock)
    answer = desk.submit(json.loads(json.dumps(dev.request())), source="10.0.0.5")
    code = dev.accept(answer)
    assert len(code) == 6 and code.isdigit()
    [shown] = desk.pending()
    assert shown["code"] == code and shown["name"] == "Living room camera" and shown["wants"] == ["event:motion", "notify"]

    assert dev.finish(desk.collect(dev.pair_id, dev.poll_headers()["ADP-Sig"])) is None     # still waiting
    desk.approve(dev.pair_id, "camera", scopes=["event:motion", "ask"], tools={"turn": "allow"})
    ident = dev.finish(desk.collect(dev.pair_id, dev.poll_headers()["ADP-Sig"]))
    assert ident.device_id == "camera"
    assert ident.scopes == ["event:motion"]               # "ask" was not asked for, so not granted
    assert crypto.kind_of(ident.cert) == "camera"
    crypto.check_issued(ident.cert, desk.ca_cert)
    with pytest.raises(PairingError):                     # handed out once
        desk.collect(dev.pair_id, dev.poll_headers()["ADP-Sig"])


def test_swapped_device_key_changes_the_code(hub):
    """A man in the middle replaces the device's key: the hub's screen shows another code."""
    desk, clock = hub
    dev = device(clock)
    body = dev.request()
    body["key"] = b64(crypto.public_der(crypto.new_key()))
    answer = desk.submit(body, "10.0.0.5")
    assert dev.accept(answer) != desk.pending()[0]["code"]


def test_swapped_hub_authority_changes_the_code(hub):
    desk, clock = hub
    dev = device(clock)
    answer = desk.submit(dev.request(), "10.0.0.5")
    _, fake_ca = crypto.new_ca("evil")
    answer["hub_ca"] = b64(crypto.cert_der(fake_ca))
    assert dev.accept(answer) != desk.pending()[0]["code"]


def test_tls_certificate_must_come_from_the_named_authority(hub):
    desk, clock = hub
    dev = device(clock)
    answer = desk.submit(dev.request(), "10.0.0.5")
    other_key, other_ca = crypto.new_ca("other")
    server = crypto.issue_server(other_key, other_ca, crypto.new_key())
    with pytest.raises(PairingError):
        dev.accept(answer, server_cert_der=crypto.cert_der(server))
    good = crypto.issue_server(desk.ca_key, desk.ca_cert, crypto.new_key())
    assert dev.accept(answer, server_cert_der=crypto.cert_der(good))


def test_only_the_device_can_collect(hub):
    desk, clock = hub
    dev = device(clock)
    dev.accept(desk.submit(dev.request(), "10.0.0.5"))
    desk.approve(dev.pair_id, "camera")
    thief = DevicePairing(crypto.new_key(), "camera", "x", clock=clock)
    thief.pair_id = dev.pair_id
    with pytest.raises(PairingError) as e:
        desk.collect(dev.pair_id, thief.poll_headers()["ADP-Sig"])
    assert e.value.code == "denied"
    assert dev.finish(desk.collect(dev.pair_id, dev.poll_headers()["ADP-Sig"])).device_id == "camera"


def test_old_poll_signature_is_refused(hub):
    desk, clock = hub
    dev = device(clock)
    dev.accept(desk.submit(dev.request(), "10.0.0.5"))
    old = dev.poll_headers()["ADP-Sig"]
    clock.t += 300
    with pytest.raises(PairingError):
        desk.collect(dev.pair_id, old)


def test_rejected_and_expired(hub):
    desk, clock = hub
    dev = device(clock)
    dev.accept(desk.submit(dev.request(), "10.0.0.5"))
    desk.reject(dev.pair_id)
    with pytest.raises(PairingError):
        dev.finish(desk.collect(dev.pair_id, dev.poll_headers()["ADP-Sig"]))

    dev2 = device(clock)
    dev2.accept(desk.submit(dev2.request(), "10.0.0.5"))
    clock.t += PENDING_S + 1
    assert desk.pending() == []
    with pytest.raises(PairingError):
        desk.approve(dev2.pair_id, "camera")


def test_limits_per_source(hub):
    desk, clock = hub
    for _ in range(5):
        desk.submit(device(clock).request(), "10.0.0.5")
    with pytest.raises(PairingError) as e:
        desk.submit(device(clock).request(), "10.0.0.5")
    assert e.value.code == "busy"
    desk.submit(device(clock).request(), "10.0.0.6")          # another address still can


@pytest.mark.parametrize("change", [
    {"v": 2}, {"kind": "Camera!"}, {"name": ""}, {"name": "x" * 65}, {"name": "a\nb"}, {"ui": "file:///etc"},
    {"wants": ["vault:read"]}, {"key": "not-a-key"}, {"nonce": b64(b"short")}, {"level": 3},
])
def test_bad_requests(hub, change):
    desk, clock = hub
    body = {**device(clock).request(), **change}
    with pytest.raises(PairingError):
        desk.submit(body, "10.0.0.5")


def test_level1_cannot_get_level2_scopes(hub):
    desk, clock = hub
    with pytest.raises(PairingError) as e:
        desk.submit(device(clock, wants=["task"]).request(), "10.0.0.5")
    assert e.value.code == "denied"
    dev = device(clock, wants=["task", "ticket:unlock"], level=2)
    dev.accept(desk.submit(dev.request(), "10.0.0.5"))
    desk.approve(dev.pair_id, "pc", scopes=["task"])
    assert dev.finish(desk.collect(dev.pair_id, dev.poll_headers()["ADP-Sig"])).scopes == ["task"]


def test_certificate_for_another_key_is_refused(hub):
    desk, clock = hub
    dev = device(clock)
    dev.accept(desk.submit(dev.request(), "10.0.0.5"))
    desk.approve(dev.pair_id, "camera")
    answer = desk.collect(dev.pair_id, dev.poll_headers()["ADP-Sig"])
    answer["cert"] = b64(crypto.cert_der(crypto.issue_device(desk.ca_key, desk.ca_cert, crypto.new_key(),
                                                             "camera", "camera")))
    with pytest.raises(PairingError):
        dev.finish(answer)


def test_identity_store_roundtrip(hub, tmp_path):
    desk, clock = hub
    dev = device(clock)
    dev.accept(desk.submit(dev.request(), "10.0.0.5"))
    desk.approve(dev.pair_id, "camera", scopes=["notify"])
    ident = dev.finish(desk.collect(dev.pair_id, dev.poll_headers()["ADP-Sig"]))
    st = store.FileStore(tmp_path / "s")
    ident.save(st)
    back = Identity.load(st)
    assert back.device_id == "camera" and back.scopes == ["notify"]
    assert crypto.public_der(back.key) == crypto.public_der(ident.key)
    Identity.forget(st)
    assert Identity.load(st) is None and st.get("device.key")      # the key stays for the next pairing
    if sys.platform == "win32":
        raw = (tmp_path / "s" / "device.key.dpapi").read_bytes()
        assert b"PRIVATE KEY" not in raw                             # sealed on disk


def test_suggest_id():
    assert suggest_id("camera", set()) == "camera"
    assert suggest_id("camera", {"camera", "camera-2"}) == "camera-3"
    assert suggest_id("3d-printer", set()) == "d3d-printer"


def test_frame_is_unambiguous():
    assert crypto.frame("ab", "c") != crypto.frame("a", "bc")
    with pytest.raises(TypeError):
        crypto.frame(True)


def test_b64_roundtrip():
    assert unb64(b64(b"\x00\xffabc")) == b"\x00\xffabc"


def test_same_device_asking_again_replaces_its_request(hub):
    desk, clock = hub
    key = crypto.new_key()
    first = DevicePairing(key, "camera", "Camera", clock=clock)
    first.accept(desk.submit(first.request(), "10.0.0.5"))
    again = DevicePairing(key, "camera", "Camera", clock=clock)      # restarted: same key, new nonce
    again.accept(desk.submit(again.request(), "10.0.0.5"))
    [shown] = desk.pending()
    assert shown["code"] == again.code and shown["pair_id"] == again.pair_id
