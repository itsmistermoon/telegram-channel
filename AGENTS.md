# telegram-channel

Telegram channel for Claude Code (MCP channel server), OpenCode (V2 server plugin) and Codex CLI (MCP server plus `codex queue`). Public repo: no tokens, real chat or group IDs, or personal paths.

- `channel.ts`: shared transport (access, claims, leader, spool, topics, log). `server.ts`: Claude entry point. `opencode/`: OpenCode adapter. `codex/`: Codex adapter.
- Tests: the commands under "Development" in `README.md`. Run them before every push (no CI); they use a fake Bot API, so the real bot and `getUpdates` stay out of tests. `codex/verify-real.py` needs a real Codex CLI.
- Differences from the official plugin and routing reference: `CHANGES.md`.
- After changing a heartbeat, claim, or leader behavior, restart all bot sessions.
