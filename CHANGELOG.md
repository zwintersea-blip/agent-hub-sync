# Changelog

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
