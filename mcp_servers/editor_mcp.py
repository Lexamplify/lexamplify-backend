#!/usr/bin/env python3
"""LexAmplify Editor MCP server (Phase 3c).

Exposes the canonical editor tools (utils.editor_tools.run_tool_server) over the
Model Context Protocol so external agents — Claude Desktop, the Executive
Assistant, any MCP client — can read and edit PDFs directly, as the third surface
alongside the interactive browser agent and the autonomous HTTP loop.

Transport: stdio, newline-delimited JSON-RPC 2.0 (the MCP stdio transport). This
is a deliberately dependency-free implementation (stdlib + utils.editor_tools) so
it runs anywhere without the pydantic-sensitive `mcp` SDK. It is NOT wired into
the Flask app; it is launched by an MCP client, e.g.:

    { "mcpServers": { "lexamplify-editor": {
        "command": "python", "args": ["mcp_servers/editor_mcp.py"] } } }

Tools operate on local files: mutating tools take `out_path` and write the result
there (never overwriting the source unless out_path == path). Destructive ops
(apply_redactions, delete_page, rotate_page, insert_blank_page) are honoured —
the MCP client / its user is responsible for approving them, mirroring the UI
approval gate.
"""
import base64
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.editor_tools import DESTRUCTIVE, run_tool_server, server_tool_defs  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "lexamplify-editor", "version": "1.0.0"}

# Read tools return data; mutating tools need an out_path to save to.
_READ = {"inspect", "find_text", "extract_text", "extract_tables", "word_count", "export"}


def _mcp_tools():
    """Translate the canonical server tool defs into MCP tool descriptors.

    Every tool gains a `path` (input PDF); mutating tools also take `out_path`.
    """
    out = []
    for d in server_tool_defs():
        fn = d["function"]
        name = fn["name"]
        props = dict(fn["parameters"].get("properties", {}))
        required = list(fn["parameters"].get("required", []))
        props = {"path": {"type": "string", "description": "Path to the input PDF."}, **props}
        required = ["path"] + required
        if name not in _READ:
            props["out_path"] = {"type": "string", "description": "Where to write the edited PDF."}
            required.append("out_path")
        desc = fn["description"]
        if name in DESTRUCTIVE:
            desc += " DESTRUCTIVE — confirm with the user before calling."
        out.append({"name": name, "description": desc,
                    "inputSchema": {"type": "object", "properties": props, "required": required}})
    return out


def _call_tool(name, args):
    args = dict(args or {})
    path = args.pop("path", None)
    out_path = args.pop("out_path", None)
    if not path or not os.path.isfile(path):
        return {"ok": False, "error": f"input PDF not found: {path}"}
    with open(path, "rb") as f:
        pdf = f.read()
    new_bytes, obs = run_tool_server(name, args, pdf)
    if name not in _READ and obs.get("ok"):
        target = out_path or path
        with open(target, "wb") as f:
            f.write(new_bytes)
        obs["written"] = target
    return obs


def _handle(req):
    """Return a JSON-RPC response dict, or None for notifications."""
    method = req.get("method")
    rid = req.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        }}
    if method in ("notifications/initialized", "initialized"):
        return None  # notification, no reply
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": _mcp_tools()}}
    if method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name")
        try:
            obs = _call_tool(name, params.get("arguments") or {})
            is_error = not obs.get("ok", True)
            return {"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": json.dumps(obs)[:8000]}],
                "isError": is_error,
            }}
        except Exception as e:  # noqa: BLE001
            return {"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(e)[:300]})}],
                "isError": True,
            }}
    # Unknown method.
    if rid is not None:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return None


def main():
    # The real stdout carries ONLY JSON-RPC. Redirect any library chatter
    # (warnings, prints) to stderr while handling a request so it can never
    # corrupt the protocol stream.
    real_out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        sys.stdout = sys.stderr
        try:
            resp = _handle(req)
        finally:
            sys.stdout = real_out
        if resp is not None:
            real_out.write(json.dumps(resp) + "\n")
            real_out.flush()


if __name__ == "__main__":
    main()
