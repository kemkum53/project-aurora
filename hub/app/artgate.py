"""A picture Aurora has drawn for the screen (an SVG), behind gates (docs/SCREEN.md, "Drawn panels").

The panels' blocks look the same every time; for a richer card (a parcel on its way, a trip, a match) Aurora can
have one drawn. What is drawn may come from a mail or a page, and a page can carry words written to fool (a fake
"enter your password" box). So:

1. Data in, a picture out. The designer is a model call of its own with no tools, that sees only the data Aurora
   passes (short strings and numbers, cleaned: no addresses, no mail addresses), never the mail or the page.
2. The SVG is rebuilt from an allow list: shapes, text, gradients, clip paths. No scripts, no events, no links, no
   foreign objects, no outside resources (url(...) only to its own #ids), no entities.
3. Its words are checked: every text in it must be one of the data's own strings (or a part of one, or a number
   or a sign). A text that is not is dropped, so it cannot say what the data did not.
4. The screen shows it as an <img>: an image's SVG runs nothing and loads nothing. The hub serves it with a
   locked-down Content-Security-Policy too.
"""

import base64
import json
import logging
import re
import xml.etree.ElementTree as ET

log = logging.getLogger("artgate")

SVG_NS = "http://www.w3.org/2000/svg"
MAX_SVG = 60_000
MAX_DATA = 3_000
TAGS = {"svg", "g", "defs", "title", "desc", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text",
        "tspan", "linearGradient", "radialGradient", "stop", "clipPath", "mask", "pattern", "filter", "feGaussianBlur",
        "feOffset", "feBlend", "feMerge", "feMergeNode", "feFlood", "feComposite", "feColorMatrix", "feDropShadow",
        "symbol", "marker"}
ATTRS = {"id", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height", "d", "points",
         "viewBox", "preserveAspectRatio", "transform", "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width",
         "stroke-opacity", "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset", "opacity",
         "font-family", "font-size", "font-weight", "font-style", "letter-spacing", "text-anchor",
         "dominant-baseline", "alignment-baseline", "dx", "dy", "offset", "stop-color", "stop-opacity",
         "gradientUnits", "gradientTransform", "spreadMethod", "fx", "fy", "clip-path", "clipPathUnits", "mask",
         "maskUnits", "patternUnits", "patternTransform", "filter", "stdDeviation", "in", "in2", "result", "mode",
         "operator", "values", "type", "flood-color", "flood-opacity", "style", "class", "rotate", "textLength",
         "lengthAdjust", "markerWidth", "markerHeight", "refX", "refY", "orient", "marker-start", "marker-end",
         "marker-mid", "vector-effect"}
# url(...) only to the picture's own ids; no CSS that loads or runs
BAD_VALUE = re.compile(r"url\(\s*['\"]?(?!#)|@import|expression\s*\(|javascript:|data:|behavior\s*:|-moz-binding", re.I)
ADDRESS = re.compile(r"\b(?:https?://|www\.)\S+|\b[\w.+-]+@[\w-]+\.[\w.]+", re.I)
UNKNOWN = {"unknown", "n/a", "none", "null", "-", "?", "belirsiz", "bilinmiyor", "yok", "bilinmeyen"}
SIGN = re.compile(r"^[\W\d_]{0,12}$|^.{0,2}$", re.S)

DESIGN = (
    "You draw one card as an SVG for a home screen: a dark, softly glowing look (deep violet #0D0716 to #2A1748, "
    "accents #B57CFF and #8FB4FF, green #34D399 for done, amber #FBBF24 for waiting, red #F87171 for a problem), "
    "rounded shapes, clear hierarchy, large readable text, generous spacing, simple icons drawn with paths. "
    "viewBox 0 0 640 {h}, width 640. Use only the strings in the data for any text, exactly as they are (you may "
    "cut a long one); add no words of your own, no addresses, no instructions, nothing to type or press. No "
    "scripts, links, images, foreignObject or <style> element (colours and fonts as attributes); fonts: system-ui, "
    "sans-serif. Answer with the SVG only.")


class Refused(ValueError):
    pass


def clean_data(data, depth=0):
    """The data the designer may see: strings (no addresses, at most 160 characters), numbers, lists, objects."""
    if depth > 4:
        return None
    if isinstance(data, dict):
        return {str(k)[:30]: v for k, v in ((k, clean_data(v, depth + 1)) for k, v in list(data.items())[:24])
                if v not in (None, "", [], {})}
    if isinstance(data, (list, tuple)):
        return [v for v in (clean_data(x, depth + 1) for x in list(data)[:20]) if v not in (None, "", [], {})]
    if isinstance(data, bool) or isinstance(data, (int, float)):
        return data
    if data is None:
        return None
    s = ADDRESS.sub("", " ".join(str(data).split()))
    if s.lower() in UNKNOWN:
        return None                 # "carrier: unknown" is not worth a line on a card
    return s[:160] or None


def strings(data):
    """Every string and number in the data (what the picture may say)."""
    if isinstance(data, dict):
        return [s for v in data.values() for s in strings(v)]
    if isinstance(data, list):
        return [s for v in data for s in strings(v)]
    return [str(data)] if data is not None else []


def _fold(s):
    return " ".join(s.lower().split())


def _local(tag):
    return tag.split("}", 1)[-1] if isinstance(tag, str) else ""


def _says_ok(text, allowed):
    """A text the data says: one of its strings or a part of one, a number or a sign, or such parts joined by
    " · ", "/", "|", "-", "," ("Trendyol · Yurtiçi" from two strings)."""
    t = _fold(text)
    if not t or SIGN.match(t) or any(t in a for a in allowed):
        return True
    parts = [x.strip() for x in re.split(r"\s[·|/–-]\s|,\s|\s·|·\s", t) if x.strip()]
    return len(parts) > 1 and all(SIGN.match(x) or any(x in a for a in allowed) for x in parts)


def sanitize(svg, words):
    """(clean SVG text, dropped texts). Raises Refused when it is not an SVG it can rebuild."""
    if not isinstance(svg, str) or len(svg) > MAX_SVG * 2:
        raise Refused("too big")
    m = re.search(r"<svg\b.*</svg>", svg, re.S | re.I)
    if not m:
        raise Refused("no svg")
    svg = re.sub(r"<!--.*?-->", "", m.group(0), flags=re.S)     # comments (models write them): nothing kept
    if re.search(r"<!|<\?", svg):
        raise Refused("entities, a doctype or processing instructions")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as e:
        raise Refused(f"not well formed: {e}") from None
    if _local(root.tag) != "svg":
        raise Refused("not an svg")
    allowed = [_fold(w) for w in words if w]
    dropped = []

    def rebuild(el):
        tag = _local(el.tag)
        if tag not in TAGS:
            return None
        out = ET.Element(tag)
        for k, v in el.attrib.items():
            name = _local(k)
            if k.startswith("{") and not k.startswith("{" + SVG_NS):
                continue                      # xlink:href and other namespaces: links and outside things
            if name not in ATTRS or name.lower().startswith("on") or BAD_VALUE.search(v or ""):
                continue
            out.set(name, v[:4000])
        if tag in ("text", "tspan", "title", "desc"):
            own = (el.text or "").strip()
            if own and not _says_ok(own, allowed):
                dropped.append(own[:60])
                if tag in ("title", "desc"):
                    return None
            elif el.text:
                out.text = el.text
        for child in el:
            c = rebuild(child)
            if c is not None:
                out.append(c)
            if child.tail and child.tail.strip():
                if _says_ok(child.tail, allowed):
                    (c if c is not None else out).tail = child.tail
                else:
                    dropped.append(child.tail.strip()[:60])
        return out

    clean = rebuild(root)
    clean.set("xmlns", SVG_NS)
    text = ET.tostring(clean, encoding="unicode")
    if len(text) > MAX_SVG:
        raise Refused("too big")
    return text, dropped


def data_url(svg):
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode()


def draw(data, style="", chat=None, height=360):
    """{svg data address, dropped texts} for the data, or Refused. chat(messages) -> the model's text (no tools)."""
    data = clean_data(data)
    blob = json.dumps(data, ensure_ascii=False)
    if not data or len(blob) > MAX_DATA:
        raise Refused("no data" if not data else "too much data for one card")
    h = max(200, min(900, int(height or 360)))
    messages = [{"role": "system", "content": DESIGN.format(h=h)},
                {"role": "user", "content": "The card's data (JSON):\n" + blob +
                 (f"\n\nWhat it is for, and the look the user wants: {clean_data(style) or ''}" if style else "")}]
    reply = chat(messages)
    svg, dropped = sanitize(reply or "", strings(data))
    if dropped:
        log.info("drawn card: %d texts not in the data dropped: %s", len(dropped), dropped[:5])
    return {"src": data_url(svg), "dropped": dropped}
