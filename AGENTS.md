# AGENTS.md — Repository Guidelines for AI Coding Agents

- **Runtime requirement**: Python 3.11+ standard library only (no external runtime dependencies).
- **Safety invariants**:
  1. Never overwrite or delete unmanaged MCP entries or unmanaged skill directories.
  2. Always validate generated TOML via `tomllib.loads()` and JSON via `json.loads()` before atomic disk replacement (`os.replace`).
  3. Never hardcode machine-specific home paths or credentials; use `${HOME}`, `${MANIFEST_DIR}`, and `${ENV:VAR}`.
- **Verification**: Run `python3 -m unittest discover -s tests -v` before proposing changes.
