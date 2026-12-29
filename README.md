# agent-hub-sync

[![CI](https://github.com/zwintersea-blip/agent-hub-sync/actions/workflows/ci.yml/badge.svg)](https://github.com/zwintersea-blip/agent-hub-sync/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

[English](README.md) | [简体中文](README.zh-CN.md)

Declarative **Single Source of Truth (SSOT)** synchronizer for **Model Context Protocol (MCP)** servers, reusable **`SKILL.md` bundles**, and global **`AGENTS.md`** instructions across modern AI coding agents:

- **OpenAI Codex CLI** (`~/.codex/config.toml`, `~/.agents/skills`, `~/.codex/AGENTS.md`)
- **Claude Code** (`~/.claude.json`, `~/.claude/skills`, `~/.claude/CLAUDE.md`)
- **Cursor** (`~/.cursor/mcp.json`, `~/.cursor/skills`)
- **Windsurf** (`~/.codeium/windsurf/mcp_config.json`, `~/.codeium/windsurf/skills`)
- **VS Code GitHub Copilot** (`User/mcp.json` / `~/.vscode/mcp.json` using `"servers"` schema)
- **Gemini CLI** (`~/.gemini/settings.json`, `~/.gemini/skills`)
- **OpenCode** (`~/.config/opencode/opencode.json`, `~/.agents/skills`)

Zero external runtime dependencies — built entirely on the Python 3.11+ standard library (`tomllib`, atomic `os.replace`, `difflib`).

---

## Why `agent-hub-sync`?

Developers who work across **OpenAI Codex CLI**, **Claude Code**, and **Cursor** end up maintaining three or four divergent configuration formats (`TOML` vs `stdio JSON` vs `command-array JSON`) and duplicated skill folders. Editing one tool leaves the others stale, and a syntax typo in `config.toml` or `mcp.json` breaks startup.

`agent-hub-sync` solves this safely:

1. **One portable manifest (`agentsync.toml`)**: Supports `${HOME}`, `${MANIFEST_DIR}`, and `${ENV:VAR}` placeholders — commit to dotfiles without leaking personal paths or secrets.
2. **Non-destructive merging**: Only updates the MCP servers declared in your manifest; third-party or client-specific MCP entries and skills remain untouched.
3. **Syntax-validated atomic writes**: Every TOML output for Codex CLI is parsed through `tomllib.loads()` and every JSON config is round-trip verified *before* atomic temp-file replacement.
4. **Automatic backups & one-command rollback**: Snapshots every modified file under a timestamped `run_tag` so you can revert instantly with `agentsync rollback <run_tag>`.

---

## Quick Start

```bash
git clone https://github.com/zwintersea-blip/agent-hub-sync.git
cd agent-hub-sync
python3 -m pip install -e .
```

### 1. Initialize a new manifest — or import your existing agent configs

```bash
# Option A: Scaffold a clean starter workspace
agentsync init --dir ./my-agent-config

# Option B: Bootstrap agentsync.toml from existing Codex / Claude Code / Cursor / VS Code configs
# (Automatically replaces your local home path with ${HOME} and secret tokens with ${ENV:VAR}!)
agentsync import --output ./my-agent-config/agentsync.toml
```

### 2. Run environment health diagnostics & inspect drift (read-only)

```bash
agentsync doctor --manifest ./my-agent-config/agentsync.toml
agentsync check  --manifest ./my-agent-config/agentsync.toml
agentsync diff   --manifest ./my-agent-config/agentsync.toml
```

- `agentsync doctor` verifies every MCP `command` exists on `PATH`, checks `SKILL.md` frontmatter metadata, and flags broken symlinks (`--strict` exits `1` on warnings).
- `agentsync check` exits with `0` when all installed clients match the manifest, or `2` when drift is detected (ideal for CI or dotfiles hooks).

### 3. Apply atomically (global user home or project workspace)

```bash
# Sync global user-home agent configurations:
agentsync apply --manifest ./my-agent-config/agentsync.toml

# Or sync repo-scoped configs (.mcp.json, .cursor/mcp.json, .vscode/mcp.json, .codex/config.toml) inside a project:
agentsync apply --manifest ./my-agent-config/agentsync.toml --project-dir ./my-monorepo

# Sync only a subset of MCP servers from a master manifest:
agentsync apply --manifest ./my-agent-config/agentsync.toml --only filesystem-docs
```

### 4. Decommission retired MCP servers, inspect snapshots & roll back

```bash
# Safely purge a retired MCP server across all installed client configs (with automatic backup):
agentsync remove legacy-mcp-server --dry-run
agentsync remove legacy-mcp-server

# List snapshots or roll back any apply/remove operation:
agentsync list-backups
agentsync rollback 20261208T070000Z
```

---

## Manifest Example (`agentsync.toml`)

```toml
[settings]
skills_dir = "skills"
agents_md = "AGENTS.md"
clients = ["codex", "claude_code", "cursor", "gemini_cli", "opencode"]
backup_dir = "${HOME}/.config/agentsync-backups"

[mcp_servers.filesystem-workspace]
command = "npx"
args = ["-y", "@modelcontextprotocol/server-filesystem", "${MANIFEST_DIR}"]
startup_timeout_sec = 30
tool_timeout_sec = 300

[mcp_servers.filesystem-workspace.env]
NODE_ENV = "production"
```

---

## Client Translation Matrix

| Client | MCP Config Path | Wire Schema | Skills Target |
| :--- | :--- | :--- | :--- |
| **OpenAI Codex CLI** | `~/.codex/config.toml` | `[mcp_servers.<name>]` managed TOML block | `~/.agents/skills/<skill>` |
| **Claude Code** | `~/.claude.json` | `mcpServers.<name>` (`"type": "stdio"`) | `~/.claude/skills/<skill>` |
| **Cursor** | `~/.cursor/mcp.json` | `mcpServers.<name>` (`command` + `args`) | `~/.cursor/skills/<skill>` & `~/.agents/skills/<skill>` |
| **Windsurf** | `~/.codeium/windsurf/mcp_config.json` | `mcpServers.<name>` (`command` + `args`) | `~/.codeium/windsurf/skills/<skill>` |
| **VS Code Copilot** | `Code/User/mcp.json` or `~/.vscode/mcp.json` | `servers.<name>` (`"type": "stdio"`) | — |
| **Gemini CLI** | `~/.gemini/settings.json` | `mcpServers.<name>` (`command` + `args`) | `~/.gemini/skills/<skill>` |
| **OpenCode** | `~/.config/opencode/opencode.json` | `mcp.<name>` (`"type": "local"`, `command` array) | `~/.agents/skills/<skill>` |

---

## Development & Testing

```bash
python3 -m unittest discover -s tests -v
```

## License

Released under the [MIT License](LICENSE).
