"""Environment health diagnostics ('agentsync doctor') and backup snapshot listing."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from .adapters import client_config_targets
from .manifest import SyncManifest
from .skills import discover_skills, skill_target_map

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)


def _check_command_binary(command: str) -> tuple[bool, str]:
    cmd_path = Path(command)
    if cmd_path.is_absolute() or "/" in command:
        resolved = cmd_path.resolve()
        return (resolved.is_file(), str(resolved) if resolved.is_file() else "")
    found = shutil.which(command)
    return (found is not None, found or "")


def _validate_skill_frontmatter(skill_md: Path) -> list[str]:
    issues: list[str] = []
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return ["missing YAML frontmatter header (--- ... ---)"]
    header = match.group(1)
    keys: set[str] = set()
    for line in header.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            if v.strip():
                keys.add(k.strip())
    for required in ("name", "description"):
        if required not in keys:
            issues.append(f"frontmatter missing non-empty '{required}' field")
    return issues


def run_doctor(manifest: SyncManifest, *, home_dir: Path | None = None) -> dict[str, Any]:
    """Inspect MCP binary availability, environment completeness, skill frontmatter, and broken symlinks."""
    resolved_home = (home_dir or Path.home()).resolve()
    warnings: list[str] = []
    errors: list[str] = []

    mcp_checks: list[dict[str, Any]] = []
    for name, spec in manifest.mcp_servers.items():
        cmd_ok, resolved_cmd = _check_command_binary(spec.command)
        empty_env = sorted(k for k, v in spec.env.items() if v == "")
        if not cmd_ok:
            errors.append(f"MCP '{name}': command '{spec.command}' not found on PATH or disk")
        if empty_env:
            warnings.append(f"MCP '{name}': empty environment value(s) for {', '.join(empty_env)}")
        mcp_checks.append(
            {
                "name": name,
                "command": spec.command,
                "resolved_command": resolved_cmd,
                "command_ok": cmd_ok,
                "empty_env_keys": empty_env,
            }
        )

    skills = discover_skills(manifest.skills_dir)
    skill_checks: list[dict[str, Any]] = []
    for sdir in skills:
        fm_issues = _validate_skill_frontmatter(sdir / "SKILL.md")
        for issue in fm_issues:
            warnings.append(f"Skill '{sdir.name}': {issue}")
        skill_checks.append(
            {
                "name": sdir.name,
                "path": str(sdir),
                "frontmatter_ok": len(fm_issues) == 0,
                "issues": fm_issues,
            }
        )

    broken_symlinks: list[str] = []
    for _, tdir in skill_target_map(resolved_home, manifest.clients).items():
        if not tdir.is_dir():
            continue
        for entry in sorted(tdir.iterdir()):
            if entry.is_symlink() and not entry.exists():
                broken_symlinks.append(str(entry))
                warnings.append(f"Broken skill symlink detected: {entry}")

    installed_clients: list[str] = []
    for client, (cfg_path, _) in client_config_targets(resolved_home).items():
        if client in manifest.clients and cfg_path.parent.exists():
            installed_clients.append(client)

    return {
        "ok": len(errors) == 0,
        "healthy": len(errors) == 0 and len(warnings) == 0,
        "manifest": str(manifest.manifest_path),
        "installed_clients": installed_clients,
        "mcp_servers": mcp_checks,
        "skills": skill_checks,
        "broken_symlinks": broken_symlinks,
        "warnings": warnings,
        "errors": errors,
    }


def list_backup_snapshots(backup_root: Path) -> list[dict[str, Any]]:
    """List available rollback snapshots sorted newest-first."""
    if not backup_root.is_dir():
        return []
    snapshots: list[dict[str, Any]] = []
    for entry in sorted(backup_root.iterdir(), reverse=True):
        if not entry.is_dir():
            continue
        meta = entry / "manifest_paths.json"
        files: dict[str, Any] = {}
        if meta.is_file():
            try:
                files = json.loads(meta.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                files = {}
        backed_up_targets = [v for k, v in files.items() if k != "__created_files__" and isinstance(v, str)]
        created_targets = list(files.get("__created_files__", [])) if isinstance(files.get("__created_files__"), list) else []
        archived_skills = sum(1 for d in entry.glob("skills__*") if d.is_dir() for _ in d.iterdir())
        if backed_up_targets or created_targets or archived_skills:
            snapshots.append(
                {
                    "run_tag": entry.name,
                    "config_files_count": len(backed_up_targets),
                    "created_files_count": len(created_targets),
                    "archived_skills_count": archived_skills,
                    "targets": sorted(set(backed_up_targets + created_targets)),
                }
            )
    return snapshots
