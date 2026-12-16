"""Tests for '--only'/'--exclude' selective server filtering and complete skill/file rollback."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agentsync.cli import execute_sync, main as cli_main
from agentsync.manifest import filter_manifest, load_manifest


class TestFilteringAndRollback(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.home_dir = self.root / "fake_home"
        self.repo_dir = self.root / "ssot"
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        (self.home_dir / ".cursor").mkdir(parents=True, exist_ok=True)

        (self.repo_dir / "skills" / "alpha-skill").mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "skills" / "alpha-skill" / "SKILL.md").write_text(
            "---\nname: alpha-skill\ndescription: Alpha skill.\n---\n# Alpha\n",
            encoding="utf-8",
        )
        (self.repo_dir / "agentsync.toml").write_text(
            """[settings]
skills_dir = "skills"
clients = ["cursor"]
backup_dir = "${HOME}/.config/agentsync-backups"

[mcp_servers.alpha-mcp]
command = "python3"
args = ["-V"]

[mcp_servers.beta-mcp]
command = "python3"
args = ["--version"]
""",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_only_and_exclude_filters(self) -> None:
        manifest_path = self.repo_dir / "agentsync.toml"
        manifest = load_manifest(manifest_path, home_dir=self.home_dir)
        with self.assertRaises(ValueError):
            filter_manifest(manifest, only=("nonexistent-mcp",))

        rc = cli_main([
            "apply",
            "--manifest",
            str(manifest_path),
            "--home",
            str(self.home_dir),
            "--only",
            "alpha-mcp",
        ])
        self.assertEqual(rc, 0)
        cursor_cfg = json.loads((self.home_dir / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        self.assertIn("alpha-mcp", cursor_cfg["mcpServers"])
        self.assertNotIn("beta-mcp", cursor_cfg["mcpServers"])

    def test_rollback_removes_created_files_and_restores_archived_skills(self) -> None:
        # Pre-existing non-symlink skill folder that will be archived on apply
        legacy_dir = self.home_dir / ".cursor" / "skills" / "alpha-skill"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "custom.txt").write_text("original local folder", encoding="utf-8")

        manifest = load_manifest(self.repo_dir / "agentsync.toml", home_dir=self.home_dir)
        execute_sync(manifest, home_dir=self.home_dir, apply=True, run_tag="snap_full_005")

        cursor_mcp_file = self.home_dir / ".cursor" / "mcp.json"
        self.assertTrue(cursor_mcp_file.is_file())
        self.assertTrue(legacy_dir.is_symlink())

        # Rollback should remove newly created mcp.json AND restore archived non-symlink skill directory
        self.assertEqual(
            cli_main(["rollback", "snap_full_005", "--backup-dir", str(manifest.backup_dir)]),
            0,
        )
        self.assertFalse(cursor_mcp_file.exists())
        self.assertFalse(legacy_dir.is_symlink())
        self.assertTrue((legacy_dir / "custom.txt").is_file())


if __name__ == "__main__":
    unittest.main()
