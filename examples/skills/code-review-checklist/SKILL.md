---
name: code-review-checklist
description: Structured security, edge-case, and regression review checklist for pull requests.
---

# Code Review Checklist

1. Verify input validation, path boundaries, and authentication checks.
2. Confirm error handling preserves diagnostics without leaking secrets.
3. Ensure unit tests cover happy paths and boundary conditions.
