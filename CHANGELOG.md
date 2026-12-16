# Changelog

## [0.5.0] - 2026-12-16

### Added
- Selective MCP server filtering (`--only <name1,name2>` and `--exclude <name1,name2>`) across `check`, `diff`, `apply`, and `doctor`.
- Full snapshot rollback: `agentsync rollback` now atomically restores existing configuration files, removes newly created config files and skill symlinks, and restores archived non-symlink skill directories.

## [0.4.0] - 2026-12-14

### Added
- Project-scoped workspace synchronization (`--project-dir <DIR>`) on `check`, `diff`, `apply`, and `prune-stale` to manage repository-level `.mcp.json` (Claude Code), `.cursor/mcp.json`, `.vscode/mcp.json`, `.codex/config.toml`, `opencode.json`, workspace skills, and `AGENTS.md` / `CLAUDE.md`.

## [0.3.0] - 2026-12-10

### Added
- Non-destructive **Windsurf** (`~/.codeium/windsurf/mcp_config.json` + `~/.codeium/windsurf/skills`) adapter.
- Cross-platform **VS Code GitHub Copilot MCP** (`Code/User/mcp.json` / `~/.vscode/mcp.json`) adapter translating manifests into VS Code's `"servers"` stdio schema while preserving `"inputs"` prompts.
- `agentsync prune-stale` command to inspect or unlink dangling skill symlinks safely.

## [0.2.0] - 2026-12-09

### Added
- `agentsync doctor` diagnostics command to verify MCP server binary paths, detect empty environment placeholders, validate `SKILL.md` YAML frontmatter (`name` and `description`), and catch dangling skill symlinks (`--strict` and `--json` modes).
- `agentsync list-backups` command to inspect available rollback snapshot tags sorted newest-first.

## [0.1.0] - 2026-12-08

### Added
- Declarative `agentsync.toml` / `agentsync.json` manifest loader with `${HOME}`, `${MANIFEST_DIR}`, and `${ENV:VAR}` expansion.
- Non-destructive MCP configuration adapters for OpenAI Codex CLI (`config.toml`), Claude Code (`.claude.json`), Cursor (`mcp.json`), Gemini CLI (`settings.json`), and OpenCode (`opencode.json`).
- Non-destructive `SKILL.md` symlink synchronization with conflict archival.
- `init`, `check`, `diff`, `apply`, and `rollback` CLI commands with `--json` output mode.
