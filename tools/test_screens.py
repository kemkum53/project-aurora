"""Screens (hub/app/screens.py): a browser added with a code gets its own key, kept as a hash, removable.

    python tools/test_screens.py
"""

import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))

import screens  # noqa: E402


def main():
    tmp = pathlib.Path(tempfile.mkdtemp())
    st = screens.start(str(tmp))

    r = st.request("Mac · Safari", "192.168.1.20")
    assert len(r["code"]) == 6 and r["code"].isdigit()
    assert st.collect(r["pair_id"], "wrong poll") == {"state": "expired"}, "another browser cannot collect"
    assert st.collect(r["pair_id"], r["poll"]) == {"state": "pending"}
    assert [q["code"] for q in st.requests()] == [r["code"]], "the screen that is in sees the same code"
    print("request, code on both sides: ok")

    out = st.approve(r["pair_id"], by="hub key")
    got = st.collect(r["pair_id"], r["poll"])
    assert got["state"] == "approved" and got["key"] and got["screen"] == out["screen"]
    assert st.collect(r["pair_id"], r["poll"]) == {"state": "expired"}, "the key is handed out once"
    assert st.check(got["key"]) == out["screen"] and st.check("nope") is None and st.check("") is None
    stored = (tmp / "screens.json").read_text(encoding="utf-8")
    assert got["key"] not in stored, "only the hash is kept"
    print("approve, key once, only its hash stored: ok")

    st2 = screens.Screens(os.path.join(tmp, "screens.json"))       # after a restart
    assert st2.check(got["key"]) == out["screen"]
    st2.rename(out["screen"], "  Mac   work  ")
    assert st2.list()[0]["name"] == "Mac work"
    st2.remove(out["screen"])
    assert st2.check(got["key"]) is None and st2.list() == []
    print("kept across a restart, renamed, removed (key stops at once): ok")

    q = st.request("x", "10.0.0.9")
    st.reject(q["pair_id"])
    assert st.collect(q["pair_id"], q["poll"]) == {"state": "rejected"}
    try:
        st.approve(q["pair_id"])
        raise AssertionError("a rejected request cannot be approved")
    except ValueError:
        pass
    for _ in range(screens.MAX_PER_SOURCE):
        st.request("spam", "10.0.0.66")
    try:
        st.request("spam", "10.0.0.66")
        raise AssertionError("one address cannot flood the list")
    except ValueError:
        pass
    c = st.request("y", "10.0.0.8")
    st.cancel(c["pair_id"], "not its poll")
    assert any(q["pair_id"] == c["pair_id"] for q in st.requests()), "only the asking browser cancels"
    st.cancel(c["pair_id"], c["poll"])
    assert not any(q["pair_id"] == c["pair_id"] for q in st.requests())
    print("reject, cancel, limits: ok")

    import hub
    hub.HUB_TOKEN = "the-hub-key"
    r = st.request("Phone", "10.0.0.7")
    st.approve(r["pair_id"])
    key = st.collect(r["pair_id"], r["poll"])["key"]
    assert hub.Hub.is_user("the-hub-key") and hub.Hub.is_user(key)
    assert not hub.Hub.is_user("") and not hub.Hub.is_user("an-arm-key")
    print("the hub's key and a screen's key are the user's: ok")
    print("ALL OK")


if __name__ == "__main__":
    main()
