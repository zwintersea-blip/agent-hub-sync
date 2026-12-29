"""Client configuration adapters for Codex CLI, Claude Code, Cursor, Gemini CLI, and OpenCode."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .manifest import McpServerSpec

TOML_BEGIN = "# >>> agentsync managed MCP servers (do not edit inside block) >>>"
TOML_END = "# <<< agentsync managed MCP servers <<<"


@dataclass(frozen=True)
class ConfigSyncResult:
    client: str
    path: str
    status: str  # "up_to_date" | "needs_update" | "updated" | "skipped_not_installed"
    changed_servers: tuple[str, ...] = ()
    diff: str = ""
    backup_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "client": self.client,
            "path": self.path,
            "status": self.status,
            "changed_servers": list(self.changed_servers),
            "backup_path": self.backup_path,
        }


def atomic_write_text(path: Path, content: str) -> None:
    """Write UTF-8 text atomically via same-directory temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def backup_file(path: Path, *, backup_root: Path, run_tag: str, client: str) -> str:
    """Record pre-modification state of a target file (snapshot if existing, or created-marker if new)."""
    dest_dir = backup_root / run_tag
    dest_dir.mkdir(parents=True, exist_ok=True)
    meta_path = dest_dir / "manifest_paths.json"
    mapping: dict[str, Any] = {}
    if meta_path.is_file():
        mapping = json.loads(meta_path.read_text(encoding="utf-8"))

    key = f"{client}__{path.name}"
    if path.is_file():
        snapshot = dest_dir / key
        shutil.copy2(path, snapshot)
        mapping[key] = str(path)
        atomic_write_text(meta_path, json.dumps(mapping, indent=2) + "\n")
        return str(snapshot)

    created_list: list[str] = list(mapping.get("__created_files__", []))
    if str(path) not in created_list:
        created_list.append(str(path))
    mapping["__created_files__"] = created_list
    atomic_write_text(meta_path, json.dumps(mapping, indent=2) + "\n")
    return ""


def rollback_snapshot(backup_root: Path, run_tag: str) -> list[str]:
    """Restore backed-up config files atomically, remove newly created files, and revert skill operations."""
    snap_dir = backup_root / run_tag
    meta_path = snap_dir / "manifest_paths.json"
    skill_ops_path = snap_dir / "skill_ops.json"
    if not meta_path.is_file() and not skill_ops_path.is_file():
        raise FileNotFoundError(f"Backup snapshot metadata not found: {meta_path}")

    restored: list[str] = []
    if meta_path.is_file():
        mapping: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
        for snap_name, orig_val in mapping.items():
            if snap_name == "__created_files__" and isinstance(orig_val, list):
                for created_str in orig_val:
                    created_path = Path(created_str)
                    if created_path.is_file():
                        created_path.unlink()
                        restored.append(created_str)
                continue
            if not isinstance(orig_val, str):
                continue
            src = snap_dir / snap_name
            dst = Path(orig_val)
            if src.is_file():
                atomic_write_text(dst, src.read_text(encoding="utf-8"))
                restored.append(orig_val)

    if skill_ops_path.is_file():
        ops: list[dict[str, str]] = json.loads(skill_ops_path.read_text(encoding="utf-8"))
        for op in reversed(ops):
            dst = Path(op["target"])
            action = op.get("action")
            if action == "remove_symlink":
                if dst.is_symlink():
                    dst.unlink()
                    restored.append(str(dst))
            elif action == "restore_skill_dir":
                arc = Path(op["archive"])
                if arc.is_dir():
                    if dst.is_symlink():
                        dst.unlink()
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(arc), str(dst))
                    restored.append(str(dst))

    return restored


def _unified_diff(old: str, new: str, label: str) -> str:
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{label}",
            tofile=f"b/{label}",
        )
    )


def render_codex_toml_block(servers: dict[str, McpServerSpec]) -> str:
    """Render a validated TOML block for OpenAI Codex CLI (~/.codex/config.toml)."""
    lines = [TOML_BEGIN]
    for name, spec in servers.items():
        lines.append(f"[mcp_servers.{name}]")
        lines.append(f"command = {json.dumps(spec.command, ensure_ascii=False)}")
        lines.append(f"args = {json.dumps(list(spec.args), ensure_ascii=False)}")
        lines.append(f"enabled = {'true' if spec.enabled else 'false'}")
        lines.append(f"startup_timeout_sec = {spec.startup_timeout_sec}")
        lines.append(f"tool_timeout_sec = {spec.tool_timeout_sec}")
        if spec.env:
            lines.append("")
            lines.append(f"[mcp_servers.{name}.env]")
            for k, v in spec.env.items():
                lines.append(f"{k} = {json.dumps(v, ensure_ascii=False)}")
        lines.append("")
    lines.append(TOML_END)
    return "\n".join(lines)


def sync_codex_toml(
    cfg_path: Path,
    servers: dict[str, McpServerSpec],
    *,
    apply: bool,
    force_create_parent: bool,
    backup_root: Path,
    run_tag: str,
) -> ConfigSyncResult:
    if not cfg_path.parent.exists() and not force_create_parent:
        return ConfigSyncResult("codex", str(cfg_path), "skipped_not_installed")

    orig = cfg_path.read_text(encoding="utf-8") if cfg_path.is_file() else ""
    parsed_orig = tomllib.loads(orig) if orig.strip() else {}
    orig_mcps = parsed_orig.get("mcp_servers") or {}

    changed: list[str] = []
    for name, spec in servers.items():
        cur = orig_mcps.get(name)
        if (
            not isinstance(cur, dict)
            or cur.get("command") != spec.command
            or list(cur.get("args") or []) != list(spec.args)
            or cur.get("enabled") is not spec.enabled
            or dict(cur.get("env") or {}) != spec.env
        ):
            changed.append(name)

    if not changed:
        return ConfigSyncResult("codex", str(cfg_path), "up_to_date")

    cleaned = re.sub(
        rf"{re.escape(TOML_BEGIN)}.*?{re.escape(TOML_END)}\n?",
        "",
        orig,
        flags=re.DOTALL,
    )
    for name in servers:
        cleaned = re.sub(
            rf"(?ms)^\[mcp_servers\.{re.escape(name)}(?:\.[^\]]+)?\]\n.*?(?=^\[|\Z)",
            "",
            cleaned,
        )

    block = render_codex_toml_block(servers) if servers else ""
    new_text = cleaned.rstrip()
    if block:
        new_text = (new_text + "\n\n" + block + "\n") if new_text else (block + "\n")
    else:
        new_text = (new_text + "\n") if new_text else ""

    reparsed = tomllib.loads(new_text) if new_text.strip() else {}
    for name in servers:
        if name not in (reparsed.get("mcp_servers") or {}):
            raise ValueError(f"Codex TOML validation failed: missing mcp_servers.{name}")

    diff_text = _unified_diff(orig, new_text, str(cfg_path))
    if not apply:
        return ConfigSyncResult("codex", str(cfg_path), "needs_update", tuple(changed), diff=diff_text)

    bpath = backup_file(cfg_path, backup_root=backup_root, run_tag=run_tag, client="codex")
    atomic_write_text(cfg_path, new_text)
    return ConfigSyncResult("codex", str(cfg_path), "updated", tuple(changed), diff=diff_text, backup_path=bpath)


def sync_json_client(
    client: str,
    cfg_path: Path,
    servers: dict[str, McpServerSpec],
    *,
    format_kind: str,  # "standard" | "claude_stdio" | "vscode_servers" | "opencode"
    apply: bool,
    force_create_parent: bool,
    backup_root: Path,
    run_tag: str,
) -> ConfigSyncResult:
    if not cfg_path.parent.exists() and not force_create_parent:
        return ConfigSyncResult(client, str(cfg_path), "skipped_not_installed")

    orig_text = cfg_path.read_text(encoding="utf-8") if cfg_path.is_file() else ""
    data: dict[str, Any] = json.loads(orig_text) if orig_text.strip() else {}

    if format_kind == "opencode":
        root_key = "mcp"
    elif format_kind == "vscode_servers":
        root_key = "servers"
    else:
        root_key = "mcpServers"
    section = data.setdefault(root_key, {})
    if not isinstance(section, dict):
        raise ValueError(f"Expected '{root_key}' in {cfg_path} to be a JSON object.")

    changed: list[str] = []
    for name, spec in servers.items():
        if format_kind == "opencode":
            desired: dict[str, Any] = {
                "type": "local",
                "command": [spec.command, *spec.args],
                "enabled": spec.enabled,
            }
            if spec.env:
                desired["environment"] = dict(spec.env)
        elif format_kind in ("claude_stdio", "vscode_servers"):
            desired = {
                "type": "stdio",
                "command": spec.command,
                "args": list(spec.args),
            }
            if spec.env:
                desired["env"] = dict(spec.env)
        else:
            desired = {
                "command": spec.command,
                "args": list(spec.args),
            }
            if spec.env:
                desired["env"] = dict(spec.env)

        if section.get(name) != desired:
            changed.append(name)
            section[name] = desired

    if not changed:
        return ConfigSyncResult(client, str(cfg_path), "up_to_date")

    new_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    json.loads(new_text)
    diff_text = _unified_diff(orig_text, new_text, str(cfg_path))
    if not apply:
        return ConfigSyncResult(client, str(cfg_path), "needs_update", tuple(changed), diff=diff_text)

    bpath = backup_file(cfg_path, backup_root=backup_root, run_tag=run_tag, client=client)
    atomic_write_text(cfg_path, new_text)
    return ConfigSyncResult(client, str(cfg_path), "updated", tuple(changed), diff=diff_text, backup_path=bpath)


def remove_codex_toml_servers(
    cfg_path: Path,
    server_names: tuple[str, ...],
    *,
    apply: bool,
    backup_root: Path,
    run_tag: str,
) -> ConfigSyncResult:
    """Safely remove specified MCP servers from Codex config.toml while preserving all other settings."""
    if not cfg_path.is_file():
        return ConfigSyncResult("codex", str(cfg_path), "skipped_not_installed")

    orig = cfg_path.read_text(encoding="utf-8")
    parsed_orig = tomllib.loads(orig) if orig.strip() else {}
    orig_mcps = parsed_orig.get("mcp_servers") or {}
    if not isinstance(orig_mcps, dict):
        return ConfigSyncResult("codex", str(cfg_path), "up_to_date")

    present = [name for name in server_names if name in orig_mcps]
    if not present:
        return ConfigSyncResult("codex", str(cfg_path), "up_to_date")

    cleaned = orig
    end_guard = re.escape(TOML_END)
    for name in present:
        cleaned = re.sub(
            rf"(?ms)^\[mcp_servers\.{re.escape(name)}(?:\.[^\]]+)?\]\n.*?(?=^\[|^{end_guard}|\Z)",
            "",
            cleaned,
        )
    # Remove managed block wrapper if no sections remain inside it
    cleaned = re.sub(
        rf"{re.escape(TOML_BEGIN)}\s*{end_guard}\n?",
        "",
        cleaned,
    )
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    new_text = (cleaned + "\n") if cleaned else ""

    reparsed = tomllib.loads(new_text) if new_text.strip() else {}
    new_mcps = reparsed.get("mcp_servers") or {}
    for name in present:
        if name in new_mcps:
            raise ValueError(f"Codex TOML removal validation failed: mcp_servers.{name} still present")
    for keep_name, keep_val in orig_mcps.items():
        if keep_name not in present and new_mcps.get(keep_name) != keep_val:
            raise ValueError(f"Codex TOML removal safety check failed: unmanaged server '{keep_name}' altered")

    diff_text = _unified_diff(orig, new_text, str(cfg_path))
    if not apply:
        return ConfigSyncResult("codex", str(cfg_path), "needs_update", tuple(present), diff=diff_text)

    bpath = backup_file(cfg_path, backup_root=backup_root, run_tag=run_tag, client="codex")
    atomic_write_text(cfg_path, new_text)
    return ConfigSyncResult("codex", str(cfg_path), "updated", tuple(present), diff=diff_text, backup_path=bpath)


def remove_json_client_servers(
    client: str,
    cfg_path: Path,
    server_names: tuple[str, ...],
    *,
    format_kind: str,
    apply: bool,
    backup_root: Path,
    run_tag: str,
) -> ConfigSyncResult:
    """Safely remove specified MCP servers from a JSON client config while keeping other entries intact."""
    if not cfg_path.is_file():
        return ConfigSyncResult(client, str(cfg_path), "skipped_not_installed")

    orig_text = cfg_path.read_text(encoding="utf-8")
    if not orig_text.strip():
        return ConfigSyncResult(client, str(cfg_path), "up_to_date")

    data: dict[str, Any] = json.loads(orig_text)
    if format_kind == "opencode":
        root_key = "mcp"
    elif format_kind == "vscode_servers":
        root_key = "servers"
    else:
        root_key = "mcpServers"

    section = data.get(root_key)
    if not isinstance(section, dict):
        return ConfigSyncResult(client, str(cfg_path), "up_to_date")

    present = [name for name in server_names if name in section]
    if not present:
        return ConfigSyncResult(client, str(cfg_path), "up_to_date")

    preserved_keys = {k for k in section if k not in present}
    for name in present:
        section.pop(name, None)

    new_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    reparsed = json.loads(new_text)
    new_section = reparsed.get(root_key) or {}
    if set(new_section.keys()) != preserved_keys:
        raise ValueError(f"JSON removal safety check failed for {cfg_path}")

    diff_text = _unified_diff(orig_text, new_text, str(cfg_path))
    if not apply:
        return ConfigSyncResult(client, str(cfg_path), "needs_update", tuple(present), diff=diff_text)

    bpath = backup_file(cfg_path, backup_root=backup_root, run_tag=run_tag, client=client)
    atomic_write_text(cfg_path, new_text)
    return ConfigSyncResult(client, str(cfg_path), "updated", tuple(present), diff=diff_text, backup_path=bpath)


def _resolve_vscode_mcp_path(home_dir: Path) -> Path:
    """Resolve VS Code user profile mcp.json across macOS, Linux, and portable ~/.vscode layouts."""
    macos_user = home_dir / "Library" / "Application Support" / "Code" / "User"
    if macos_user.is_dir():
        return macos_user / "mcp.json"
    linux_user = home_dir / ".config" / "Code" / "User"
    if linux_user.is_dir():
        return linux_user / "mcp.json"
    return home_dir / ".vscode" / "mcp.json"


def client_config_targets(home_dir: Path) -> dict[str, tuple[Path, str]]:
    """Map supported client identifiers to user-home (config_path, format_kind)."""
    return {
        "codex": (home_dir / ".codex" / "config.toml", "codex_toml"),
        "claude_code": (home_dir / ".claude.json", "claude_stdio"),
        "cursor": (home_dir / ".cursor" / "mcp.json", "standard"),
        "windsurf": (home_dir / ".codeium" / "windsurf" / "mcp_config.json", "standard"),
        "vscode": (_resolve_vscode_mcp_path(home_dir), "vscode_servers"),
        "gemini_cli": (home_dir / ".gemini" / "settings.json", "standard"),
        "opencode": (home_dir / ".config" / "opencode" / "opencode.json", "opencode"),
    }


def project_config_targets(project_dir: Path) -> dict[str, tuple[Path, str]]:
    """Map supported client identifiers to project-workspace (config_path, format_kind)."""
    return {
        "codex": (project_dir / ".codex" / "config.toml", "codex_toml"),
        "claude_code": (project_dir / ".mcp.json", "claude_stdio"),
        "cursor": (project_dir / ".cursor" / "mcp.json", "standard"),
        "windsurf": (project_dir / ".windsurf" / "mcp_config.json", "standard"),
        "vscode": (project_dir / ".vscode" / "mcp.json", "vscode_servers"),
        "gemini_cli": (project_dir / ".gemini" / "settings.json", "standard"),
        "opencode": (project_dir / "opencode.json", "opencode"),
    }
