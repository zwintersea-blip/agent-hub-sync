"""Tests for project-scoped workspace synchronization ('--project-dir')."""

from __future__ import annotations

import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agentsync.cli import main as cli_main


class TestProjectScopedSync(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.ssot_dir = self.root / "team_agent_ssot"
        self.project_dir = self.root / "monorepo_app"
        self.ssot_dir.mkdir(parents=True, exist_ok=True)
        self.project_dir.mkdir(parents=True, exist_ok=True)

        (self.ssot_dir / "skills" / "api-guidelines").mkdir(parents=True, exist_ok=True)
        (self.ssot_dir / "skills" / "api-guidelines" / "SKILL.md").write_text(
            "---\nname: api-guidelines\ndescription: Team REST API conventions.\n---\n# API Guidelines\n",
            encoding="utf-8",
        )
        (self.ssot_dir / "AGENTS.md").write_text(
            "# Team Workspace Rules\n\n- Run test suite before merging.\n",
            encoding="utf-8",
        )
        (self.ssot_dir / "agentsync.toml").write_text(
            """[settings]
skills_dir = "skills"
agents_md = "AGENTS.md"
clients = ["codex", "claude_code", "cursor", "vscode", "opencode"]

[mcp_servers.openapi-spec]
command = "python3"
args = ["-m", "http.server"]
""",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_project_dir_syncs_repo_level_configs_and_instructions(self) -> None:
        manifest_arg = str(self.ssot_dir / "agentsync.toml")
        proj_arg = str(self.project_dir)

        # Initial check detects drift in empty project workspace
        self.assertEqual(
            cli_main(["check", "--manifest", manifest_arg, "--project-dir", proj_arg]),
            2,
        )

        # Apply writes repo-level .codex/config.toml, .mcp.json, .cursor/mcp.json, .vscode/mcp.json, opencode.json
        self.assertEqual(
            cli_main(["apply", "--manifest", manifest_arg, "--project-dir", proj_arg, "--json"]),
            0,
        )

        codex_toml = tomllib.loads((self.project_dir / ".codex" / "config.toml").read_text(encoding="utf-8"))
        self.assertIn("openapi-spec", codex_toml["mcp_servers"])

        claude_mcp = json.loads((self.project_dir / ".mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(claude_mcp["mcpServers"]["openapi-spec"]["type"], "stdio")

        cursor_mcp = json.loads((self.project_dir / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(cursor_mcp["mcpServers"]["openapi-spec"]["command"], "python3")

        vscode_mcp = json.loads((self.project_dir / ".vscode" / "mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(vscode_mcp["servers"]["openapi-spec"]["type"], "stdio")

        opencode_mcp = json.loads((self.project_dir / "opencode.json").read_text(encoding="utf-8"))
        self.assertEqual(opencode_mcp["mcp"]["openapi-spec"]["type"], "local")

        self.assertTrue((self.project_dir / ".agents" / "skills" / "api-guidelines").is_symlink())
        self.assertTrue((self.project_dir / "AGENTS.md").is_file())
        self.assertTrue((self.project_dir / "CLAUDE.md").is_file())

        # Subsequent check exits 0
        self.assertEqual(
            cli_main(["check", "--manifest", manifest_arg, "--project-dir", proj_arg]),
            0,
        )


if __name__ == "__main__":
    unittest.main()
