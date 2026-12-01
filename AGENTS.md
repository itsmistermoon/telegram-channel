# telegram-channel

Telegram channel for Claude Code (MCP channel server), OpenCode (V2 server plugin) and Codex CLI (MCP server plus `codex queue`). Public repo: no tokens, real chat or group IDs, or personal paths.

- `channel.ts`: shared transport (access, claims, leader, spool, topics, log). `server.ts`: Claude entry point. `opencode/`: OpenCode adapter. `codex/`: Codex adapter.
- Tests: `bun test`, `python3 opencode/verify.py` and `python3 codex/verify.py` (`codex/verify-real.py` needs a real Codex CLI). Never use the real bot or call Telegram `getUpdates` in tests.
- No CI: run them before every push. Differences from the official plugin: `CHANGES.md`.
- When publishing a heartbeat, claim, or leader change, restart all bot sessions.
