"""The agent guardrail without a database: the MCP server's protocol replies and the decision an agent gets."""

from __future__ import annotations

import io
import json
from typing import Any

import pytest

from app.agentguard import mcp_server


def _rpc(*messages: dict[str, Any], junk: bool = False) -> list[dict[str, Any]]:
    out = io.StringIO()
    stdin = io.StringIO("".join(json.dumps(m) + "\n" for m in messages) + ("not json\n" if junk else ""))
    mcp_server.serve(stdin, out, "http://localhost:8000", "k")
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_mcp_handshake_lists_the_precheck_tool() -> None:
    init, tools, unknown, parse_error = _rpc(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},  # no reply
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
        junk=True,
    )
    assert init["result"]["protocolVersion"] == "2025-03-26" and "tools" in init["result"]["capabilities"]
    tool = tools["result"]["tools"][0]
    assert tool["name"] == "dealtrace_precheck" and "block" in tool["description"]
    assert {"deal_id", "menu", "agent"} <= set(tool["inputSchema"]["properties"])
    assert unknown["error"]["code"] == -32601 and parse_error["error"]["code"] == -32700


def test_mcp_tool_call_returns_the_api_answer_or_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: dict[str, Any] = {}

    def fake(arguments: dict[str, Any], url: str, key: str, timeout: float = 30) -> tuple[bool, str]:
        sent.update(arguments)
        return True, json.dumps({"decision": "block", "reasons": [{"rule_key": "CA.CARS.EV_OIL_CHANGE"}]})

    monkeypatch.setattr(mcp_server, "call_api", fake)
    (reply,) = _rpc({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                     "params": {"name": "dealtrace_precheck", "arguments": {"deal_id": "DT-20009"}}})  # fmt: skip
    assert reply["result"]["isError"] is False and reply["result"]["structuredContent"]["decision"] == "block"
    assert sent == {"deal_id": "DT-20009"}
    (wrong,) = _rpc({"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "other"}})
    assert wrong["error"]["code"] == -32602


def test_mcp_without_a_key_or_with_a_bad_url_says_what_to_fix() -> None:
    ok, text = mcp_server.call_api({"deal_id": "DT-20009"}, "http://localhost:8000", "")
    assert not ok and "dealtrace agent key" in text
    ok, text = mcp_server.call_api({"deal_id": "DT-20009"}, "file:///etc/passwd", "k")
    assert not ok and "http://" in text


def test_the_decision_follows_the_worst_warning() -> None:
    from types import SimpleNamespace

    from app.presign.service import decision

    assert decision(SimpleNamespace(status="red")) == "block"  # type: ignore[arg-type]
    assert decision(SimpleNamespace(status="amber")) == "allow_with_warnings"  # type: ignore[arg-type]
    assert decision(SimpleNamespace(status="green")) == "allow"  # type: ignore[arg-type]
