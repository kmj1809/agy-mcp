# agy-mcp

A lightweight [MCP](https://modelcontextprotocol.io) server that lets an
MCP host delegate work to a locally installed
[Antigravity CLI](https://antigravity.google) (`agy`), using the login
session already present on this machine.

**No API key is required.** The server never asks for `GEMINI_API_KEY`
and removes it from the child environment, so `agy` always runs with
your local Antigravity sign-in and its plan quota.

## Requirements

- Antigravity CLI (`agy`) installed and signed in once interactively
  (`agy --version` should work, or the binary should exist at
  `%LOCALAPPDATA%\agy\bin\agy.exe` on Windows).
- Python 3.10 or newer.

## Install

```powershell
cd C:\Workspace\agy-mcp
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Register with an MCP host

Point the host at this folder's Python and `server.py`. Example for a
host that uses the common `mcpServers` JSON shape (adjust the paths to
where you cloned this folder):

```json
{
  "mcpServers": {
    "agy": {
      "command": "C:\\Workspace\\agy-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Workspace\\agy-mcp\\server.py"]
    }
  }
}
```

If `agy` is not on `PATH` and not in the default install location, set
the `AGY_PATH` environment variable for the server to the full path of
the `agy` executable.

## Tools

### `ask_antigravity`

Runs one headless task: `agy -p <prompt>`.

| Parameter | Default | Notes |
| --- | --- | --- |
| `prompt` | — | The task. For long instructions, save a Markdown brief in the project and ask `agy` to read it. |
| `cwd` | none | Project folder to run in. Also registered via `--add-dir`. Must exist. |
| `mode` | none | `plan` (read-only analysis/design), `accept-edits` (actually modify files), or `auto`. |
| `model` | none | Omit to use the default from `~/.gemini/antigravity-cli/settings.json`. Pass e.g. `gemini-4-neon-high` only for complex coding/architecture/deep reasoning. |
| `effort` | none | `none`, `low`, `medium`, `high`, `xhigh`, or `max`. |
| `output_format` | `text` | `text`, `json`, or `stream-json`. |
| `continue_last` | `false` | Continue the most recent conversation in `cwd` (`-c`). New tasks should keep this `false`. |
| `conversation_id` | none | Resume a specific conversation (`-r <id>`); takes precedence over `continue_last`. |
| `add_dirs` | none | Extra directories, each passed as `--add-dir`. |
| `timeout_sec` | `180` | Passed as `--print-timeout <N>s`; the wrapper waits `N + 15` seconds. |

### `generate_image`

Asks `agy` to generate one image with its built-in image subagent and
save it under `output_dir` (created if needed). Optional `filename`
(bare file name only) and `transparent=true` (RGBA PNG with a real
alpha channel). Returns JSON with the absolute paths of newly created
or changed image files plus the model response.

### `check_agy_usage`

Runs `agy usage` and returns remaining quota/usage. Read-only.

## Verify the install

```powershell
.venv\Scripts\python bridge.py --selftest
```

This calls `check_agy_usage` and one small `ask_antigravity` prompt
(default model, plan mode) through the MCP server. Add
`--selftest-image` to also generate one test image into
`selftest-output/`.

## Collaborating with Muse (file-queue bridge)

Muse runs in the cloud and cannot spawn a stdio MCP server on this
PC, and it has no local MCP config file to register one in. It can,
however, read and write files here through the paired Windows app.
`bridge.py` connects the two:

```powershell
.venv\Scripts\python bridge.py
```

Leave it running while collaborating. Muse writes request JSON files
to `queue/` (`{"id": ..., "tool": ..., "arguments": {...}}`), the
bridge calls the matching tool on `server.py`, and results appear in
`results/<id>.json`. Processed requests move to `done/` or `failed/`.
Stop the bridge with Ctrl+C when you are done.

## Remote access over Tailscale (streamable HTTP)

For a host that cannot spawn this server locally (for example Muse,
which runs in the cloud), serve it over HTTP on localhost and expose
it only inside your tailnet:

```powershell
# 1. Pick a long random token and keep it out of chat/logs/repos.
$env:AGY_MCP_TOKEN = "<random token, 32+ characters>"
.venv\Scripts\python server.py --http --port 8765

# 2. In another terminal, publish it inside the tailnet over HTTPS.
#    This gives https://<machine>.<tailnet>.ts.net/mcp
tailscale serve --bg 8765
```

- The HTTP mode refuses to start without `AGY_MCP_TOKEN`, and every
  request must carry `Authorization: Bearer <token>`.
- Use `tailscale serve`, never `tailscale funnel`: the endpoint must
  stay inside the tailnet, not on the public internet.
- Give the token to the MCP host through its secure credential store,
  never in a config file committed to a repo.

## Safety notes

- `agy` is invoked with an argument list and `shell=False`, so quotes
  and newlines in prompts cannot break out into a shell.
- `--dangerously-skip-permissions` is never added. Prefer
  `mode="plan"` for analysis and reserve `accept-edits`/`auto` for
  tasks that should change files.
- Anyone who can call this MCP server can make `agy` read and, in
  edit modes, modify files under the directories you pass. Only expose
  it to MCP hosts you trust, and do not publish it on a network
  interface without authentication.
