"""Declarative manifest loader and environment variable resolver."""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUPPORTED_CLIENTS = ("codex", "claude_code", "cursor", "windsurf", "vscode", "gemini_cli", "opencode")
_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_:]*)\}")


@dataclass(frozen=True)
class McpServerSpec:
    name: str
    command: str
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    startup_timeout_sec: int = 30
    tool_timeout_sec: int = 600
    enabled: bool = True


@dataclass(frozen=True)
class SyncManifest:
    manifest_path: Path
    skills_dir: Path | None
    agents_md: Path | None
    backup_dir: Path
    clients: tuple[str, ...]
    mcp_servers: dict[str, McpServerSpec]


def expand_placeholders(value: str, *, manifest_dir: Path, home_dir: Path) -> str:
    """Expand ${HOME}, ${MANIFEST_DIR}, and ${ENV:VAR_NAME} placeholders safely."""

    def _replace(match: re.Match[str]) -> str:
        token = match.group(1)
        if token == "HOME":
            return str(home_dir)
        if token == "MANIFEST_DIR":
            return str(manifest_dir)
        if token.startswith("ENV:"):
            env_key = token.split(":", 1)[1]
            return os.environ.get(env_key, "")
        return os.environ.get(token, match.group(0))

    expanded = _VAR_PATTERN.sub(_replace, value)
    if expanded.startswith("~/"):
        expanded = str(home_dir / expanded[2:])
    return expanded


def load_manifest(path: Path, *, home_dir: Path | None = None) -> SyncManifest:
    """Load and validate an agentsync.toml or agentsync.json manifest."""
    resolved_home = (home_dir or Path.home()).resolve()
    manifest_path = path.resolve()
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest file not found: {manifest_path}")

    manifest_dir = manifest_path.parent
    raw_text = manifest_path.read_text(encoding="utf-8")
    if manifest_path.suffix.lower() == ".json":
        raw_data: dict[str, Any] = json.loads(raw_text)
    else:
        raw_data = tomllib.loads(raw_text)

    settings = raw_data.get("settings") or {}
    raw_clients = settings.get("clients") or list(SUPPORTED_CLIENTS)
    unknown = [c for c in raw_clients if c not in SUPPORTED_CLIENTS]
    if unknown:
        raise ValueError(f"Unsupported client(s) in manifest: {unknown}. Allowed: {SUPPORTED_CLIENTS}")

    def _resolve_opt_path(raw_val: str | None) -> Path | None:
        if not raw_val:
            return None
        expanded = expand_placeholders(raw_val, manifest_dir=manifest_dir, home_dir=resolved_home)
        p = Path(expanded)
        return p if p.is_absolute() else (manifest_dir / p).resolve()

    skills_dir = _resolve_opt_path(settings.get("skills_dir", "skills"))
    agents_md = _resolve_opt_path(settings.get("agents_md"))
    raw_backup = settings.get("backup_dir", "${HOME}/.config/agentsync-backups")
    backup_dir = Path(expand_placeholders(raw_backup, manifest_dir=manifest_dir, home_dir=resolved_home))
    if not backup_dir.is_absolute():
        backup_dir = (manifest_dir / backup_dir).resolve()

    raw_mcps = raw_data.get("mcp_servers") or {}
    if not isinstance(raw_mcps, dict):
        raise ValueError("'mcp_servers' must be a table/object mapping server names to specs.")

    mcp_servers: dict[str, McpServerSpec] = {}
    for name, spec in raw_mcps.items():
        if not re.match(r"^[A-Za-z0-9_-]+$", name):
            raise ValueError(f"Invalid MCP server name '{name}': use alphanumeric, '_' or '-'.")
        if not isinstance(spec, dict) or not spec.get("command"):
            raise ValueError(f"MCP server '{name}' must define a non-empty 'command'.")
        cmd = expand_placeholders(str(spec["command"]), manifest_dir=manifest_dir, home_dir=resolved_home)
        args = tuple(
            expand_placeholders(str(a), manifest_dir=manifest_dir, home_dir=resolved_home)
            for a in (spec.get("args") or [])
        )
        env_raw = spec.get("env") or {}
        env = {
            str(k): expand_placeholders(str(v), manifest_dir=manifest_dir, home_dir=resolved_home)
            for k, v in env_raw.items()
        }
        mcp_servers[name] = McpServerSpec(
            name=name,
            command=cmd,
            args=args,
            env=env,
            startup_timeout_sec=int(spec.get("startup_timeout_sec", 30)),
            tool_timeout_sec=int(spec.get("tool_timeout_sec", 600)),
            enabled=bool(spec.get("enabled", True)),
        )

    return SyncManifest(
        manifest_path=manifest_path,
        skills_dir=skills_dir,
        agents_md=agents_md,
        backup_dir=backup_dir,
        clients=tuple(raw_clients),
        mcp_servers=mcp_servers,
    )


def filter_manifest(
    manifest: SyncManifest,
    *,
    only: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
) -> SyncManifest:
    """Return a filtered SyncManifest restricted by --only and/or --exclude MCP server names."""
    if not only and not exclude:
        return manifest

    only_set = {s.strip() for s in only if s.strip()}
    exclude_set = {s.strip() for s in exclude if s.strip()}
    unknown_only = sorted(only_set - set(manifest.mcp_servers))
    if unknown_only:
        raise ValueError(
            f"Unknown MCP server(s) in --only: {unknown_only}. Available: {sorted(manifest.mcp_servers)}"
        )

    filtered = {
        name: spec
        for name, spec in manifest.mcp_servers.items()
        if (not only_set or name in only_set) and (name not in exclude_set)
    }
    return SyncManifest(
        manifest_path=manifest.manifest_path,
        skills_dir=manifest.skills_dir,
        agents_md=manifest.agents_md,
        backup_dir=manifest.backup_dir,
        clients=manifest.clients,
        mcp_servers=filtered,
    )
