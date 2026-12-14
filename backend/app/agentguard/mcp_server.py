"""DealTrace's pre-sign check as an MCP tool, for any AI agent that speaks the Model Context Protocol.

Runs on stdin/stdout (newline-delimited JSON-RPC 2.0, the MCP stdio transport) with one tool, dealtrace_precheck,
which calls POST /api/v1/agent/precheck with the agent's API key. Settings come from the environment:

    DEALTRACE_API_URL   where the API runs (default http://localhost:8000)
    DEALTRACE_API_KEY   a key with the precheck:run scope (dealtrace agent key)

Start it with `dealtrace agent mcp` (or `python -m app.agentguard.mcp_server`) from an MCP client's server config.
Nothing is logged to stdout except protocol messages; errors go to stderr.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, TextIO

from app.agentguard.schemas import AgentCheckIn
from app.core.config import APP_VERSION

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
TOOL = "dealtrace_precheck"
DESCRIPTION = (
    "Check an F&I menu with DealTrace BEFORE offering it to a car buyer in California. Send the deal number and the "
    "menu you are about to offer (APR, term, down payment, add-on products with price and coverage, disclosures). "
    "DealTrace runs every active CARS Act and policy rule on it and answers decision = block, allow_with_warnings or "
    "allow, with the cited law and a suggested fix for each rule that fired. On block, do not offer the menu: apply "
    "the fixes and check again. Every check is recorded in DealTrace's hash-chained audit log."
)


def tool_schema() -> dict[str, Any]:
    return {"name": TOOL, "title": "DealTrace pre-sign check", "description": DESCRIPTION,
            "inputSchema": AgentCheckIn.model_json_schema()}  # fmt: skip


def call_api(arguments: dict[str, Any], url: str, key: str, timeout: float = 30) -> tuple[bool, str]:
    """(ok, text): the API's JSON answer, or what went wrong."""
    if not key:
        return (
            False,
            "DEALTRACE_API_KEY is not set. Create a key with `dealtrace agent key` and set it in the server env.",
        )
    if not url.startswith(("http://", "https://")):
        return False, f"DEALTRACE_API_URL must start with http:// or https:// (got {url})."
    body = AgentCheckIn.model_validate(arguments).model_dump(mode="json", exclude_none=True)
    req = urllib.request.Request(f"{url.rstrip('/')}/api/v1/agent/precheck", data=json.dumps(body).encode(),  # noqa: S310
                                 headers={"Content-Type": "application/json", "X-API-Key": key}, method="POST")  # fmt: skip
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (http or https only, checked above)
            return True, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return False, f"DealTrace answered {exc.code}: {exc.read().decode('utf-8', 'replace')[:1000]}"
    except (urllib.error.URLError, TimeoutError) as exc:
        return False, f"DealTrace is not reachable at {url}: {exc}"


def handle(msg: dict[str, Any], url: str, key: str) -> dict[str, Any] | None:
    """The reply to one JSON-RPC message, or None for a notification."""
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:  # notifications (initialized, cancelled) need no reply
        return None
    params = msg.get("params") or {}

    def ok(result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

    if method == "initialize":
        asked = params.get("protocolVersion")
        return ok({"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "dealtrace", "version": APP_VERSION},
                   "instructions": "Call dealtrace_precheck before offering any F&I menu; never offer a blocked one."})  # fmt: skip
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [tool_schema()]})
    if method == "tools/call":
        if params.get("name") != TOOL:
            return err(-32602, f"Unknown tool {params.get('name')}")
        try:
            good, text = call_api(params.get("arguments") or {}, url, key)
        except ValueError as exc:  # the arguments do not match the schema
            good, text = False, f"Invalid arguments: {exc}"
        result: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": not good}
        if good:
            result["structuredContent"] = json.loads(text)
        return ok(result)
    return err(-32601, f"Method not found: {method}")


def serve(stdin: TextIO, stdout: TextIO, url: str, key: str) -> None:
    for line in stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            reply: dict[str, Any] | None = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        else:
            reply = handle(msg, url, key) if isinstance(msg, dict) else None
        if reply is not None:
            stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
            stdout.flush()


def main() -> None:
    url = os.environ.get("DEALTRACE_API_URL", "http://localhost:8000")
    key = os.environ.get("DEALTRACE_API_KEY", "")
    print(f"dealtrace MCP server: {TOOL} -> {url}", file=sys.stderr)
    serve(sys.stdin, sys.stdout, url, key)


if __name__ == "__main__":
    main()
