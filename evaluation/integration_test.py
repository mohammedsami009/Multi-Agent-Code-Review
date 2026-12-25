"""
Runtime integration test harness for Multi-Agent Code Review System.
Sends requests to the running backend and validates responses.
"""
import requests
import json
import time
import sys

BASE_URL = "http://127.0.0.1:8000"
TIMEOUT = 180  # 3 minutes max per request

# ── Test payloads ──

PYTHON_VULNERABLE = {
    "code": """import os
import sqlite3
import json  # unused import

def run_command():
    user_input = input("Enter command: ")
    os.system(user_input)  # OS command injection

def get_user(username):
    conn = sqlite3.connect("app.db")
    cursor = conn.cursor()
    query = "SELECT * FROM users WHERE name = '" + username + "'"  # SQL injection
    cursor.execute(query)
    return cursor.fetchall()
""",
    "filename": "vulnerable.py",
    "language": "python"
}

PYTHON_CLEAN = {
    "code": """def add(a: int, b: int) -> int:
    \"\"\"Add two integers and return the result.\"\"\"
    return a + b

def multiply(a: int, b: int) -> int:
    \"\"\"Multiply two integers and return the result.\"\"\"
    return a * b
""",
    "filename": "clean.py",
    "language": "python"
}

JS_VULNERABLE = {
    "code": """const express = require('express');
const app = express();

// XSS vulnerability
app.get('/search', (req, res) => {
    var query = req.query.q;
    res.send('<h1>Results for: ' + query + '</h1>');
});

// Sequential async in loop (performance)
async function fetchAll(urls) {
    const results = [];
    for (const url of urls) {
        const resp = await fetch(url);  // await in loop
        results.push(await resp.json());
    }
    return results;
}

// Maintainability: deeply nested, eval, no-var
function processData(a, b, c, d, e, f) {
    var x = eval(a);
    if (x) {
        if (b) {
            if (c) {
                if (d) {
                    console.log("too deep");
                }
            }
        }
    }
}
""",
    "filename": "app.js",
    "language": "javascript"
}


def test_health():
    """Test 0: Health check"""
    try:
        r = requests.get(f"{BASE_URL}/health", timeout=5)
        return r.status_code == 200 and r.json().get("status") == "ok"
    except Exception as e:
        print(f"  Health check failed: {e}")
        return False


def test_review(payload, label):
    """Send a review request and return (success, response_json, elapsed_ms)"""
    print(f"\n{'='*60}")
    print(f"TEST: {label}")
    print(f"{'='*60}")

    start = time.time()
    try:
        r = requests.post(f"{BASE_URL}/review", json=payload, timeout=TIMEOUT)
        elapsed = int((time.time() - start) * 1000)
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        print(f"  REQUEST FAILED: {e} ({elapsed}ms)")
        return False, {"error": str(e)}, elapsed

    print(f"  Status: {r.status_code} ({elapsed}ms)")

    if r.status_code != 200:
        print(f"  Error body: {r.text[:500]}")
        return False, {"status_code": r.status_code, "body": r.text[:500]}, elapsed

    data = r.json()
    print(f"  Status Field: {data.get('status')}")
    print(f"  Language: {data.get('language')}")
    print(f"  Total issues: {data.get('total_issues')}")
    print(f"  Summary: {data.get('summary', '')[:200]}")
    print(f"  Fixed code present: {bool(data.get('fixed_code', '').strip())}")
    print(f"  Processing time: {data.get('processing_time_ms')}ms")
    if data.get("errors"):
        print(f"  Errors ({len(data['errors'])}):")
        for err in data["errors"]:
            print(f"    - {err.get('agent')}: {err.get('error', '')[:120]}")
    if data.get("static_findings") is not None:
        sf = data["static_findings"]
        print(f"  Static findings: security={len(sf.get('security_findings', []))}, perf={len(sf.get('performance_findings', []))}, maint={len(sf.get('maintainability_findings', []))}")

    if data.get("issues"):
        print(f"  Issues breakdown:")
        for i, issue in enumerate(data["issues"]):
            print(f"    [{i}] {issue['severity'].upper()} | {issue['category']} | {issue['issue_type']} | "
                  f"line {issue['line']} | agent={issue['agent']} | confidence={issue['confidence']}")
    else:
        print(f"  No issues found.")

    return True, data, elapsed


def test_stream(payload, label):
    """Send a stream request and return ordered events"""
    print(f"\n{'='*60}")
    print(f"SSE TEST: {label}")
    print(f"{'='*60}")

    start = time.time()
    events = []
    try:
        r = requests.post(f"{BASE_URL}/stream", json=payload, timeout=TIMEOUT, stream=True)
        for line in r.iter_lines(decode_unicode=True):
            if line and line.startswith("data: "):
                raw = line[6:]
                try:
                    evt = json.loads(raw)
                    event_name = evt.get("event", "unknown")
                    events.append(event_name)
                    elapsed = int((time.time() - start) * 1000)

                    if event_name in ("security_done", "performance_done", "maintainability_done"):
                        n = len(evt.get("issues", []))
                        print(f"  [{elapsed:>6}ms] {event_name} — {n} issues")
                    elif event_name == "synthesis_done":
                        n = len(evt.get("issues", []))
                        print(f"  [{elapsed:>6}ms] {event_name} — {n} final issues")
                    else:
                        print(f"  [{elapsed:>6}ms] {event_name} {json.dumps({k:v for k,v in evt.items() if k != 'event'}) if len(evt) > 1 else ''}")
                except json.JSONDecodeError:
                    pass
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        print(f"  STREAM FAILED: {e} ({elapsed}ms)")
        return events

    return events


if __name__ == "__main__":
    test_name = sys.argv[1] if len(sys.argv) > 1 else "all"

    if test_name in ("health", "all"):
        ok = test_health()
        print(f"Health check: {'PASS' if ok else 'FAIL'}")
        if not ok and test_name == "all":
            print("Server not running. Aborting.")
            sys.exit(1)

    if test_name in ("nokey", "all_nokey"):
        test_review(PYTHON_VULNERABLE, "Python Vulnerable (NO API KEY)")
        test_stream(PYTHON_VULNERABLE, "SSE Python Vulnerable (NO API KEY)")

    if test_name in ("python_vuln", "all"):
        test_review(PYTHON_VULNERABLE, "Python Vulnerable Code")

    if test_name in ("python_clean", "all"):
        test_review(PYTHON_CLEAN, "Python Clean Code")

    if test_name in ("js_vuln", "all"):
        test_review(JS_VULNERABLE, "JavaScript Vulnerable Code")

    if test_name in ("sse", "all"):
        events = test_stream(PYTHON_VULNERABLE, "SSE Python Vulnerable")
        expected = ["language", "tools_done", "security_done", "performance_done",
                    "maintainability_done", "synthesis_done", "done"]
        # Check all expected events present (order of agent dones may vary)
        present = set(events)
        missing = set(expected) - present
        if missing:
            print(f"  MISSING events: {missing}")
        else:
            print(f"  All expected events received: PASS")
        # Check language and tools_done come first
        if events[:2] == ["language", "tools_done"]:
            print(f"  Event ordering (language, tools_done first): PASS")
        else:
            print(f"  Event ordering: FAIL — got {events[:2]}")
        # Check done is last
        if events[-1] == "done":
            print(f"  'done' is last event: PASS")
        else:
            print(f"  'done' is last: FAIL — last was {events[-1]}")
