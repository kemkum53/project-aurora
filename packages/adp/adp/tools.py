"""A device's tools and events as manifest entries (ADP v1 §7), and tool results as MCP content.

    @dev.tool("Turn the camera", risk="medium")
    def turn(direction: adp.Enum("left", "right"), degrees: int = 30): ...

The input schema comes from the parameters: str, int, float, bool, list, dict, adp.Enum(...), and a default
value makes a parameter optional. Anything else can be given whole with schema={...}.
"""

import base64
import inspect
import re

NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
RISKS = ("low", "medium", "high")
_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


class Enum:
    """A parameter that takes one of a few values: adp.Enum("left", "right")."""

    def __init__(self, *values):
        if not values:
            raise ValueError("Enum needs values")
        self.values = list(values)


class Image:
    """A tool result that is a picture: return adp.Image(jpeg_bytes) (or png)."""

    def __init__(self, data, mime="image/jpeg"):
        self.data, self.mime = bytes(data), mime


def _param_schema(annotation):
    if isinstance(annotation, Enum):
        return {"enum": annotation.values}
    if annotation in _TYPES:
        return {"type": _TYPES[annotation]}
    return {}


def schema_of(fn):
    props, required = {}, []
    for name, p in inspect.signature(fn).parameters.items():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        s = _param_schema(p.annotation)
        if p.default is inspect.Parameter.empty:
            required.append(name)
        elif p.default is not None:
            s["default"] = p.default
        props[name] = s
    out = {"type": "object", "properties": props}
    if required:
        out["required"] = required
    return out


class Tool:
    """confirm: the device's own "ask me first" (§7): calls without the user's yes are refused here, whatever
    the hub allows."""

    def __init__(self, fn, description, name=None, risk="low", schema=None, confirm=False):
        self.name = name or fn.__name__
        if not NAME.match(self.name):
            raise ValueError(f"tool name {self.name!r}: lowercase letters, digits and _")
        if risk not in RISKS:
            raise ValueError(f"risk: one of {RISKS}")
        self.fn, self.description, self.risk, self.confirm = fn, description, risk, bool(confirm)
        self.schema = schema or schema_of(fn)

    def manifest(self):
        out = {"name": self.name, "description": self.description, "inputSchema": self.schema, "risk": self.risk}
        if self.confirm:
            out["confirm"] = True
        return out

    def check_args(self, args):
        """Refuse arguments the schema does not allow (names, enum values, basic types)."""
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
        props = self.schema.get("properties", {})
        extra = set(args) - set(props)
        if extra:
            raise ValueError(f"unknown arguments: {', '.join(sorted(extra))}")
        missing = [r for r in self.schema.get("required", []) if r not in args]
        if missing:
            raise ValueError(f"missing arguments: {', '.join(missing)}")
        for k, v in args.items():
            s = props.get(k, {})
            if "enum" in s and v not in s["enum"]:
                raise ValueError(f"{k}: one of {s['enum']}")
            t = s.get("type")
            ok = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list,
                  "object": dict}.get(t)
            if ok and (not isinstance(v, ok) or (t in ("integer", "number") and isinstance(v, bool))):
                raise ValueError(f"{k}: {t} expected")


EXTERNAL_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")


class ExternalTool(Tool):
    """A tool that already has an MCP description (from a plugin, another MCP server): it keeps its schema and
    runs through the device's handler, handler(name, args, call) where call has .confirmed and .secrets."""

    def __init__(self, spec, handler):
        name = str(spec.get("name") or "")
        if not EXTERNAL_NAME.match(name):
            raise ValueError(f"tool name {name!r}")
        risk = spec.get("risk") or "low"
        if risk not in RISKS:
            raise ValueError(f"{name}: risk one of {RISKS}")
        self.name, self.fn, self.risk, self.confirm = name, handler, risk, bool(spec.get("confirm"))
        self.description = str(spec.get("description") or "")
        self.schema = spec.get("inputSchema") or {"type": "object", "properties": {}}
        self.meta = spec.get("_meta") if isinstance(spec.get("_meta"), dict) else None

    def manifest(self):
        out = super().manifest()
        if self.meta:
            out["_meta"] = self.meta
        return out

    def check_args(self, args):
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")


def content(result):
    """A tool's return value as an MCP content list."""
    if result is None:
        return [{"type": "text", "text": "ok"}]
    if isinstance(result, Image):
        return [{"type": "image", "data": base64.b64encode(result.data).decode(), "mimeType": result.mime}]
    if isinstance(result, (bytes, bytearray)):
        return [{"type": "image", "data": base64.b64encode(result).decode(), "mimeType": "image/jpeg"}]
    if isinstance(result, list) and all(isinstance(c, dict) and "type" in c for c in result):
        return result
    if isinstance(result, (dict, list)):
        import json
        return [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]
    return [{"type": "text", "text": str(result)}]
