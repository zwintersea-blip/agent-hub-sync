# agent-hub-sync（中文文档）

[English](README.md) | [简体中文](README.zh-CN.md)

面向多 AI 编程智能体开发者的**单一真相源（Single Source of Truth）配置与技能同步工具**。只需维护一份 `agentsync.toml`、`skills/` 目录与 `AGENTS.md`，即可安全、幂等地同步到：

- **OpenAI Codex CLI**（`~/.codex/config.toml`、`~/.agents/skills`、`~/.codex/AGENTS.md`）
- **Claude Code**（`~/.claude.json`、`~/.claude/skills`、`~/.claude/CLAUDE.md`）
- **Cursor**（`~/.cursor/mcp.json`、`~/.cursor/skills`）
- **Windsurf**（`~/.codeium/windsurf/mcp_config.json`、`~/.codeium/windsurf/skills`）
- **VS Code GitHub Copilot**（`Code/User/mcp.json` 或 `~/.vscode/mcp.json`，自动转换为 `"servers"` 协议结构）
- **Gemini CLI**（`~/.gemini/settings.json`、`~/.gemini/skills`）
- **OpenCode**（`~/.config/opencode/opencode.json`、`~/.agents/skills`）

---

## 核心特性

- **零第三方运行时依赖**：纯 Python 3.11+ 标准库实现（`tomllib`、`difflib`、原子文件替换）。
- **天然脱敏与跨机器可移植**：支持 `${HOME}`、`${MANIFEST_DIR}`、`${ENV:VAR}` 变量展开，配置文件可直接纳入公开 Dotfiles 仓库而不泄露本机路径或密钥。
- **非破坏式增量合并**：仅管理清单中声明的 MCP 服务与同名 Skill 软链接，绝不覆盖各客户端原有的第三方配置。
- **先校验后落盘 + 一键回滚**：写入 Codex `config.toml` 前强制通过 `tomllib.loads` 完整语法校验；每次变更自动生成快照，支持 `agentsync rollback <run_tag>` 秒级回滚。

---

## 快速上手

```bash
git clone https://github.com/zwintersea-blip/agent-hub-sync.git
cd agent-hub-sync
python3 -m pip install -e .

# 1. 初始化全新示例配置，或从本机现有客户端一键反向导入并自动脱敏
agentsync init --dir ./my-agent-config
# 或反向扫描现有 Codex / Claude Code / Cursor / VS Code 配置（自动替换 ${HOME} 与 ${ENV:VAR} 密钥占位符）：
agentsync import --output ./my-agent-config/agentsync.toml

# 2. 环境健康体检、只读漂移检测与差异预览
agentsync doctor --manifest ./my-agent-config/agentsync.toml
agentsync check  --manifest ./my-agent-config/agentsync.toml
agentsync diff   --manifest ./my-agent-config/agentsync.toml

# 3. 原子执行同步（全局用户目录 或 指定项目工作区）
agentsync apply --manifest ./my-agent-config/agentsync.toml
agentsync apply --manifest ./my-agent-config/agentsync.toml --project-dir ./my-monorepo

# 4. 安全下线退役的旧 MCP 服务、查看备份快照并按需一键回滚
agentsync remove legacy-mcp-server --dry-run
agentsync remove legacy-mcp-server
agentsync list-backups
```

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```

## 开源协议

[MIT License](LICENSE)
