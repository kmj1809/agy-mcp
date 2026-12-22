"""File-queue bridge between Muse and the local agy MCP server.

Muse runs in the cloud and cannot spawn a stdio MCP server on this PC,
but it can read/write files here through the paired Windows app. This
bridge closes that gap:

1. Run it once on this PC and leave it running while collaborating:
       .venv\\Scripts\\python bridge.py
2. Muse drops a request file into ``queue/``:
       {"id": "20261221-143000-ask", "tool": "ask_antigravity",
        "arguments": {"prompt": "...", "cwd": "C:\\\\Workspace\\\\proj",
                      "mode": "plan"}}
3. The bridge calls the matching tool on ``server.py`` (spawned fresh
   per request over stdio) and writes ``results/<id>.json``:
       {"id": ..., "tool": ..., "ok": true, "text": "...",
        "finished_at": "..."}
   Processed requests are moved to ``done/`` (or ``failed/``).

Only the three tools from server.py can be called. Stop with Ctrl+C.
Anyone who can write into ``queue/`` can make `agy` work on this PC,
so only run the bridge while you actually want that collaboration.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE = Path(__file__).resolve().parent
QUEUE = BASE / "queue"
RESULTS = BASE / "results"
DONE = BASE / "done"
FAILED = BASE / "failed"
ALLOWED_TOOLS = {"ask_antigravity", "generate_image", "check_agy_usage"}
POLL_SECONDS = 2.0
MAX_PARSE_RETRIES = 5


async def call_tool(tool: str, arguments: dict) -> str:
    """Call one tool on a freshly spawned server.py over stdio."""
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(BASE / "server.py")],
        env=dict(os.environ),
    )
    timeout = float(arguments.get("timeout_sec", 180)) + 60
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await asyncio.wait_for(
                session.call_tool(tool, arguments), timeout=timeout
            )
    texts = [block.text for block in result.content if hasattr(block, "text")]
    return "\n".join(texts) if texts else "(empty tool result)"


def write_result(request_id: str, tool: str, ok: bool, text: str) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    payload = {
        "id": request_id,
        "tool": tool,
        "ok": ok,
        "text": text,
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }
    tmp = RESULTS / f"{request_id}.json.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(RESULTS / f"{request_id}.json")


def process(request_path: Path) -> None:
    request_id = request_path.stem
    tool = "unknown"
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        tool = request["tool"]
        arguments = request.get("arguments") or {}
        if tool not in ALLOWED_TOOLS:
            raise ValueError(f"tool not allowed: {tool!r}")
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be a JSON object")
        print(f"[{request_id}] {tool} ...", flush=True)
        text = asyncio.run(call_tool(tool, arguments))
        write_result(request_id, tool, ok=True, text=text)
        request_path.replace(DONE / request_path.name)
        print(f"[{request_id}] done -> results/{request_id}.json", flush=True)
    except Exception as exc:  # keep the bridge alive on any bad request
        write_result(request_id, tool, ok=False, text=f"Error: {exc}")
        try:
            request_path.replace(FAILED / request_path.name)
        except OSError:
            pass
        print(f"[{request_id}] FAILED: {exc}", flush=True)


def watch() -> None:
    for directory in (QUEUE, RESULTS, DONE, FAILED):
        directory.mkdir(parents=True, exist_ok=True)
    print(f"agy bridge watching {QUEUE} (Ctrl+C to stop)", flush=True)
    parse_failures: dict[str, int] = {}
    while True:
        for request_path in sorted(QUEUE.glob("*.json")):
            # A request may still be mid-write; give JSON parse a few
            # chances before declaring it failed.
            try:
                json.loads(request_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                failures = parse_failures.get(request_path.name, 0) + 1
                parse_failures[request_path.name] = failures
                if failures < MAX_PARSE_RETRIES:
                    continue
            parse_failures.pop(request_path.name, None)
            process(request_path)
        time.sleep(POLL_SECONDS)


def selftest(with_image: bool) -> int:
    print("== check_agy_usage ==")
    print(asyncio.run(call_tool("check_agy_usage", {})))
    print("\n== ask_antigravity (default model, plan mode) ==")
    print(
        asyncio.run(
            call_tool(
                "ask_antigravity",
                {
                    "prompt": "Reply with exactly one word: ok",
                    "mode": "plan",
                    "timeout_sec": 120,
                },
            )
        )
    )
    if with_image:
        print("\n== generate_image ==")
        print(
            asyncio.run(
                call_tool(
                    "generate_image",
                    {
                        "prompt": "A simple flat icon of a blue circle on a white background",
                        "output_dir": str(BASE / "selftest-output"),
                        "filename": "selftest.png",
                    },
                )
            )
        )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="call check_agy_usage and ask_antigravity once, then exit",
    )
    parser.add_argument(
        "--selftest-image",
        action="store_true",
        help="with --selftest, also generate one test image",
    )
    args = parser.parse_args()
    try:
        if args.selftest or args.selftest_image:
            raise SystemExit(selftest(with_image=args.selftest_image))
        watch()
    except KeyboardInterrupt:
        print("\nbridge stopped")
