"""A tiny ADP device to try pairing with an Aurora hub.

    python examples/demo_device.py aurora.local          # or the hub's IP

It prints the six-digit code; approve it on Aurora's Devices page when the codes match. Then ask Aurora
"roll a die on the demo device" and it rolls a die here. Ctrl+C stops it; --unpair unpairs it first.
"""

import logging
import random
import sys
import threading

sys.path.insert(0, __file__.rsplit("examples", 1)[0])
import adp  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
dev = adp.Device(kind="demo", name="Demo device", sw="demo 0.1", store=adp.store.default("aurora-adp-demo"),
                 wants=["notify"])


@dev.tool("Roll a die on the demo device and say the number")
def roll(sides: int = 6):
    return f"rolled {random.randint(1, max(2, sides))} on a d{sides}"


@dev.tool("Format the demo device's disk (a pretend high-risk tool)", risk="high")
def wipe():
    return "pretended to wipe everything"


def show(st):
    if st["state"] == "pairing" and st["code"]:
        print(f"\n   Pairing code: {st['code'][:3]} {st['code'][3:]}   (approve it on Aurora's Devices page)\n", flush=True)
    else:
        print(f"   [{st['state']}] {st.get('device_id') or ''} {st.get('error') or ''}", flush=True)


dev.on_status = show
if "--unpair" in sys.argv:
    threading.Timer(3, dev.unpair).start()
if dev.identity is None:
    dev.pair(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "aurora.local")
try:
    dev.run()
except KeyboardInterrupt:
    pass
