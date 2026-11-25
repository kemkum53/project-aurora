"""A minimal MCP server over stdio (standard library only), for Aurora's own abilities.

    from mcpserve import Server
    srv = Server("web")

    @srv.tool("Search the web.", {"query": {"type": "string"}}, required=["query"])
    def search(query):
        return {...}            # dict/list -> JSON text; str -> text; ("image", mime, b64) -> image;
                                # ("content", [items]) -> MCP content items as they are

    srv.run()                   # stdio; or in the hub process: mcphost.register("web", srv)

A description can be a function: it is called at every tools/list, so it can carry live state
(the saved camera positions, the home devices and whether they are on).

    srv.context = lambda: "The user is at home."

is what the assistant should always know from this server (its core memory: where
the user is, running tasks). It is served as the MCP resource aurora://context and put into every
prompt by the hub.
"""

import json
import sys
import traceback

CONTEXT_URI = "aurora://context"


class Server:
    def __init__(self, name, version="1"):
        self.name, self.version = name, version
        self.tools = {}
        self.context = None

    def tool(self, description, properties=None, required=None, name=None):
        def wrap(fn):
            self.tools[name or fn.__name__] = (fn, {
                "name": name or fn.__name__, "description": description,
                "inputSchema": {"type": "object", "properties": properties or {}, "required": required or []}})
            return fn
        return wrap

    @staticmethod
    def _content(out):
        if isinstance(out, tuple) and out and out[0] == "image":
            return [{"type": "image", "mimeType": out[1], "data": out[2]}]
        if isinstance(out, tuple) and out and out[0] == "content":
            return out[1]
        if isinstance(out, str):
            return [{"type": "text", "text": out}]
        return [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]

    def handle(self, msg):
        method, params = msg.get("method"), msg.get("params") or {}
        if method == "initialize":
            return {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}, **({"resources": {}} if self.context else {})}, "serverInfo": {"name": self.name, "version": self.version}}
        if method == "tools/list":
            return {"tools": [{**schema, "description": schema["description"]() if callable(schema["description"])
                               else schema["description"]} for _, schema in self.tools.values()]}
        if method == "tools/call":
            fn = self.tools.get(params.get("name"), (None,))[0]
            if fn is None:
                return {"content": [{"type": "text", "text": f"unknown tool {params.get('name')}"}], "isError": True}
            try:
                return {"content": self._content(fn(**(params.get("arguments") or {})))}
            except Exception as e:
                traceback.print_exc(file=sys.stderr)
                return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"[:500]}], "isError": True}
        if method == "resources/list":
            return {"resources": [{"uri": CONTEXT_URI, "name": "context", "mimeType": "text/plain"}]
                    if self.context else []}
        if method == "resources/read":
            if params.get("uri") != CONTEXT_URI or not self.context:
                raise LookupError(params.get("uri"))
            return {"contents": [{"uri": CONTEXT_URI, "mimeType": "text/plain", "text": self.context() or ""}]}
        if method == "ping":
            return {}
        raise LookupError(method)

    def run(self):
        out = sys.stdout.buffer
        for line in sys.stdin.buffer:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "id" not in msg:
                continue                    # notifications
            try:
                reply = {"jsonrpc": "2.0", "id": msg["id"], "result": self.handle(msg)}
            except LookupError as e:
                reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"no method {e}"}}
            out.write((json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8"))
            out.flush()
