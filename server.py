"""Lightweight MCP server that delegates work to a locally installed
Antigravity CLI (`agy`).

Design notes:
- No API key is required or forwarded. `agy` runs with the local login
  session already present on this machine; `GEMINI_API_KEY` is removed
  from the child environment so a stray key in the MCP host cannot
  silently switch billing/auth away from that session.
- `agy` is always invoked with an argument list and ``shell=False`` so
  quotes, newlines and other prompt content survive intact on Windows.
- ``--dangerously-skip-permissions`` is never added.
- When ``model`` is omitted, no ``--model`` flag is passed, so the
  default from ``~/.gemini/antigravity-cli/settings.json`` is used.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

try:  # mcp SDK 1.x
    from mcp.server.fastmcp import FastMCP
except ImportError:  # mcp SDK 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP

mcp = FastMCP("agy-mcp")

_MODES = {"plan", "accept-edits", "auto"}
_EFFORTS = {"none", "low", "medium", "high", "xhigh", "max"}
_OUTPUT_FORMATS = {"text", "json", "stream-json"}
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def _find_agy() -> str | None:
    """Locate the agy executable without hardcoding a user profile path."""
    override = os.environ.get("AGY_PATH")
    if override and Path(override).is_file():
        return override
    found = shutil.which("agy")
    if found:
        return found
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidate = Path(local_app_data) / "agy" / "bin" / "agy.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("GEMINI_API_KEY", None)
    return env


def _validate_choice(name: str, value: str | None, allowed: set[str]) -> str | None:
    if value is not None and value not in allowed:
        return (
            f"Error: invalid {name}={value!r}. "
            f"Allowed values: {', '.join(sorted(allowed))}."
        )
    return None


def _validate_timeout(timeout_sec: int) -> str | None:
    if not isinstance(timeout_sec, int) or isinstance(timeout_sec, bool):
        return f"Error: timeout_sec must be an integer, got {timeout_sec!r}."
    if timeout_sec <= 0 or timeout_sec > 3600:
        return f"Error: timeout_sec must be between 1 and 3600, got {timeout_sec}."
    return None


def _run_agy(
    args: list[str], cwd: str | None, timeout_sec: int
) -> subprocess.CompletedProcess[str] | str:
    """Run agy; return the completed process or a readable error string."""
    agy = _find_agy()
    if agy is None:
        return (
            "Error: could not find the `agy` executable on PATH or under "
            "%LOCALAPPDATA%\\agy\\bin\\agy.exe. Install Antigravity CLI, "
            "sign in once interactively, or set AGY_PATH for this server."
        )
    try:
        return subprocess.run(
            [agy, *args],
            shell=False,
            cwd=cwd,
            env=_child_env(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec + 15,
        )
    except subprocess.TimeoutExpired as exc:
        parts = [
            f"Error: agy timed out after {timeout_sec + 15}s "
            f"(print timeout was {timeout_sec}s)."
        ]
        if exc.stdout:
            parts.append(f"Partial stdout:\n{exc.stdout}")
        if exc.stderr:
            parts.append(f"Partial stderr:\n{exc.stderr}")
        return "\n\n".join(parts)
    except OSError as exc:
        return f"Error: failed to start agy ({agy}): {exc}"


def _format_result(result: subprocess.CompletedProcess[str]) -> str:
    if result.returncode == 0:
        return result.stdout.strip() or "(agy returned no output)"
    parts = [f"Error: agy exited with code {result.returncode}."]
    if result.stderr.strip():
        parts.append(f"stderr:\n{result.stderr.strip()}")
    if result.stdout.strip():
        parts.append(f"stdout:\n{result.stdout.strip()}")
    return "\n\n".join(parts)


@mcp.tool()
def ask_antigravity(
    prompt: str,
    cwd: str | None = None,
    mode: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    output_format: str = "text",
    continue_last: bool = False,
    conversation_id: str | None = None,
    add_dirs: list[str] | None = None,
    timeout_sec: int = 180,
) -> str:
    """Ask the local Antigravity CLI (`agy -p`) to do one task.

    Leave `model` empty to use the default model configured in
    ~/.gemini/antigravity-cli/settings.json. Use mode="plan" for
    read-only analysis/design and mode="auto" when files should
    actually be modified or commands run. Each call starts a new conversation unless
    `conversation_id` is given (resumes that conversation) or
    `continue_last=True` (continues the most recent one in `cwd`).
    Long instructions are best saved as a Markdown file in the project
    and referenced from `prompt`.
    """
    for error in (
        _validate_choice("mode", mode, _MODES),
        _validate_choice("effort", effort, _EFFORTS),
        _validate_choice("output_format", output_format, _OUTPUT_FORMATS),
        _validate_timeout(timeout_sec),
    ):
        if error:
            return error
    if not prompt or not prompt.strip():
        return "Error: prompt must not be empty."

    workdir: str | None = None
    if cwd is not None:
        if not Path(cwd).is_dir():
            return f"Error: cwd does not exist or is not a directory: {cwd}"
        workdir = str(Path(cwd).resolve())

    extra_dirs: list[str] = []
    for directory in add_dirs or []:
        if not Path(directory).is_dir():
            return (
                "Error: add_dirs entry does not exist or is not a "
                f"directory: {directory}"
            )
        extra_dirs.append(str(Path(directory).resolve()))
    # A bare print-mode run may not treat its cwd as the project
    # workspace, so register cwd explicitly as well.
    if workdir and workdir not in extra_dirs:
        extra_dirs.insert(0, workdir)

    args = ["-p", prompt]
    if mode:
        args += ["--mode", mode]
    if model:
        args += ["--model", model]
    if effort:
        args += ["--effort", effort]
    args += ["--output-format", output_format]
    if conversation_id:
        args += ["-r", conversation_id]
    elif continue_last:
        args.append("-c")
    for directory in extra_dirs:
        args += ["--add-dir", directory]
    args += ["--print-timeout", f"{timeout_sec}s"]

    result = _run_agy(args, cwd=workdir, timeout_sec=timeout_sec)
    if isinstance(result, str):
        return result
    return _format_result(result)


def _snapshot_images(directory: Path) -> dict[str, tuple[int, int]]:
    snapshot: dict[str, tuple[int, int]] = {}
    for path in directory.rglob("*"):
        if path.is_file() and path.suffix.lower() in _IMAGE_EXTENSIONS:
            try:
                stat = path.stat()
            except OSError:
                continue
            snapshot[str(path.resolve())] = (stat.st_mtime_ns, stat.st_size)
    return snapshot


@mcp.tool()
def generate_image(
    prompt: str,
    output_dir: str,
    filename: str | None = None,
    transparent: bool = False,
    continue_last: bool = False,
    conversation_id: str | None = None,
    timeout_sec: int = 240,
) -> str:
    """Generate an image with Antigravity's built-in image subagent.

    The image is saved under `output_dir` (created if needed). Returns a
    JSON string with the absolute paths of image files that were newly
    created or changed, plus the model's response.
    """
    error = _validate_timeout(timeout_sec)
    if error:
        return error
    if not prompt or not prompt.strip():
        return "Error: prompt must not be empty."
    if not output_dir or not output_dir.strip():
        return "Error: output_dir must not be empty."

    out = Path(output_dir).expanduser()
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return f"Error: could not create output_dir {output_dir}: {exc}"
    out = out.resolve()

    target: Path | None = None
    if filename:
        # Only a bare file name is accepted; never let it escape output_dir.
        if Path(filename).name != filename or filename in {".", ".."}:
            return (
                "Error: filename must be a bare file name without any "
                f"directory part, got: {filename}"
            )
        target = out / filename
        if target.suffix.lower() not in _IMAGE_EXTENSIONS:
            target = target.with_suffix(".png")

    before = _snapshot_images(out)

    if target is not None:
        save_instruction = f"Save the final image exactly to: {target}"
    else:
        save_instruction = (
            f"Save the final image as a PNG file inside this directory: {out} "
            "(choose a short descriptive file name)."
        )
    transparency = (
        "The image must have a transparent background (RGBA PNG with a "
        "real alpha channel, no white or solid backdrop)."
        if transparent
        else "No transparency requirement."
    )
    instruction = (
        "Use your built-in image generation subagent (Nano Banana) to "
        "generate one image from the description below. Do not draw it "
        "with code and do not create any other files.\n"
        f"{save_instruction}\n{transparency}\n"
        "When done, reply with the absolute path of the saved image file.\n\n"
        f"Image description:\n{prompt}"
    )

    response = ask_antigravity(
        instruction,
        cwd=str(out),
        mode="accept-edits",
        continue_last=continue_last,
        conversation_id=conversation_id,
        timeout_sec=timeout_sec,
    )

    after = _snapshot_images(out)
    changed = [
        path
        for path, signature in after.items()
        if before.get(path) != signature
    ]
    changed.sort(key=lambda p: after[p][0])

    return json.dumps(
        {
            "images": changed,
            "response": response,
            "note": (
                None
                if changed
                else "No new or changed image file was detected in "
                "output_dir; check the model response above."
            ),
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def check_agy_usage(timeout_sec: int = 30) -> str:
    """Return remaining Antigravity quota/usage (`agy usage`, read-only)."""
    error = _validate_timeout(timeout_sec)
    if error:
        return error
    result = _run_agy(["usage"], cwd=None, timeout_sec=timeout_sec)
    if isinstance(result, str):
        return result
    return _format_result(result)


class _BearerAuth:
    """ASGI middleware requiring `Authorization: Bearer <token>`."""

    def __init__(self, app, token: str) -> None:
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") == "http":
            import hmac

            headers = dict(scope.get("headers") or [])
            if not hmac.compare_digest(
                headers.get(b"authorization", b""), self.expected
            ):
                body = b'{"error":"unauthorized"}'
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def _run_http(host: str, port: int) -> None:
    """Serve streamable HTTP on localhost behind a bearer token.

    Intended to sit behind `tailscale serve`, which terminates HTTPS
    on the machine's MagicDNS name and proxies to this port. The token
    comes from AGY_MCP_TOKEN and is required: anyone who can call
    these tools can make `agy` read and edit files, so this mode
    refuses to start unauthenticated.
    """
    token = os.environ.get("AGY_MCP_TOKEN", "")
    if len(token) < 32:
        raise SystemExit(
            "AGY_MCP_TOKEN must be set to a random token of at least "
            "32 characters to use --http."
        )

    from mcp.server.transport_security import TransportSecuritySettings

    # Host/Origin will be the MagicDNS name from `tailscale serve`,
    # not localhost, so DNS-rebinding checks would reject every call.
    # The bearer token plus tailnet-only exposure is the guard here.
    security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    try:  # mcp SDK 2.x takes these as arguments
        app = mcp.streamable_http_app(
            stateless_http=True,
            json_response=True,
            transport_security=security,
            host=host,
        )
    except TypeError:  # mcp SDK 1.x reads them from settings
        mcp.settings.host = host
        mcp.settings.port = port
        mcp.settings.stateless_http = True
        mcp.settings.json_response = True
        mcp.settings.transport_security = security
        app = mcp.streamable_http_app()

    import uvicorn

    print(f"agy-mcp HTTP on http://{host}:{port}/mcp (bearer auth on)")
    uvicorn.run(_BearerAuth(app, token), host=host, port=port, log_level="info")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--http",
        action="store_true",
        help="serve streamable HTTP (requires AGY_MCP_TOKEN) instead of stdio",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.http:
        _run_http(args.host, args.port)
    else:
        mcp.run(transport="stdio")
