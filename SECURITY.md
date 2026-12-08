# Security Policy

## Scope & Best Practices

- Never store plaintext API keys or tokens directly inside `agentsync.toml`. Always reference environment variables using `${ENV:YOUR_TOKEN_NAME}`.
- Backups written under `backup_dir` may mirror local agent configurations; keep `backup_dir` outside public Git repositories.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories on this repository rather than opening a public issue.
