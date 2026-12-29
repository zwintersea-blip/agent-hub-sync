"""High-level synchronization orchestrator and CLI entrypoint."""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .adapters import (
    ConfigSyncResult,
    atomic_write_text,
    backup_file,
    client_config_targets,
    project_config_targets,
    remove_codex_toml_servers,
    remove_json_client_servers,
    rollback_snapshot,
    sync_codex_toml,
    sync_json_client,
)
from .doctor import list_backup_snapshots, run_doctor
from .importer import import_existing_configs
from .manifest import SUPPORTED_CLIENTS, SyncManifest, filter_manifest, load_manifest
from .skills import (
    discover_skills,
    project_skill_target_map,
    prune_dangling_symlinks,
    skill_target_map,
    sync_skills,
)

STARTER_MANIFEST = """# agentsync.toml — Single source of truth for AI coding agents
[settings]
skills_dir = "skills"
# Optional global instructions file synced to ~/.codex/AGENTS.md and ~/.claude/CLAUDE.md:
# agents_md = "AGENTS.md"
clients = ["codex", "claude_code", "cursor", "windsurf", "vscode", "gemini_cli", "opencode"]
backup_dir = "${HOME}/.config/agentsync-backups"

[mcp_servers.filesystem-docs]
command = "npx"
args = ["-y", "@modelcontextprotocol/server-filesystem", "${MANIFEST_DIR}"]
startup_timeout_sec = 30
tool_timeout_sec = 300
"""

STARTER_SKILL = """---
name: code-review-checklist
description: Structured security, edge-case, and regression review checklist for pull requests.
---

# Code Review Checklist

1. Verify input validation, path traversal boundaries, and authentication checks.
2. Confirm error handling preserves diagnostics without leaking secrets or tokens.
3. Ensure unit tests cover both the happy path and boundary conditions.
"""


def _sync_global_instructions(
    manifest: SyncManifest,
    *,
    home_dir: Path,
    project_dir: Path | None,
    apply: bool,
    force_create_parent: bool,
    run_tag: str,
) -> list[dict[str, str]]:
    if manifest.agents_md is None or not manifest.agents_md.is_file():
        return []
    desired = manifest.agents_md.read_text(encoding="utf-8")
    targets: list[tuple[str, Path]] = []
    if project_dir is not None:
        if any(c in manifest.clients for c in ("codex", "cursor", "windsurf", "opencode", "gemini_cli")):
            targets.append(("project_agents_md", project_dir / "AGENTS.md"))
        if "claude_code" in manifest.clients:
            targets.append(("project_claude_md", project_dir / "CLAUDE.md"))
    else:
        if "codex" in manifest.clients:
            targets.append(("codex_agents_md", home_dir / ".codex" / "AGENTS.md"))
        if "claude_code" in manifest.clients:
            targets.append(("claude_md", home_dir / ".claude" / "CLAUDE.md"))

    reports: list[dict[str, str]] = []
    for label, dst in targets:
        if dst.resolve() == manifest.agents_md.resolve():
            reports.append({"target": label, "path": str(dst), "status": "up_to_date"})
            continue
        if not dst.parent.exists() and not force_create_parent:
            reports.append({"target": label, "path": str(dst), "status": "skipped_not_installed"})
            continue
        current = dst.read_text(encoding="utf-8") if dst.is_file() else ""
        if current == desired:
            reports.append({"target": label, "path": str(dst), "status": "up_to_date"})
        elif not apply:
            reports.append({"target": label, "path": str(dst), "status": "needs_update"})
        else:
            backup_file(dst, backup_root=manifest.backup_dir, run_tag=run_tag, client=label)
            atomic_write_text(dst, desired)
            reports.append({"target": label, "path": str(dst), "status": "updated"})
    return reports


def execute_sync(
    manifest: SyncManifest,
    *,
    home_dir: Path | None = None,
    project_dir: Path | None = None,
    apply: bool = False,
    force_create_parent: bool = False,
    run_tag: str | None = None,
) -> dict[str, Any]:
    resolved_home = (home_dir or Path.home()).resolve()
    resolved_project = project_dir.resolve() if project_dir is not None else None
    if resolved_project is not None and not resolved_project.is_dir():
        raise FileNotFoundError(f"Target project directory does not exist: {resolved_project}")

    tag = run_tag or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if resolved_project is not None:
        targets = project_config_targets(resolved_project)
        effective_create = True
    else:
        targets = client_config_targets(resolved_home)
        effective_create = force_create_parent

    config_results: list[ConfigSyncResult] = []
    for client in manifest.clients:
        cfg_path, fmt = targets[client]
        if fmt == "codex_toml":
            res = sync_codex_toml(
                cfg_path,
                manifest.mcp_servers,
                apply=apply,
                force_create_parent=effective_create,
                backup_root=manifest.backup_dir,
                run_tag=tag,
            )
        else:
            res = sync_json_client(
                client,
                cfg_path,
                manifest.mcp_servers,
                format_kind=fmt,
                apply=apply,
                force_create_parent=effective_create,
                backup_root=manifest.backup_dir,
                run_tag=tag,
            )
        config_results.append(res)

    skills = discover_skills(manifest.skills_dir)
    if resolved_project is not None:
        skill_targets = project_skill_target_map(resolved_project, manifest.clients)
    else:
        skill_targets = skill_target_map(resolved_home, manifest.clients)
    skill_results = sync_skills(
        skills,
        skill_targets,
        apply=apply,
        force_create_parent=effective_create,
        backup_root=manifest.backup_dir,
        run_tag=tag,
    )
    instruction_results = _sync_global_instructions(
        manifest,
        home_dir=resolved_home,
        project_dir=resolved_project,
        apply=apply,
        force_create_parent=effective_create,
        run_tag=tag,
    )

    has_drift = (
        any(r.status in ("needs_update", "updated") for r in config_results)
        or any(r.status in ("needs_sync", "synced") for r in skill_results)
        or any(r["status"] in ("needs_update", "updated") for r in instruction_results)
    )

    return {
        "ok": True,
        "scope": "project" if resolved_project is not None else "user",
        "project_dir": str(resolved_project) if resolved_project is not None else None,
        "mode": "apply" if apply else "check",
        "run_tag": tag,
        "in_sync": not has_drift if not apply else True,
        "drift_detected": has_drift,
        "manifest": str(manifest.manifest_path),
        "skills_discovered": [s.name for s in skills],
        "clients": [r.to_dict() for r in config_results],
        "diffs": {r.client: r.diff for r in config_results if r.diff},
        "skills": [r.to_dict() for r in skill_results],
        "instructions": instruction_results,
    }


def execute_remove(
    server_names: tuple[str, ...],
    *,
    clients: tuple[str, ...] = SUPPORTED_CLIENTS,
    home_dir: Path | None = None,
    project_dir: Path | None = None,
    backup_dir: Path | None = None,
    apply: bool = True,
    run_tag: str | None = None,
) -> dict[str, Any]:
    """Decommission one or more MCP server names across selected client configs with snapshot backups."""
    cleaned_names = tuple(dict.fromkeys(s.strip() for s in server_names if s.strip()))
    if not cleaned_names:
        raise ValueError("Provide at least one MCP server name to remove.")
    unknown = [c for c in clients if c not in SUPPORTED_CLIENTS]
    if unknown:
        raise ValueError(f"Unsupported client(s): {unknown}. Allowed: {SUPPORTED_CLIENTS}")

    resolved_home = (home_dir or Path.home()).resolve()
    resolved_project = project_dir.resolve() if project_dir is not None else None
    if resolved_project is not None and not resolved_project.is_dir():
        raise FileNotFoundError(f"Target project directory does not exist: {resolved_project}")

    resolved_backup = (
        backup_dir.resolve()
        if backup_dir is not None
        else (resolved_home / ".config" / "agentsync-backups")
    )
    tag = run_tag or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    targets = (
        project_config_targets(resolved_project)
        if resolved_project is not None
        else client_config_targets(resolved_home)
    )

    results: list[ConfigSyncResult] = []
    for client in clients:
        cfg_path, fmt = targets[client]
        if fmt == "codex_toml":
            res = remove_codex_toml_servers(
                cfg_path,
                cleaned_names,
                apply=apply,
                backup_root=resolved_backup,
                run_tag=tag,
            )
        else:
            res = remove_json_client_servers(
                client,
                cfg_path,
                cleaned_names,
                format_kind=fmt,
                apply=apply,
                backup_root=resolved_backup,
                run_tag=tag,
            )
        results.append(res)

    changed_any = any(r.status in ("needs_update", "updated") for r in results)
    return {
        "ok": True,
        "scope": "project" if resolved_project is not None else "user",
        "project_dir": str(resolved_project) if resolved_project is not None else None,
        "mode": "apply" if apply else "dry-run",
        "run_tag": tag,
        "target_servers": list(cleaned_names),
        "changed": changed_any,
        "clients": [r.to_dict() for r in results],
        "diffs": {r.client: r.diff for r in results if r.diff},
    }


def _cmd_init(target_dir: Path) -> int:
    target_dir.mkdir(parents=True, exist_ok=True)
    manifest_file = target_dir / "agentsync.toml"
    skill_file = target_dir / "skills" / "code-review-checklist" / "SKILL.md"
    if not manifest_file.exists():
        atomic_write_text(manifest_file, STARTER_MANIFEST)
    if not skill_file.exists():
        atomic_write_text(skill_file, STARTER_SKILL)
    print(f"Initialized agentsync workspace at {target_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentsync",
        description="Synchronize MCP servers, skills, and AGENTS.md across Codex CLI, Claude Code, Cursor, Gemini CLI, and OpenCode.",
    )
    parser.add_argument("--version", action="version", version=f"agentsync {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Scaffold a starter agentsync.toml and sample skill")
    p_init.add_argument("--dir", type=Path, default=Path("."), help="Target directory (default: current directory)")

    p_imp = sub.add_parser(
        "import",
        help="Bootstrap a sanitized agentsync.toml from existing Codex, Claude Code, Cursor, or VS Code configs",
    )
    p_imp.add_argument("-o", "--output", type=Path, default=Path("agentsync.toml"), help="Output manifest TOML path")
    p_imp.add_argument("--home", type=Path, default=None, help="Override source HOME directory")
    p_imp.add_argument("--project-dir", type=Path, default=None, help="Import from project-scoped client configs instead of user home")
    p_imp.add_argument("--clients", type=str, default="", help="Optional comma-separated subset of clients to scan")
    p_imp.add_argument(
        "--no-redact-secrets",
        action="store_true",
        help="Keep literal secret values instead of converting TOKEN/KEY/SECRET env vars to ${ENV:VAR}",
    )
    p_imp.add_argument("--dry-run", action="store_true", help="Preview imported TOML without writing to disk")
    p_imp.add_argument("--force", action="store_true", help="Overwrite output manifest if it already exists")
    p_imp.add_argument("--json", action="store_true", help="Emit machine-readable JSON import report")

    for name, help_text in (
        ("check", "Read-only drift check across installed agent clients (exits 2 on drift)"),
        ("diff", "Preview unified diffs of pending client configuration updates"),
        ("apply", "Atomically apply MCP and skill updates with automatic backups"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("-m", "--manifest", type=Path, default=Path("agentsync.toml"), help="Path to agentsync.toml or .json")
        p.add_argument("--home", type=Path, default=None, help="Override target HOME directory (useful for sandbox/CI testing)")
        p.add_argument("--project-dir", type=Path, default=None, help="Sync repo-scoped agent configs (.mcp.json, .cursor/mcp.json, .vscode/mcp.json) inside a project workspace")
        p.add_argument("--only", type=str, default="", help="Comma-separated list of MCP server names to include")
        p.add_argument("--exclude", type=str, default="", help="Comma-separated list of MCP server names to exclude")
        p.add_argument("--create-missing-dirs", action="store_true", help="Create client config directories even if not installed yet")
        p.add_argument("--json", action="store_true", help="Emit machine-readable JSON report")

    p_doc = sub.add_parser("doctor", help="Validate MCP binaries, skill frontmatter, and symlink health")
    p_doc.add_argument("-m", "--manifest", type=Path, default=Path("agentsync.toml"), help="Path to agentsync.toml or .json")
    p_doc.add_argument("--home", type=Path, default=None, help="Override target HOME directory")
    p_doc.add_argument("--only", type=str, default="", help="Comma-separated list of MCP server names to inspect")
    p_doc.add_argument("--exclude", type=str, default="", help="Comma-separated list of MCP server names to skip")
    p_doc.add_argument("--strict", action="store_true", help="Treat warnings (e.g. broken symlinks or missing frontmatter) as errors")
    p_doc.add_argument("--json", action="store_true", help="Emit machine-readable JSON diagnostics")

    p_pr = sub.add_parser("prune-stale", help="Detect or remove dangling skill symlinks across client skill folders")
    p_pr.add_argument("-m", "--manifest", type=Path, default=Path("agentsync.toml"), help="Path to agentsync.toml or .json")
    p_pr.add_argument("--home", type=Path, default=None, help="Override target HOME directory")
    p_pr.add_argument("--project-dir", type=Path, default=None, help="Prune dangling skill symlinks inside a project workspace")
    p_pr.add_argument("--apply", action="store_true", help="Unlink dangling symlinks (default is read-only dry-run)")
    p_pr.add_argument("--json", action="store_true", help="Emit JSON report")

    p_rm = sub.add_parser(
        "remove",
        help="Safely decommission one or more MCP server names across all installed client configs with backups",
    )
    p_rm.add_argument("servers", nargs="+", help="MCP server name(s) to remove")
    p_rm.add_argument("--home", type=Path, default=None, help="Override target HOME directory")
    p_rm.add_argument("--project-dir", type=Path, default=None, help="Remove from project-scoped client configs instead of user home")
    p_rm.add_argument("--clients", type=str, default="", help="Optional comma-separated subset of clients to modify")
    p_rm.add_argument("--backup-dir", type=Path, default=None, help="Custom snapshot backup root directory")
    p_rm.add_argument("--dry-run", action="store_true", help="Preview unified diffs without modifying client files")
    p_rm.add_argument("--json", action="store_true", help="Emit machine-readable JSON removal report")

    p_ls = sub.add_parser("list-backups", help="List available rollback snapshots sorted newest-first")
    p_ls.add_argument("--backup-dir", type=Path, default=Path.home() / ".config" / "agentsync-backups")
    p_ls.add_argument("--json", action="store_true", help="Emit JSON snapshot list")

    p_rb = sub.add_parser("rollback", help="Restore client configuration files from a backup run_tag")
    p_rb.add_argument("run_tag", help="Backup snapshot tag printed during 'agentsync apply'")
    p_rb.add_argument("--backup-dir", type=Path, default=Path.home() / ".config" / "agentsync-backups")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init":
        return _cmd_init(args.dir.resolve())

    if args.command == "import":
        selected_clients = (
            tuple(c.strip() for c in args.clients.split(",") if c.strip())
            if args.clients
            else SUPPORTED_CLIENTS
        )
        imp_report = import_existing_configs(
            args.output,
            home_dir=args.home,
            project_dir=args.project_dir,
            clients=selected_clients,
            redact_secrets=not args.no_redact_secrets,
            dry_run=args.dry_run,
            force=args.force,
        )
        if args.json:
            payload = imp_report.to_dict()
            if args.dry_run:
                payload["rendered_toml"] = imp_report.rendered_toml
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif args.dry_run:
            print(imp_report.rendered_toml.rstrip())
        else:
            print(
                f"[IMPORTED] wrote {len(imp_report.servers)} MCP server(s) from "
                f"{', '.join(imp_report.discovered_clients) or 'none'} -> {imp_report.output_path}"
            )
            for name, client_list in imp_report.sources.items():
                print(f"  - {name:20s} (from: {', '.join(client_list)})")
            for red in imp_report.redacted_env_vars:
                print(f"  * redacted secret env -> ${{ENV:...}}: {red}")
        return 0

    if args.command == "prune-stale":
        manifest = load_manifest(args.manifest, home_dir=args.home)
        if args.project_dir is not None:
            tmap = project_skill_target_map(args.project_dir.resolve(), manifest.clients)
        else:
            resolved_home = (args.home or Path.home()).resolve()
            tmap = skill_target_map(resolved_home, manifest.clients)
        stale = prune_dangling_symlinks(
            tmap,
            apply=args.apply,
        )
        total = sum(len(v) for v in stale.values())
        if args.json:
            print(json.dumps({"ok": True, "mode": "apply" if args.apply else "dry-run", "count": total, "stale": stale}, indent=2))
        elif total == 0:
            print("No dangling skill symlinks found.")
        else:
            verb = "Removed" if args.apply else "Found"
            print(f"{verb} {total} dangling skill symlink(s):")
            for label, paths in stale.items():
                for p in paths:
                    print(f"  - [{label}] {p}")
        return 0

    if args.command == "list-backups":
        snaps = list_backup_snapshots(args.backup_dir.resolve())
        if args.json:
            print(json.dumps({"snapshots": snaps}, ensure_ascii=False, indent=2))
        elif not snaps:
            print("No backup snapshots found.")
        else:
            for s in snaps:
                print(f"{s['run_tag']}  configs={s['config_files_count']}  skills={s['archived_skills_count']}")
        return 0

    if args.command == "doctor":
        manifest = filter_manifest(
            load_manifest(args.manifest, home_dir=args.home),
            only=tuple(args.only.split(",")) if args.only else (),
            exclude=tuple(args.exclude.split(",")) if args.exclude else (),
        )
        diag = run_doctor(manifest, home_dir=args.home)
        if args.json:
            print(json.dumps(diag, ensure_ascii=False, indent=2))
        else:
            status_str = "HEALTHY" if diag["healthy"] else ("WARN" if diag["ok"] else "ERROR")
            print(f"[DOCTOR:{status_str}] installed_clients={', '.join(diag['installed_clients']) or 'none'}")
            for m in diag["mcp_servers"]:
                mark = "OK" if m["command_ok"] else "MISSING"
                print(f"  - mcp {m['name']:16s}: {mark} ({m['resolved_command'] or m['command']})")
            for w in diag["warnings"]:
                print(f"  ! warning: {w}")
            for e in diag["errors"]:
                print(f"  x error:   {e}")
        if not diag["ok"] or (args.strict and not diag["healthy"]):
            return 1
        return 0

    if args.command == "rollback":
        restored = rollback_snapshot(args.backup_dir.resolve(), args.run_tag)
        print(json.dumps({"ok": True, "restored": restored}, indent=2))
        return 0

    if args.command == "remove":
        selected_clients = (
            tuple(c.strip() for c in args.clients.split(",") if c.strip())
            if args.clients
            else SUPPORTED_CLIENTS
        )
        rm_report = execute_remove(
            tuple(args.servers),
            clients=selected_clients,
            home_dir=args.home,
            project_dir=args.project_dir,
            backup_dir=args.backup_dir,
            apply=not args.dry_run,
        )
        if args.json:
            payload = dict(rm_report)
            if not args.dry_run:
                payload.pop("diffs", None)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif args.dry_run:
            diffs = rm_report.get("diffs") or {}
            if not diffs:
                print("Target MCP server(s) not present in any scanned client configuration.")
            else:
                for client, diff_text in diffs.items():
                    print(f"=== {client} ===")
                    print(diff_text.rstrip())
        else:
            print(f"[REMOVED] servers={', '.join(rm_report['target_servers'])} run_tag={rm_report['run_tag']}")
            for c in rm_report["clients"]:
                removed_str = f" (removed: {', '.join(c['changed_servers'])})" if c["changed_servers"] else ""
                print(f"  - client {c['client']:12s}: {c['status']}{removed_str}")
        return 0

    manifest = filter_manifest(
        load_manifest(args.manifest, home_dir=args.home),
        only=tuple(args.only.split(",")) if args.only else (),
        exclude=tuple(args.exclude.split(",")) if args.exclude else (),
    )
    is_apply = args.command == "apply"
    report = execute_sync(
        manifest,
        home_dir=args.home,
        project_dir=args.project_dir,
        apply=is_apply,
        force_create_parent=args.create_missing_dirs,
    )

    if args.command == "diff" and not args.json:
        diffs = report.get("diffs") or {}
        if not diffs:
            print("All configured client MCP blocks are up to date.")
        else:
            for client, diff_text in diffs.items():
                print(f"=== {client} ===")
                print(diff_text.rstrip())
        return 0

    if args.json:
        out = dict(report)
        if args.command != "diff":
            out.pop("diffs", None)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        mode_label = "APPLIED" if is_apply else "CHECK"
        print(f"[{mode_label}] manifest={report['manifest']} run_tag={report['run_tag']}")
        for c in report["clients"]:
            changed = f" ({', '.join(c['changed_servers'])})" if c["changed_servers"] else ""
            print(f"  - client {c['client']:12s}: {c['status']}{changed}")
        for s in report["skills"]:
            changed = f" ({', '.join(s['changed_skills'])})" if s["changed_skills"] else ""
            print(f"  - skills {s['target']:12s}: {s['status']}{changed}")

    if args.command == "check" and report["drift_detected"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
