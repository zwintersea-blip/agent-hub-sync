"""Unit tests for `agentsync remove` cross-client MCP decommissioning, safety invariants, and rollback."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agentsync.adapters import TOML_BEGIN, TOML_END, rollback_snapshot
from agentsync.cli import execute_remove, main as cli_main


class TestRemoveCommand(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.fake_home = self.root / "fake_home"
        self.fake_home.mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_remove_purges_target_across_toml_and_json_preserving_unmanaged_and_rolls_back(self) -> None:
        # 1. Codex config.toml with general settings, unmanaged MCP, and two managed MCPs (one with .env)
        codex_cfg = self.fake_home / ".codex" / "config.toml"
        codex_cfg.parent.mkdir(parents=True)
        orig_codex = f"""model = "gpt-5-codex"

[mcp_servers.unmanaged_custom]
command = "python3"
args = ["-m", "custom_server"]

{TOML_BEGIN}
[mcp_servers.keep_me]
command = "npx"
args = ["-y", "keep-pkg"]
enabled = true
startup_timeout_sec = 30
tool_timeout_sec = 300

[mcp_servers.retire_me]
command = "npx"
args = ["-y", "retire-pkg"]
enabled = true
startup_timeout_sec = 30
tool_timeout_sec = 300

[mcp_servers.retire_me.env]
MODE = "legacy"
{TOML_END}
"""
        codex_cfg.write_text(orig_codex, encoding="utf-8")

        # 2. VS Code servers JSON + OpenCode mcp JSON
        vscode_cfg = self.fake_home / ".vscode" / "mcp.json"
        vscode_cfg.parent.mkdir(parents=True)
        vscode_cfg.write_text(
            json.dumps(
                {
                    "servers": {
                        "retire_me": {"type": "stdio", "command": "npx", "args": ["-y", "retire-pkg"]},
                        "third_party": {"type": "stdio", "command": "uvx", "args": ["other"]},
                    }
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        opencode_cfg = self.fake_home / ".config" / "opencode" / "opencode.json"
        opencode_cfg.parent.mkdir(parents=True)
        opencode_cfg.write_text(
            json.dumps(
                {
                    "mcp": {
                        "retire_me": {"type": "local", "command": ["npx", "-y", "retire-pkg"], "enabled": True},
                        "stay_here": {"type": "local", "command": ["node", "srv.js"], "enabled": True},
                    }
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        # Dry-run first: leaves files untouched and reports diffs
        dry = execute_remove(("retire_me",), home_dir=self.fake_home, apply=False)
        self.assertTrue(dry["changed"])
        self.assertIn("codex", dry["diffs"])
        self.assertIn("retire_me", tomllib.loads(codex_cfg.read_text(encoding="utf-8"))["mcp_servers"])

        # Apply via CLI --json
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["remove", "retire_me", "--home", str(self.fake_home), "--json"])
        self.assertEqual(rc, 0)
        applied = json.loads(buf.getvalue())
        self.assertTrue(applied["changed"])
        run_tag = applied["run_tag"]

        # Verify target server gone while all unmanaged & sibling entries remain intact
        parsed_codex = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
        self.assertEqual(parsed_codex["model"], "gpt-5-codex")
        self.assertNotIn("retire_me", parsed_codex["mcp_servers"])
        self.assertIn("unmanaged_custom", parsed_codex["mcp_servers"])
        self.assertIn("keep_me", parsed_codex["mcp_servers"])

        parsed_vscode = json.loads(vscode_cfg.read_text(encoding="utf-8"))
        self.assertEqual(list(parsed_vscode["servers"].keys()), ["third_party"])

        parsed_opencode = json.loads(opencode_cfg.read_text(encoding="utf-8"))
        self.assertEqual(list(parsed_opencode["mcp"].keys()), ["stay_here"])

        # Second remove is an idempotent no-op
        second = execute_remove(("retire_me",), home_dir=self.fake_home, apply=True)
        self.assertFalse(second["changed"])

        # Rollback restores all 3 client configs cleanly!
        backup_root = self.fake_home / ".config" / "agentsync-backups"
        restored = rollback_snapshot(backup_root, run_tag)
        self.assertEqual(len(restored), 3)
        self.assertIn("retire_me", tomllib.loads(codex_cfg.read_text(encoding="utf-8"))["mcp_servers"])
        self.assertIn("retire_me", json.loads(vscode_cfg.read_text(encoding="utf-8"))["servers"])


if __name__ == "__main__":
    unittest.main()
