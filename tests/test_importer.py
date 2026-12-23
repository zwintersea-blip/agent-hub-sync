"""Unit tests for `agentsync import` config discovery, home-path sanitization, and secret redaction."""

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

from agentsync.cli import main as cli_main
from agentsync.importer import import_existing_configs
from agentsync.manifest import load_manifest


class TestConfigImporter(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.fake_home = self.root / "fake_home"
        self.fake_home.mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_import_merges_clients_sanitizes_home_and_redacts_secrets(self) -> None:
        # 1. Codex config.toml with home-prefixed path
        codex_dir = self.fake_home / ".codex"
        codex_dir.mkdir(parents=True)
        (codex_dir / "config.toml").write_text(
            f"""
[mcp_servers.local_docs]
command = "python3"
args = ["{self.fake_home}/tools/docs_mcp.py", "--root", "~/notes"]
startup_timeout_sec = 45
tool_timeout_sec = 180
""",
            encoding="utf-8",
        )

        # 2. Cursor mcp.json with overlapping server + new server carrying a secret token & non-secret env
        cursor_dir = self.fake_home / ".cursor"
        cursor_dir.mkdir(parents=True)
        (cursor_dir / "mcp.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "local_docs": {"command": "ignored-duplicate", "args": []},
                        "github.api": {
                            "command": "npx",
                            "args": ["-y", "@modelcontextprotocol/server-github"],
                            "env": {
                                "GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_live_secret_value_123",
                                "CACHE_DIR": f"{self.fake_home}/.cache/gh-mcp",
                            },
                        },
                        "remote_sse_only": {
                            "url": "https://mcp.example.com/sse",
                        },
                    }
                }
            ),
            encoding="utf-8",
        )

        # 3. OpenCode opencode.json with array-form local command
        opencode_dir = self.fake_home / ".config" / "opencode"
        opencode_dir.mkdir(parents=True)
        (opencode_dir / "opencode.json").write_text(
            json.dumps(
                {
                    "mcp": {
                        "sqlite-local": {
                            "type": "local",
                            "command": ["uvx", "mcp-server-sqlite", "--db-path", f"{self.fake_home}/data.db"],
                            "enabled": False,
                            "environment": {"API_SECRET": "super_secret"},
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        out_manifest = self.root / "imported" / "agentsync.toml"
        report = import_existing_configs(out_manifest, home_dir=self.fake_home)

        self.assertTrue(report.written)
        self.assertTrue(out_manifest.is_file())
        self.assertEqual(report.discovered_clients, ("codex", "cursor", "opencode"))
        self.assertEqual(list(report.servers.keys()), ["local_docs", "github-api", "sqlite-local"])
        self.assertEqual(report.sources["local_docs"], ["codex", "cursor"])

        raw_toml = out_manifest.read_text(encoding="utf-8")
        # Ensure zero leakage of fake_home path or raw secret tokens in generated manifest text
        self.assertNotIn(str(self.fake_home), raw_toml)
        self.assertNotIn("ghp_live_secret_value_123", raw_toml)
        self.assertNotIn("super_secret", raw_toml)
        self.assertIn("${HOME}/tools/docs_mcp.py", raw_toml)
        self.assertIn("${HOME}/notes", raw_toml)
        self.assertIn('${ENV:GITHUB_PERSONAL_ACCESS_TOKEN}', raw_toml)
        self.assertIn('${ENV:API_SECRET}', raw_toml)

        # Verify generated manifest loads cleanly through SyncManifest loader
        parsed_raw = tomllib.loads(raw_toml)
        self.assertIn("github-api", parsed_raw["mcp_servers"])
        loaded = load_manifest(out_manifest, home_dir=self.fake_home)
        self.assertEqual(loaded.mcp_servers["local_docs"].startup_timeout_sec, 45)
        self.assertFalse(loaded.mcp_servers["sqlite-local"].enabled)
        self.assertEqual(len(report.skipped_entries), 1)

        # Refuses overwrite without --force
        with self.assertRaises(FileExistsError):
            import_existing_configs(out_manifest, home_dir=self.fake_home, force=False)

    def test_cli_import_dry_run_json_and_project_scope(self) -> None:
        proj = self.root / "sample_repo"
        (proj / ".vscode").mkdir(parents=True)
        (proj / ".vscode" / "mcp.json").write_text(
            json.dumps(
                {
                    "servers": {
                        "repo_helper": {
                            "type": "stdio",
                            "command": "node",
                            "args": [f"{proj}/scripts/mcp.js"],
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        target_toml = proj / "agentsync.toml"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(
                [
                    "import",
                    "--project-dir",
                    str(proj),
                    "--output",
                    str(target_toml),
                    "--dry-run",
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        self.assertFalse(target_toml.exists())
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["imported_servers"], ["repo_helper"])
        self.assertIn("${MANIFEST_DIR}/scripts/mcp.js", payload["rendered_toml"])


if __name__ == "__main__":
    unittest.main()
