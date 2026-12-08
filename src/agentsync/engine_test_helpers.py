"""Test fixture builder kept separate from runtime CLI."""

from __future__ import annotations

import json
from pathlib import Path


def create_sample_workspace(workspace_dir: Path, home_dir: Path) -> None:
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / "skills" / "pr-audit").mkdir(parents=True, exist_ok=True)
    (workspace_dir / "skills" / "pr-audit" / "SKILL.md").write_text(
        "---\nname: pr-audit\ndescription: Pull request audit skill.\n---\n# PR Audit\n",
        encoding="utf-8",
    )
    (workspace_dir / "AGENTS.md").write_text(
        "# Global Engineering Rules\n\n- Run unit tests before committing.\n",
        encoding="utf-8",
    )
    (workspace_dir / "agentsync.toml").write_text(
        """[settings]
skills_dir = "skills"
agents_md = "AGENTS.md"
clients = ["codex", "claude_code", "cursor", "opencode"]
backup_dir = "${HOME}/.config/agentsync-backups"

[mcp_servers.docs-search]
command = "python3"
args = ["-m", "http.server", "--directory", "${MANIFEST_DIR}"]
startup_timeout_sec = 20
tool_timeout_sec = 180

[mcp_servers.docs-search.env]
DOCS_LANG = "en"
""",
        encoding="utf-8",
    )

    # Pre-populate simulated client config directories with unmanaged user config
    (home_dir / ".codex").mkdir(parents=True, exist_ok=True)
    (home_dir / ".codex" / "config.toml").write_text(
        'model = "gpt-5-codex"\n\n[mcp_servers.existing-custom]\ncommand = "echo"\nargs = ["hi"]\nenabled = true\n',
        encoding="utf-8",
    )
    (home_dir / ".agents" / "skills" / "pr-audit").mkdir(parents=True, exist_ok=True)
    (home_dir / ".agents" / "skills" / "pr-audit" / "OLD.txt").write_text("legacy non-symlink dir", encoding="utf-8")

    (home_dir / ".claude").mkdir(parents=True, exist_ok=True)
    (home_dir / ".claude.json").write_text(
        json.dumps({"mcpServers": {"unmanaged-tool": {"type": "stdio", "command": "true", "args": []}}}, indent=2),
        encoding="utf-8",
    )

    (home_dir / ".cursor").mkdir(parents=True, exist_ok=True)
    (home_dir / ".config" / "opencode").mkdir(parents=True, exist_ok=True)
