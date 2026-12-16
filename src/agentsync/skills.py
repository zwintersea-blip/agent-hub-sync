"""Skill directory discovery and non-destructive symlink synchronization."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .adapters import atomic_write_text


@dataclass(frozen=True)
class SkillSyncResult:
    target: str
    directory: str
    status: str  # "up_to_date" | "needs_sync" | "synced" | "skipped_not_installed"
    up_to_date_count: int = 0
    changed_skills: tuple[str, ...] = ()
    archived_dirs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "directory": self.directory,
            "status": self.status,
            "up_to_date_count": self.up_to_date_count,
            "changed_skills": list(self.changed_skills),
            "archived_dirs": list(self.archived_dirs),
        }


def discover_skills(skills_dir: Path | None) -> list[Path]:
    """Return sorted skill bundle directories containing a SKILL.md entrypoint."""
    if skills_dir is None or not skills_dir.is_dir():
        return []
    return sorted(
        p for p in skills_dir.iterdir() if p.is_dir() and not p.name.startswith(".") and (p / "SKILL.md").is_file()
    )


def skill_target_map(home_dir: Path, enabled_clients: tuple[str, ...]) -> dict[str, Path]:
    """Resolve deduplicated skill directories for enabled clients."""
    targets: dict[str, Path] = {}
    if any(c in enabled_clients for c in ("codex", "opencode", "cursor", "windsurf")):
        targets["agents_shared"] = home_dir / ".agents" / "skills"
    if "claude_code" in enabled_clients:
        targets["claude_code"] = home_dir / ".claude" / "skills"
    if "cursor" in enabled_clients:
        targets["cursor"] = home_dir / ".cursor" / "skills"
    if "windsurf" in enabled_clients:
        targets["windsurf"] = home_dir / ".codeium" / "windsurf" / "skills"
    if "gemini_cli" in enabled_clients:
        targets["gemini_cli"] = home_dir / ".gemini" / "skills"
    return targets


def project_skill_target_map(project_dir: Path, enabled_clients: tuple[str, ...]) -> dict[str, Path]:
    """Resolve deduplicated workspace-scoped skill directories inside a project root."""
    targets: dict[str, Path] = {}
    if any(c in enabled_clients for c in ("codex", "opencode", "cursor", "windsurf")):
        targets["agents_shared"] = project_dir / ".agents" / "skills"
    if "claude_code" in enabled_clients:
        targets["claude_code"] = project_dir / ".claude" / "skills"
    if "cursor" in enabled_clients:
        targets["cursor"] = project_dir / ".cursor" / "skills"
    if "gemini_cli" in enabled_clients:
        targets["gemini_cli"] = project_dir / ".gemini" / "skills"
    return targets


def sync_skills(
    skills: list[Path],
    targets: dict[str, Path],
    *,
    apply: bool,
    force_create_parent: bool,
    backup_root: Path,
    run_tag: str,
) -> list[SkillSyncResult]:
    results: list[SkillSyncResult] = []
    skill_ops: list[dict[str, str]] = []
    for label, target_dir in targets.items():
        if not target_dir.parent.exists() and not force_create_parent:
            results.append(SkillSyncResult(label, str(target_dir), "skipped_not_installed"))
            continue

        already_ok = 0
        changed: list[str] = []
        archived: list[str] = []

        if apply and skills:
            target_dir.mkdir(parents=True, exist_ok=True)

        for src in skills:
            dst = target_dir / src.name
            if dst.is_symlink():
                try:
                    if dst.resolve() == src.resolve():
                        already_ok += 1
                        continue
                except OSError:
                    pass
                changed.append(src.name)
                if apply:
                    dst.unlink()
                    dst.symlink_to(src)
                    skill_ops.append({"action": "remove_symlink", "target": str(dst)})
            elif dst.exists():
                changed.append(src.name)
                if apply:
                    archive_dir = backup_root / run_tag / f"skills__{label}"
                    archive_dir.mkdir(parents=True, exist_ok=True)
                    archived_path = archive_dir / src.name
                    shutil.move(str(dst), str(archived_path))
                    archived.append(str(archived_path))
                    dst.symlink_to(src)
                    skill_ops.append({"action": "restore_skill_dir", "target": str(dst), "archive": str(archived_path)})
            else:
                changed.append(src.name)
                if apply:
                    dst.symlink_to(src)
                    skill_ops.append({"action": "remove_symlink", "target": str(dst)})

        status = "up_to_date" if not changed else ("synced" if apply else "needs_sync")
        results.append(
            SkillSyncResult(
                target=label,
                directory=str(target_dir),
                status=status,
                up_to_date_count=already_ok,
                changed_skills=tuple(changed),
                archived_dirs=tuple(archived),
            )
        )

    if apply and skill_ops:
        ops_file = backup_root / run_tag / "skill_ops.json"
        existing: list[dict[str, str]] = []
        if ops_file.is_file():
            existing = json.loads(ops_file.read_text(encoding="utf-8"))
        existing.extend(skill_ops)
        atomic_write_text(ops_file, json.dumps(existing, indent=2) + "\n")

    return results


def prune_dangling_symlinks(targets: dict[str, Path], *, apply: bool = False) -> dict[str, list[str]]:
    """Find (and optionally unlink) broken skill symlinks without touching valid entries."""
    removed_by_target: dict[str, list[str]] = {}
    for label, target_dir in targets.items():
        if not target_dir.is_dir():
            continue
        stale: list[str] = []
        for entry in sorted(target_dir.iterdir()):
            if entry.is_symlink() and not entry.exists():
                stale.append(str(entry))
                if apply:
                    entry.unlink()
        if stale:
            removed_by_target[label] = stale
    return removed_by_target
