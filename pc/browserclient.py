"""The task tools' way to the browser extension: through the agent (/local/browser, the local key), which holds the link
(browserlink.py). Each process (one task's desk tools) has its own tab key, so a task's searches and pages all go in one
tab of its own and two tasks never share one."""

import json
import os
import urllib.error
import urllib.request

import broker

TAB_KEY = os.environ.get("AURORA_TASK_ID") or f"task-{os.getpid()}"


class BrowserError(Exception):
    pass


def call(op, timeout=40, **args):
    args = {k: v for k, v in args.items() if v is not None}
    if isinstance(args.get("tab"), str) and args["tab"].strip().isdigit():
        args["tab"] = int(args["tab"])                  # an id from web_tabs, sent as text
    if args.get("tab") in (None, "", "aurora"):
        args.pop("tab", None)
        args.setdefault("key", TAB_KEY)
    port = broker._port()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/local/browser",
                                 data=json.dumps({"op": op, "args": args, "timeout": timeout}).encode(),
                                 headers={"Authorization": f"Bearer {broker.key()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout + 10) as r:
            out = json.load(r)
    except urllib.error.URLError as e:
        raise BrowserError(f"Aurora PC did not answer: {e}") from None
    if not out.get("ok"):
        raise BrowserError(out.get("error") or "failed")
    return out.get("data")
