"""A filter in front of an MCP server: what an Aurora task reads on the screen is masked before
Claude sees it.

    python mcp_privacy.py -- <server command...>      (in ~/.aurora/mcp.json for "windows")

Messages are relayed line by line (MCP stdio is one JSON-RPC message per line). Results of
tools/call are rewritten: text goes through the hub's redact (over ADP, through broker; passwords, codes, cards,
IBANs, keys become «secret:NAME»), and when the text or the window in front belongs to a private
zone ("Mom", a bank) the whole result, screenshots included, is replaced by a short note. If the
hub cannot be reached, text results are withheld rather than sent unfiltered.

Screenshots are read with Windows' own OCR (about 0.2 s for 1920x1080, CPU only) and the words the
same filter masks are painted over in black. Best effort: the OCR misses some lines (2 of 6 in a
test), so the accessibility text (Snapshot) stays the reliable way to read sensitive windows.
"""

import asyncio
import base64
import ctypes
import io
import json

from common import aurora_home
import subprocess
import sys
import threading
import time
import urllib.request

def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except OSError:
        pass


def front_title():
    import system
    return system.front_title()


def redact(text, window):
    """Masked by the hub's vault, through Aurora PC's channel (broker.py). Raises when it cannot be masked: the
    caller then withholds the text."""
    import broker
    try:
        return broker.call("redact", {"text": text, "window": window}, 10)
    except broker.BrokerError as e:
        raise OSError(str(e)) from None


def _ocr_lines(png):
    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    async def run():
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(png)
        await writer.store_async()
        stream.seek(0)
        bitmap = await (await BitmapDecoder.create_async(stream)).get_software_bitmap_async()
        return await OcrEngine.try_create_from_user_profile_languages().recognize_async(bitmap)
    return [[(w.text, w.bounding_rect) for w in line.words] for line in asyncio.run(run()).lines]


def mask_image(item, window):
    """One screenshot: OCR, mask through the hub, black boxes over secret words and private lines."""
    from PIL import Image, ImageDraw
    raw = base64.b64decode(item["data"])
    img = Image.open(io.BytesIO(raw))
    png = io.BytesIO()
    img.save(png, "PNG")
    lines = _ocr_lines(png.getvalue())
    if not lines:
        return item, 0
    texts = [" ".join(t for t, _ in words) for words in lines]
    checked = redact("\n".join(texts), window)
    masked = checked.get("text", "").split("\n")
    boxes = []
    for words, before, after in zip(lines, texts, masked):
        if after == before:
            continue
        kept = set(after.split())
        whole = after.strip() == "[private zone]"
        for text, r in words:
            if whole or text not in kept:
                boxes.append((r.x - 3, r.y - 3, r.x + r.width + 3, r.y + r.height + 3))
    if not boxes:
        return item, 0
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    for b in boxes:
        draw.rectangle(b, fill="black")
    out = io.BytesIO()
    fmt = "PNG" if "png" in (item.get("mimeType") or "") else "JPEG"
    img.save(out, fmt, **({"quality": 85} if fmt == "JPEG" else {}))
    return {**item, "data": base64.b64encode(out.getvalue()).decode()}, len(boxes)


def filter_result(tool, result):
    content = result.get("content") or []
    window = front_title()
    texts = [c.get("text", "") for c in content if c.get("type") == "text"]
    try:
        checked = [redact(t, window) for t in texts] or [redact("", window)]
    except Exception as e:
        log(f"{tool}: hub unreachable ({e}); result withheld")
        return {"content": [{"type": "text", "text": "Result withheld: the privacy filter is unreachable."}],
                "isError": True}
    private = sorted({z for c in checked for z in c.get("private") or []})
    if private:
        log(f"{tool}: private zone {private}; result withheld")
        return {"content": [{"type": "text", "text": f"Not shown: this belongs to a private zone ({', '.join(private)}). "
                                                     "Do not open or read it; tell the user it is private."}]}
    zone_seen = any(c.get("zone_seen") for c in checked)
    out, i = [], 0
    for c in content:
        if c.get("type") == "text":
            out.append({**c, "text": checked[i]["text"]})
            i += 1
        elif c.get("type") == "image" and zone_seen:
            # A private name is on screen (a chat list line with its preview): text lines are hidden,
            # the picture would still show them.
            log(f"{tool}: private name on screen; screenshot withheld")
            out.append({"type": "text", "text": "Screenshot withheld: a private zone is visible. Use Snapshot text."})
        elif c.get("type") == "image":
            try:
                masked_img, n = mask_image(c, window)
                if n:
                    log(f"{tool}: {n} word(s) masked in the screenshot")
                out.append(masked_img)
            except Exception as e:
                log(f"{tool}: screenshot OCR failed ({e}); withheld")
                out.append({"type": "text", "text": "Screenshot withheld: it could not be checked for secrets. "
                                                    "Use Snapshot text."})
        else:
            out.append(c)
    return {**result, "content": out}


# windows-mcp's Type always clicks its loc first. After ctrl+l or ctrl+f the field already has the
# focus, and a guessed loc moved it away (2026-11-16: "% price board" went to the middle monitor while
# Zen's address bar waited on the left one). Type with neither loc nor label is answered here: the
# text goes to the focused field through SendInput, no click.
TYPE_NOTE = (" Omit loc and label to type into the field that already has the focus (after ctrl+l, ctrl+f, "
             "a click): nothing is clicked. Never guess a loc for a field a shortcut just focused.")


def _send_keys(events):
    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", ctypes.c_ulong), ("u", _U)]

    for vk, scan, flags in events:
        inp = INPUT(type=1)
        inp.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.01)


def type_focused(args):
    """Type into the focused field: optional select-all + delete, the text as Unicode keys, optional Enter. Only
    into the window the task works in (desk._guard): never into another app the user has in front."""
    import desk
    desk._guard()
    KEYUP, UNICODE = 0x0002, 0x0004
    true = lambda v: v is True or str(v).lower() == "true"
    keys = []
    if true(args.get("clear")):
        keys += [(0x11, 0, 0), (0x41, 0, 0), (0x41, 0, KEYUP), (0x11, 0, KEYUP), (0x08, 0, 0), (0x08, 0, KEYUP)]
    text = str(args.get("text") or "").replace("\r\n", "\n")
    for ch in text:
        if ch == "\n":
            keys += [(0x0D, 0, 0), (0x0D, 0, KEYUP)]
            continue
        units = ch.encode("utf-16-le")
        for k in range(0, len(units), 2):
            u = int.from_bytes(units[k:k + 2], "little")
            keys += [(0, u, UNICODE), (0, u, UNICODE | KEYUP)]
    if true(args.get("press_enter")):
        keys += [(0x0D, 0, 0), (0x0D, 0, KEYUP)]
    _send_keys(keys)
    return {"content": [{"type": "text", "text": f"Typed {len(text)} characters into the focused field of "
                                                 f"'{front_title()}' (no click)."}]}


# windows-mcp calls after which the window in front is the one the task chose: keys and typing go there (desk._guard).
AIMS = {"App", "Click", "Switch", "Launch"}


def _aim_front():
    try:
        import desk
        desk._aim(ctypes.windll.user32.GetForegroundWindow())
    except Exception:       # noqa: BLE001 - no desk here: typing is not guarded
        pass


def _focus_call(msg):
    """A Type call with neither loc nor label: its arguments, else None."""
    p = msg.get("params") or {}
    a = p.get("arguments") or {}
    if p.get("name") != "Type" or a.get("label") not in (None, ""):
        return None
    loc = a.get("loc")
    return a if loc in (None, "", [], "focus", "focused") else None


def _patch_tools(result):
    for t in result.get("tools") or []:
        if t.get("name") == "Type":
            t["description"] = (t.get("description") or "").replace(" Provide either loc or label.", "") + TYPE_NOTE
            t.get("inputSchema", {}).get("required", []) and t["inputSchema"].update(
                required=[r for r in t["inputSchema"]["required"] if r not in ("loc", "label")])
    return result


def main():
    if "--" not in sys.argv:
        sys.exit("usage: mcp_privacy.py -- <server command>")
    cmd = sys.argv[sys.argv.index("--") + 1:]
    child = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    calls = {}           # request id -> tool name
    lists = set()        # request ids of tools/list
    lock = threading.Lock()
    out = sys.stdout.buffer
    out_lock = threading.Lock()

    def send(msg):
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        with out_lock:
            out.write(data)
            out.flush()

    def upstream():
        for line in sys.stdin.buffer:
            try:
                msg = json.loads(line)
                if isinstance(msg, dict) and msg.get("method") == "tools/call":
                    args = _focus_call(msg)
                    if args is not None:
                        try:
                            result = filter_result("Type", type_focused(args))
                        except Exception as e:
                            result = {"content": [{"type": "text", "text": f"Typing failed: {e}"}], "isError": True}
                        send({"jsonrpc": "2.0", "id": msg.get("id"), "result": result})
                        continue
                    with lock:
                        calls[msg.get("id")] = (msg.get("params") or {}).get("name", "")
                elif isinstance(msg, dict) and msg.get("method") == "tools/list":
                    with lock:
                        lists.add(msg.get("id"))
            except ValueError:
                pass
            child.stdin.write(line)
            child.stdin.flush()
        child.stdin.close()

    threading.Thread(target=upstream, daemon=True).start()
    for line in child.stdout:
        try:
            msg = json.loads(line)
            if isinstance(msg, dict):
                with lock:
                    tool = calls.pop(msg.get("id"), None)
                    listed = msg.get("id") in lists
                    lists.discard(msg.get("id"))
                if tool in AIMS and isinstance(msg.get("result"), dict) and not msg["result"].get("isError"):
                    _aim_front()
                if tool is not None and isinstance(msg.get("result"), dict):
                    msg["result"] = filter_result(tool, msg["result"])
                    line = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
                elif listed and isinstance(msg.get("result"), dict):
                    msg["result"] = _patch_tools(msg["result"])
                    line = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        except ValueError:
            pass
        with out_lock:
            out.write(line)
            out.flush()
    sys.exit(child.wait())


if __name__ == "__main__":
    main()
