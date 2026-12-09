"""Tests for 'agentsync doctor' diagnostics and 'agentsync list-backups'."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agentsync.cli import execute_sync, main as cli_main
from agentsync.doctor import list_backup_snapshots, run_doctor
from agentsync.engine_test_helpers import create_sample_workspace
from agentsync.manifest import load_manifest


class TestDoctorAndBackups(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.home_dir = self.root / "fake_home"
        self.workspace_dir = self.root / "ssot_repo"
        create_sample_workspace(self.workspace_dir, self.home_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_doctor_passes_on_valid_python_mcp_and_skill(self) -> None:
        manifest = load_manifest(self.workspace_dir / "agentsync.toml", home_dir=self.home_dir)
        diag = run_doctor(manifest, home_dir=self.home_dir)
        self.assertTrue(diag["ok"])
        self.assertTrue(diag["healthy"])
        self.assertEqual(
            cli_main([
                "doctor",
                "--manifest",
                str(self.workspace_dir / "agentsync.toml"),
                "--home",
                str(self.home_dir),
                "--strict",
            ]),
            0,
        )

    def test_doctor_flags_missing_binary_and_broken_symlink(self) -> None:
        bad_manifest = self.workspace_dir / "bad.toml"
        bad_manifest.write_text(
            """[settings]
skills_dir = "skills"
clients = ["codex"]

[mcp_servers.ghost-server]
command = "nonexistent-mcp-binary-xyz987"
args = []
""",
            encoding="utf-8",
        )
        # Plant a dangling symlink in ~/.agents/skills
        dangling = self.home_dir / ".agents" / "skills" / "stale-link"
        dangling.symlink_to(self.root / "does-not-exist")

        manifest = load_manifest(bad_manifest, home_dir=self.home_dir)
        diag = run_doctor(manifest, home_dir=self.home_dir)
        self.assertFalse(diag["ok"])
        self.assertEqual(len(diag["errors"]), 1)
        self.assertEqual(len(diag["broken_symlinks"]), 1)
        self.assertEqual(
            cli_main(["doctor", "--manifest", str(bad_manifest), "--home", str(self.home_dir)]),
            1,
        )

    def test_doctor_warns_on_missing_skill_frontmatter(self) -> None:
        bare_skill = self.workspace_dir / "skills" / "bare-skill"
        bare_skill.mkdir(parents=True, exist_ok=True)
        (bare_skill / "SKILL.md").write_text("# No YAML frontmatter here\n", encoding="utf-8")

        manifest = load_manifest(self.workspace_dir / "agentsync.toml", home_dir=self.home_dir)
        diag = run_doctor(manifest, home_dir=self.home_dir)
        self.assertTrue(diag["ok"])
        self.assertFalse(diag["healthy"])
        self.assertEqual(
            cli_main([
                "doctor",
                "--manifest",
                str(self.workspace_dir / "agentsync.toml"),
                "--home",
                str(self.home_dir),
                "--strict",
            ]),
            1,
        )

    def test_list_backups_returns_snapshots_newest_first(self) -> None:
        manifest = load_manifest(self.workspace_dir / "agentsync.toml", home_dir=self.home_dir)
        execute_sync(manifest, home_dir=self.home_dir, apply=True, run_tag="20261208T010000Z")
        # Mutate codex config so second apply creates another backup
        (self.home_dir / ".codex" / "config.toml").write_text('model = "gpt-5-codex"\n', encoding="utf-8")
        execute_sync(manifest, home_dir=self.home_dir, apply=True, run_tag="20261209T010000Z")

        snaps = list_backup_snapshots(manifest.backup_dir)
        self.assertEqual([s["run_tag"] for s in snaps], ["20261209T010000Z", "20261208T010000Z"])
        self.assertEqual(
            cli_main(["list-backups", "--backup-dir", str(manifest.backup_dir), "--json"]),
            0,
        )

    def test_prune_stale_dry_run_and_apply(self) -> None:
        dangling = self.home_dir / ".agents" / "skills" / "retired-skill"
        dangling.symlink_to(self.root / "retired-target")
        valid_unmanaged = self.home_dir / ".agents" / "skills" / "keep-me"
        valid_unmanaged.mkdir(parents=True, exist_ok=True)

        manifest_arg = str(self.workspace_dir / "agentsync.toml")
        # Dry-run leaves dangling symlink intact
        self.assertEqual(
            cli_main(["prune-stale", "--manifest", manifest_arg, "--home", str(self.home_dir)]),
            0,
        )
        self.assertTrue(dangling.is_symlink())

        # --apply removes only dangling symlink, preserving valid unmanaged skill folder
        self.assertEqual(
            cli_main(["prune-stale", "--manifest", manifest_arg, "--home", str(self.home_dir), "--apply", "--json"]),
            0,
        )
        self.assertFalse(dangling.is_symlink())
        self.assertTrue(valid_unmanaged.is_dir())


if __name__ == "__main__":
    unittest.main()
