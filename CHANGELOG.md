# Changelog

## [0.1.0] - 2026-12-08

### Added
- Declarative `agentsync.toml` / `agentsync.json` manifest loader with `${HOME}`, `${MANIFEST_DIR}`, and `${ENV:VAR}` expansion.
- Non-destructive MCP configuration adapters for OpenAI Codex CLI (`config.toml`), Claude Code (`.claude.json`), Cursor (`mcp.json`), Gemini CLI (`settings.json`), and OpenCode (`opencode.json`).
- Non-destructive `SKILL.md` symlink synchronization with conflict archival.
- `init`, `check`, `diff`, `apply`, and `rollback` CLI commands with `--json` output mode.
