"""Unit and integration tests for agent-hub-sync."""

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
from agentsync.engine_test_helpers import create_sample_workspace  # noqa: E402


class TestAgentSync(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.home_dir = self.root / "fake_home"
        self.workspace_dir = self.root / "ssot_repo"
        create_sample_workspace(self.workspace_dir, self.home_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_check_detects_drift_without_modifying_files(self) -> None:
        codex_cfg = self.home_dir / ".codex" / "config.toml"
        before = codex_cfg.read_text(encoding="utf-8")

        exit_code = cli_main([
            "check",
            "--manifest",
            str(self.workspace_dir / "agentsync.toml"),
            "--home",
            str(self.home_dir),
            "--json",
        ])
        self.assertEqual(exit_code, 2)
        self.assertEqual(codex_cfg.read_text(encoding="utf-8"), before)

    def test_apply_is_idempotent_and_preserves_unmanaged_servers(self) -> None:
        manifest_path = str(self.workspace_dir / "agentsync.toml")
        exit_apply = cli_main([
            "apply",
            "--manifest",
            manifest_path,
            "--home",
            str(self.home_dir),
            "--json",
        ])
        self.assertEqual(exit_apply, 0)

        # Verify OpenAI Codex CLI TOML preserved existing user settings and added managed MCP
        codex_data = tomllib.loads((self.home_dir / ".codex" / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual(codex_data["model"], "gpt-5-codex")
        self.assertIn("existing-custom", codex_data["mcp_servers"])
        self.assertIn("docs-search", codex_data["mcp_servers"])
        self.assertEqual(codex_data["mcp_servers"]["docs-search"]["env"]["DOCS_LANG"], "en")

        # Verify Claude Code stdio format & unmanaged server preservation
        claude_data = json.loads((self.home_dir / ".claude.json").read_text(encoding="utf-8"))
        self.assertIn("unmanaged-tool", claude_data["mcpServers"])
        self.assertEqual(claude_data["mcpServers"]["docs-search"]["type"], "stdio")

        # Verify OpenCode local format
        opencode_data = json.loads((self.home_dir / ".config" / "opencode" / "opencode.json").read_text(encoding="utf-8"))
        self.assertEqual(opencode_data["mcp"]["docs-search"]["type"], "local")
        self.assertIsInstance(opencode_data["mcp"]["docs-search"]["command"], list)

        # Verify Skill symlinks & non-symlink directory archival
        codex_skill = self.home_dir / ".agents" / "skills" / "pr-audit"
        self.assertTrue(codex_skill.is_symlink())
        self.assertTrue((codex_skill / "SKILL.md").is_file())

        # Second check should report zero drift (exit code 0)
        exit_check = cli_main([
            "check",
            "--manifest",
            manifest_path,
            "--home",
            str(self.home_dir),
        ])
        self.assertEqual(exit_check, 0)

    def test_rollback_restores_original_client_configs(self) -> None:
        codex_cfg = self.home_dir / ".codex" / "config.toml"
        original_codex = codex_cfg.read_text(encoding="utf-8")

        from agentsync.cli import execute_sync
        from agentsync.manifest import load_manifest

        manifest = load_manifest(self.workspace_dir / "agentsync.toml", home_dir=self.home_dir)
        report = execute_sync(manifest, home_dir=self.home_dir, apply=True, run_tag="test_snap_001")
        self.assertTrue(report["ok"])
        self.assertNotEqual(codex_cfg.read_text(encoding="utf-8"), original_codex)

        exit_rb = cli_main([
            "rollback",
            "test_snap_001",
            "--backup-dir",
            str(manifest.backup_dir),
        ])
        self.assertEqual(exit_rb, 0)
        self.assertEqual(codex_cfg.read_text(encoding="utf-8"), original_codex)


if __name__ == "__main__":
    unittest.main()
