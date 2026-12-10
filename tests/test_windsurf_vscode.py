"""Tests for Windsurf and VS Code GitHub Copilot MCP configuration adapters."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agentsync.cli import main as cli_main


class TestWindsurfAndVscodeAdapters(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.home_dir = self.root / "fake_home"
        self.repo_dir = self.root / "ssot"
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "skills" / "sec-check").mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "skills" / "sec-check" / "SKILL.md").write_text(
            "---\nname: sec-check\ndescription: Security audit helper.\n---\n# Security\n",
            encoding="utf-8",
        )
        (self.repo_dir / "agentsync.toml").write_text(
            """[settings]
skills_dir = "skills"
clients = ["windsurf", "vscode"]

[mcp_servers.git-audit]
command = "python3"
args = ["-m", "http.server"]

[mcp_servers.git-audit.env]
AUDIT_MODE = "strict"
""",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_windsurf_and_vscode_schema_translation(self) -> None:
        # Prepare simulated Windsurf & VS Code user config directories with unmanaged entries
        windsurf_dir = self.home_dir / ".codeium" / "windsurf"
        windsurf_dir.mkdir(parents=True, exist_ok=True)
        (windsurf_dir / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"keep-windsurf": {"command": "echo", "args": ["ok"]}}}),
            encoding="utf-8",
        )

        vscode_user_dir = self.home_dir / ".config" / "Code" / "User"
        vscode_user_dir.mkdir(parents=True, exist_ok=True)
        (vscode_user_dir / "mcp.json").write_text(
            json.dumps(
                {
                    "inputs": [{"id": "apiKey", "type": "promptString"}],
                    "servers": {"keep-vscode": {"type": "stdio", "command": "true", "args": []}},
                }
            ),
            encoding="utf-8",
        )

        manifest_arg = str(self.repo_dir / "agentsync.toml")
        self.assertEqual(
            cli_main(["apply", "--manifest", manifest_arg, "--home", str(self.home_dir)]),
            0,
        )

        # Windsurf uses 'mcpServers' + skill symlinks
        ws_cfg = json.loads((windsurf_dir / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertIn("keep-windsurf", ws_cfg["mcpServers"])
        self.assertEqual(ws_cfg["mcpServers"]["git-audit"]["command"], "python3")
        self.assertTrue((windsurf_dir / "skills" / "sec-check").is_symlink())

        # VS Code Copilot uses 'servers' with 'type': 'stdio' and preserves 'inputs'
        vs_cfg = json.loads((vscode_user_dir / "mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(len(vs_cfg["inputs"]), 1)
        self.assertIn("keep-vscode", vs_cfg["servers"])
        self.assertEqual(vs_cfg["servers"]["git-audit"]["type"], "stdio")
        self.assertEqual(vs_cfg["servers"]["git-audit"]["env"]["AUDIT_MODE"], "strict")

        # Re-check reports zero drift
        self.assertEqual(
            cli_main(["check", "--manifest", manifest_arg, "--home", str(self.home_dir)]),
            0,
        )


if __name__ == "__main__":
    unittest.main()
