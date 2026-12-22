#!/usr/bin/env python3
"""Smoke test: start the backend subprocess, exercise core paths, print PASS/FAIL.

Usage: python scripts/smoke_test.py
Uses only the standard library + httpx/websockets if available, else urllib.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
TOKEN = "smoke-test-token"
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http(method: str, url: str, payload: dict | None = None, auth: bool = True):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    if auth:
        req.add_header("X-Jarvis-Token", TOKEN)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode() or "{}")


def main() -> int:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    data_dir = tempfile.mkdtemp(prefix="jarvis-smoke-")
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    proc = subprocess.Popen(
        [sys.executable, str(BACKEND / "main.py"), "--port", str(port),
         "--token", TOKEN, "--data-dir", data_dir],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    try:
        # Wait for /health
        healthy = False
        deadline = time.time() + 30
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                status, body = http("GET", f"{base}/health", auth=False)
                if status == 200 and body.get("status") == "ok":
                    healthy = True
                    break
            except Exception:
                time.sleep(0.3)
        check("server starts and /health responds", healthy, f"port {port}")
        if not healthy:
            out = proc.stdout.read() if proc.stdout else ""
            print(out[-3000:])
            return 1

        status, telemetry = http("GET", f"{base}/api/telemetry")
        check("GET /api/telemetry", status == 200 and "cpu_percent" in telemetry
              and telemetry["memory"]["total"] > 0)

        try:
            http("GET", f"{base}/api/telemetry", auth=False)
            check("auth rejects missing token", False, "request unexpectedly succeeded")
        except urllib.error.HTTPError as exc:
            check("auth rejects missing token", exc.code == 401, f"HTTP {exc.code}")

        # WebSocket connect + telemetry push
        try:
            from websockets.sync.client import connect as ws_connect

            with ws_connect(f"ws://127.0.0.1:{port}/ws?token={TOKEN}", open_timeout=10) as ws:
                messages = [json.loads(ws.recv(timeout=10)) for _ in range(2)]
            types = [m.get("type") for m in messages]
            check("WebSocket connect + events", "connected" in types, f"types={types}")
        except Exception as exc:  # noqa: BLE001
            check("WebSocket connect + events", False, str(exc))

        status, result = http("POST", f"{base}/api/command", {"text": "what time is it"})
        check("command 'what time is it'", status == 200 and result.get("success")
              and result.get("action") == "time", result.get("reply", ""))

        status, saved = http("POST", f"{base}/api/command",
                             {"text": "remember that the smoke test ran today"})
        check("memory save via command", bool(saved.get("success")))
        status, recalled = http("POST", f"{base}/api/command",
                                {"text": "what do you remember about smoke test"})
        check("memory recall via command", "smoke test" in recalled.get("reply", ""),
              recalled.get("reply", "")[:120])

        status, diag = http("GET", f"{base}/api/diagnostics")
        check("GET /api/diagnostics", status == 200 and len(diag.get("checks", [])) >= 10,
              f"{len(diag.get('checks', []))} checks")

        failed = [r for r in RESULTS if not r[1]]
        print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} smoke checks passed")
        return 1 if failed else 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
