"""
Tests for the Document MCP Server live endpoint.
Covers: initialize, tools/list, tools/call (success + unknown doc).
"""

import json
import ssl
import time
import urllib.request
import urllib.error

# Corporate proxy uses a self-signed cert in the chain; disable verification.
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

URL = "https://dptwk2nvj7ni7f3gvxfeg575i40lpfon.lambda-url.us-west-2.on.aws/"

PASS = "\033[32mPASS\033[0m"
FAIL = "\033[31mFAIL\033[0m"


def post(payload: dict) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10, context=_SSL_CTX) as resp:
        return json.loads(resp.read())


def timed_post(payload: dict) -> tuple[dict, float]:
    """POST and return (response, elapsed_seconds)."""
    start = time.perf_counter()
    resp = post(payload)
    elapsed = time.perf_counter() - start
    return resp, elapsed


def check(label: str, condition: bool, detail: str = ""):
    status = PASS if condition else FAIL
    suffix = f"  ({detail})" if detail else ""
    print(f"  [{status}] {label}{suffix}")
    return condition


def run_tests():
    results = []
    timings = []
    total_start = time.perf_counter()

    # ── Test 1: initialize ────────────────────────────────────────────────────
    print("\n── initialize ──")
    resp, elapsed = timed_post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    timings.append(("initialize", elapsed))
    print(f"  → {elapsed * 1000:.0f} ms")
    r = results
    r.append(check("jsonrpc field is '2.0'", resp.get("jsonrpc") == "2.0"))
    r.append(check("id echoed back", resp.get("id") == 1))
    result = resp.get("result", {})
    r.append(check("protocolVersion present", "protocolVersion" in result, result.get("protocolVersion", "")))
    r.append(check("serverInfo.name is 'document-mcp-server'", result.get("serverInfo", {}).get("name") == "document-mcp-server"))
    r.append(check("capabilities.tools present", "tools" in result.get("capabilities", {})))

    # ── Test 2: tools/list ───────────────────────────────────────────────────
    print("\n── tools/list ──")
    resp, elapsed = timed_post({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    timings.append(("tools/list", elapsed))
    print(f"  → {elapsed * 1000:.0f} ms")
    tools = resp.get("result", {}).get("tools", [])
    tool_names = [t["name"] for t in tools]
    r.append(check("returns at least one tool", len(tools) >= 1))
    r.append(check("get_document tool is listed", "get_document" in tool_names))
    get_doc_tool = next((t for t in tools if t["name"] == "get_document"), {})
    r.append(check("get_document has inputSchema", "inputSchema" in get_doc_tool))
    r.append(check("inputSchema requires document_name",
                   "document_name" in get_doc_tool.get("inputSchema", {}).get("required", [])))

    # ── Test 3: tools/call — known document ──────────────────────────────────
    print("\n── tools/call: campaign_promotion_guidelines ──")
    resp, elapsed = timed_post({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "get_document", "arguments": {"document_name": "campaign_promotion_guidelines"}},
    })
    timings.append(("tools/call (campaign_promotion_guidelines)", elapsed))
    print(f"  → {elapsed * 1000:.0f} ms")
    result = resp.get("result", {})
    content = result.get("content", [])
    text = content[0].get("text", "") if content else ""
    r.append(check("isError is False", result.get("isError") is False))
    r.append(check("content is non-empty", len(text) > 100, f"{len(text)} chars"))
    r.append(check("document contains expected header", "BIG BUYS" in text))
    r.append(check("document contains BOGO section", "BUY ONE GET ONE" in text))

    # ── Test 4: tools/call — unknown document ────────────────────────────────
    print("\n── tools/call: unknown document ──")
    resp, elapsed = timed_post({
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {"name": "get_document", "arguments": {"document_name": "nonexistent_doc"}},
    })
    timings.append(("tools/call (unknown doc)", elapsed))
    print(f"  → {elapsed * 1000:.0f} ms")
    result = resp.get("result", {})
    content = result.get("content", [])
    error_text = content[0].get("text", "") if content else ""
    r.append(check("isError is True for unknown doc", result.get("isError") is True))
    r.append(check("error message mentions 'not found'", "not found" in error_text.lower(), error_text[:80]))

    # ── Test 5: notification (no id) — expects empty 200 ────────────────────
    print("\n── notification (no id) ──")
    resp, elapsed = timed_post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
    timings.append(("notification", elapsed))
    print(f"  → {elapsed * 1000:.0f} ms")
    r.append(check("returns empty body for notification", resp == {}))

    # ── Test 6: resources/list — returns empty list ──────────────────────────
    print("\n── resources/list ──")
    resp, elapsed = timed_post({"jsonrpc": "2.0", "id": 5, "method": "resources/list", "params": {}})
    timings.append(("resources/list", elapsed))
    print(f"  → {elapsed * 1000:.0f} ms")
    r.append(check("resources/list returns 200 with result", "result" in resp))
    r.append(check("resources list is empty", resp.get("result", {}).get("resources") == []))

    # ── Test 7: prompts/list — returns empty list ────────────────────────────
    print("\n── prompts/list ──")
    resp, elapsed = timed_post({"jsonrpc": "2.0", "id": 6, "method": "prompts/list", "params": {}})
    timings.append(("prompts/list", elapsed))
    print(f"  → {elapsed * 1000:.0f} ms")
    r.append(check("prompts/list returns 200 with result", "result" in resp))
    r.append(check("prompts list is empty", resp.get("result", {}).get("prompts") == []))

    # ── Test 8: unknown method — proper JSON-RPC error, not HTTP 4xx ─────────
    print("\n── unknown method ──")
    resp, elapsed = timed_post({"jsonrpc": "2.0", "id": 7, "method": "unknown/method", "params": {}})
    timings.append(("unknown/method", elapsed))
    print(f"  → {elapsed * 1000:.0f} ms")
    r.append(check("unknown method returns JSON-RPC error object", "error" in resp))
    r.append(check("error code is -32601 (Method not found)", resp.get("error", {}).get("code") == -32601))
    r.append(check("no 'result' key on error response", "result" not in resp))

    # ── Summary ───────────────────────────────────────────────────────────────
    total_elapsed = time.perf_counter() - total_start
    passed = sum(r)
    total = len(r)
    print(f"\n{'─' * 45}")
    print(f"  Result: {passed}/{total} checks passed")
    print(f"  Timings:")
    for name, t in timings:
        print(f"    {name}: {t * 1000:.0f} ms")
    print(f"  Total: {total_elapsed * 1000:.0f} ms")
    if passed == total:
        print(f"  \033[32mAll tests passed.\033[0m")
    else:
        print(f"  \033[31m{total - passed} check(s) failed.\033[0m")
    return passed == total


if __name__ == "__main__":
    import sys
    ok = run_tests()
    sys.exit(0 if ok else 1)
