"""Bootstrap an agentsync.toml manifest from existing installed agent client configs."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .adapters import atomic_write_text, client_config_targets, project_config_targets
from .manifest import SUPPORTED_CLIENTS, McpServerSpec

_VALID_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_SECRET_KEY_RE = re.compile(
    r"(TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|APIKEY|PRIVATE_KEY|ACCESS_KEY|CREDENTIAL|AUTH)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ImportReport:
    output_path: str
    written: bool
    scanned_clients: tuple[str, ...]
    discovered_clients: tuple[str, ...]
    servers: dict[str, McpServerSpec]
    sources: dict[str, list[str]]
    redacted_env_vars: tuple[str, ...]
    skipped_entries: tuple[str, ...]
    rendered_toml: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "output_path": self.output_path,
            "written": self.written,
            "scanned_clients": list(self.scanned_clients),
            "discovered_clients": list(self.discovered_clients),
            "imported_server_count": len(self.servers),
            "imported_servers": list(self.servers.keys()),
            "sources": self.sources,
            "redacted_env_vars": list(self.redacted_env_vars),
            "skipped_entries": list(self.skipped_entries),
        }


def sanitize_path_tokens(value: str, *, home_dir: Path, project_dir: Path | None = None) -> str:
    """Replace machine-specific home (and optional project) prefixes with portable placeholders."""
    out = value
    home_str = str(home_dir.resolve())
    if home_str and home_str != "/":
        out = out.replace(home_str, "${HOME}")
    if out.startswith("~/"):
        out = "${HOME}/" + out[2:]
    elif out == "~":
        out = "${HOME}"
    if project_dir is not None:
        proj_str = str(project_dir.resolve())
        if proj_str and proj_str != "/" and proj_str != home_str:
            out = out.replace(proj_str, "${MANIFEST_DIR}")
    return out


def sanitize_env_map(
    raw_env: dict[str, Any],
    *,
    server_name: str,
    home_dir: Path,
    project_dir: Path | None,
    redact_secrets: bool,
    redacted_log: list[str],
) -> dict[str, str]:
    """Sanitize paths in env values and convert secret-bearing env values into ${ENV:KEY} placeholders."""
    cleaned: dict[str, str] = {}
    for k, v in raw_env.items():
        key = str(k).strip()
        if not key:
            continue
        val_str = str(v)
        if redact_secrets and _SECRET_KEY_RE.search(key) and not val_str.startswith("${ENV:"):
            cleaned[key] = f"${{ENV:{key}}}"
            redacted_log.append(f"{server_name}.{key}")
        else:
            cleaned[key] = sanitize_path_tokens(val_str, home_dir=home_dir, project_dir=project_dir)
    return cleaned


def _normalize_server_name(raw_name: str) -> str:
    if _VALID_NAME_RE.match(raw_name):
        return raw_name
    normalized = re.sub(r"[^A-Za-z0-9_-]+", "-", raw_name).strip("-")
    return normalized or "mcp-server"


def _extract_client_servers(
    client: str,
    cfg_path: Path,
    format_kind: str,
    *,
    home_dir: Path,
    project_dir: Path | None,
    redact_secrets: bool,
    redacted_log: list[str],
    skipped_log: list[str],
) -> dict[str, McpServerSpec]:
    raw_text = cfg_path.read_text(encoding="utf-8")
    if not raw_text.strip():
        return {}

    extracted: dict[str, McpServerSpec] = {}
    if format_kind == "codex_toml":
        data = tomllib.loads(raw_text)
        section = data.get("mcp_servers") or {}
        if not isinstance(section, dict):
            return {}
        for raw_name, item in section.items():
            if not isinstance(item, dict):
                continue
            cmd_raw = item.get("command")
            if not isinstance(cmd_raw, str) or not cmd_raw.strip():
                skipped_log.append(f"{client}:{raw_name} (non-stdio or missing command)")
                continue
            norm_name = _normalize_server_name(str(raw_name))
            cmd = sanitize_path_tokens(cmd_raw.strip(), home_dir=home_dir, project_dir=project_dir)
            args = tuple(
                sanitize_path_tokens(str(a), home_dir=home_dir, project_dir=project_dir)
                for a in (item.get("args") or [])
            )
            env_raw = item.get("env") if isinstance(item.get("env"), dict) else {}
            env = sanitize_env_map(
                env_raw,
                server_name=norm_name,
                home_dir=home_dir,
                project_dir=project_dir,
                redact_secrets=redact_secrets,
                redacted_log=redacted_log,
            )
            extracted[norm_name] = McpServerSpec(
                name=norm_name,
                command=cmd,
                args=args,
                env=env,
                startup_timeout_sec=int(item.get("startup_timeout_sec", 30)),
                tool_timeout_sec=int(item.get("tool_timeout_sec", 600)),
                enabled=bool(item.get("enabled", True)),
            )
        return extracted

    data = json.loads(raw_text)
    root_key = "mcp" if format_kind == "opencode" else ("servers" if format_kind == "vscode_servers" else "mcpServers")
    section = data.get(root_key) or {}
    if not isinstance(section, dict):
        return {}

    for raw_name, item in section.items():
        if not isinstance(item, dict):
            continue
        norm_name = _normalize_server_name(str(raw_name))
        if format_kind == "opencode":
            cmd_list = item.get("command")
            if not isinstance(cmd_list, list) or not cmd_list or not str(cmd_list[0]).strip():
                skipped_log.append(f"{client}:{raw_name} (non-local or missing command list)")
                continue
            cmd = sanitize_path_tokens(str(cmd_list[0]).strip(), home_dir=home_dir, project_dir=project_dir)
            args = tuple(
                sanitize_path_tokens(str(a), home_dir=home_dir, project_dir=project_dir)
                for a in cmd_list[1:]
            )
            env_raw = item.get("environment") if isinstance(item.get("environment"), dict) else {}
            enabled = bool(item.get("enabled", True))
        else:
            cmd_raw = item.get("command")
            if not isinstance(cmd_raw, str) or not cmd_raw.strip():
                skipped_log.append(f"{client}:{raw_name} (remote SSE/HTTP or missing command)")
                continue
            cmd = sanitize_path_tokens(cmd_raw.strip(), home_dir=home_dir, project_dir=project_dir)
            args = tuple(
                sanitize_path_tokens(str(a), home_dir=home_dir, project_dir=project_dir)
                for a in (item.get("args") or [])
            )
            env_raw = item.get("env") if isinstance(item.get("env"), dict) else {}
            enabled = not bool(item.get("disabled", False))

        env = sanitize_env_map(
            env_raw,
            server_name=norm_name,
            home_dir=home_dir,
            project_dir=project_dir,
            redact_secrets=redact_secrets,
            redacted_log=redacted_log,
        )
        extracted[norm_name] = McpServerSpec(
            name=norm_name,
            command=cmd,
            args=args,
            env=env,
            enabled=enabled,
        )
    return extracted


def render_manifest_toml(
    servers: dict[str, McpServerSpec],
    *,
    clients: tuple[str, ...] = SUPPORTED_CLIENTS,
) -> str:
    """Serialize imported McpServerSpec definitions into a validated agentsync.toml string."""
    lines = [
        "# agentsync.toml — Imported single-source-of-truth manifest",
        "[settings]",
        'skills_dir = "skills"',
        f"clients = {json.dumps(list(clients), ensure_ascii=False)}",
        'backup_dir = "${HOME}/.config/agentsync-backups"',
        "",
    ]
    for name, spec in servers.items():
        lines.append(f"[mcp_servers.{name}]")
        lines.append(f"command = {json.dumps(spec.command, ensure_ascii=False)}")
        lines.append(f"args = {json.dumps(list(spec.args), ensure_ascii=False)}")
        if not spec.enabled:
            lines.append("enabled = false")
        lines.append(f"startup_timeout_sec = {spec.startup_timeout_sec}")
        lines.append(f"tool_timeout_sec = {spec.tool_timeout_sec}")
        if spec.env:
            lines.append("")
            lines.append(f"[mcp_servers.{name}.env]")
            for k, v in spec.env.items():
                lines.append(f"{json.dumps(k, ensure_ascii=False) if not _VALID_NAME_RE.match(k) else k} = {json.dumps(v, ensure_ascii=False)}")
        lines.append("")

    rendered = "\n".join(lines).rstrip() + "\n"
    # Enforce AGENTS.md invariant #2: validate TOML syntax before any disk write
    parsed = tomllib.loads(rendered)
    for name in servers:
        if name not in (parsed.get("mcp_servers") or {}):
            raise ValueError(f"Generated manifest failed TOML round-trip check for mcp_servers.{name}")
    return rendered


def import_existing_configs(
    output_manifest: Path,
    *,
    home_dir: Path | None = None,
    project_dir: Path | None = None,
    clients: tuple[str, ...] = SUPPORTED_CLIENTS,
    redact_secrets: bool = True,
    dry_run: bool = False,
    force: bool = False,
) -> ImportReport:
    """Discover MCP servers across installed client configs and emit a sanitized agentsync.toml."""
    unknown = [c for c in clients if c not in SUPPORTED_CLIENTS]
    if unknown:
        raise ValueError(f"Unsupported client(s): {unknown}. Allowed: {SUPPORTED_CLIENTS}")

    resolved_home = (home_dir or Path.home()).resolve()
    resolved_project = project_dir.resolve() if project_dir is not None else None
    out_path = output_manifest.resolve()

    if out_path.exists() and not force and not dry_run:
        raise FileExistsError(
            f"Output manifest already exists: {out_path} (pass --force to overwrite or --dry-run to preview)"
        )

    targets = (
        project_config_targets(resolved_project)
        if resolved_project is not None
        else client_config_targets(resolved_home)
    )

    merged_servers: dict[str, McpServerSpec] = {}
    sources: dict[str, list[str]] = {}
    discovered_clients: list[str] = []
    redacted_log: list[str] = []
    skipped_log: list[str] = []

    for client in clients:
        cfg_path, fmt = targets[client]
        if not cfg_path.is_file():
            continue
        discovered_clients.append(client)
        found = _extract_client_servers(
            client,
            cfg_path,
            fmt,
            home_dir=resolved_home,
            project_dir=resolved_project,
            redact_secrets=redact_secrets,
            redacted_log=redacted_log,
            skipped_log=skipped_log,
        )
        for srv_name, spec in found.items():
            sources.setdefault(srv_name, []).append(client)
            if srv_name not in merged_servers:
                merged_servers[srv_name] = spec

    rendered = render_manifest_toml(merged_servers, clients=clients)
    written = False
    if not dry_run:
        atomic_write_text(out_path, rendered)
        written = True

    return ImportReport(
        output_path=str(out_path),
        written=written,
        scanned_clients=tuple(clients),
        discovered_clients=tuple(discovered_clients),
        servers=merged_servers,
        sources=sources,
        redacted_env_vars=tuple(dict.fromkeys(redacted_log)),
        skipped_entries=tuple(skipped_log),
        rendered_toml=rendered,
    )
