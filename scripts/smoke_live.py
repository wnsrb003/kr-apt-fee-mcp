"""End-to-end check against a real streamable-http server.

    uv run python scripts/smoke_live.py            # sample dataset (no key needed)
    KR_APT_DATA_MODE=live uv run python scripts/smoke_live.py   # live data.go.kr

Starts ``kr_apt_fee_mcp.server`` on a free port, waits for ``/health``, then does what
an MCP client does: initialize, tools/list, and a tools/call per tool.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import urllib.request

from fastmcp import Client

HOST = "127.0.0.1"
TIMEOUT = 45.0


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def wait_for_health(port: int) -> dict:
    deadline = asyncio.get_event_loop().time() + TIMEOUT
    last: Exception | None = None
    while asyncio.get_event_loop().time() < deadline:
        try:
            with urllib.request.urlopen(f"http://{HOST}:{port}/health", timeout=2) as response:
                return json.loads(response.read().decode())
        except Exception as exc:  # noqa: BLE001 - retry until the server binds
            last = exc
            subprocess.run(["sleep", "0.3"], check=False)
    raise SystemExit(f"server did not become healthy: {last}")


async def main() -> int:
    port = free_port()
    env = {**os.environ, "PORT": str(port), "LOG_LEVEL": "WARNING"}
    env.setdefault("KR_APT_DATA_MODE", "sample")
    log = open("/tmp/kr-apt-fee-smoke.log", "wb")  # noqa: SIM115 - kept for the error path
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "kr_apt_fee_mcp.server"],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        health = wait_for_health(port)
        print(f"health: {json.dumps(health, ensure_ascii=False)}")

        async with Client(f"http://{HOST}:{port}/mcp") as client:
            tools = await client.list_tools()
            print(f"\ntools/list ({len(tools)}): {', '.join(tool.name for tool in tools)}")
            for tool in tools:
                print(f"  - {tool.name}: {tool.title} · required={tool.inputSchema.get('required', [])}")

            calls = [
                ("search_apartment_complex", {"query": "래미안"}),
                ("get_apt_maintenance_fee", {"kapt_code": "S10001", "months": 2, "exclusive_area_m2": 84.97}),
                (
                    "calculate_long_term_repair_refund",
                    {
                        "kapt_code": "S10001",
                        "exclusive_area_m2": 84.97,
                        "start_date": "2024-03-15",
                        "end_date": "2026-12-10",
                    },
                ),
                (
                    "compare_apt_maintenance_fees",
                    {"kapt_codes": ["S10001", "S10002", "S10005"], "months": 6, "group_by_season": True},
                ),
                ("get_fee_item_glossary", {"topic": "repair"}),
            ]
            for name, args in calls:
                result = await client.call_tool(name, args)
                data = result.data
                print(f"\n{name} -> verdict={data['verdict']} data_mode={data['data_mode']}")
                print(f"  {data['summary_ko']}")
                if data.get("fallback_reason"):
                    print(f"  fallback: {data['fallback_reason'][:120]}")

        print("\nOK: initialize / tools/list / tools/call all succeeded over streamable-http")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()
        log.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
