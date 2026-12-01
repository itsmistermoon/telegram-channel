# telegram-channel

Telegram channel for Claude Code (MCP channel server) and OpenCode (V2 server plugin). Public repo: no tokens, real chat or group IDs, or personal paths.

- `channel.ts`: shared transport (access, claims, leader, spool, topics, log). `server.ts`: Claude entry point. `opencode/`: OpenCode adapter.
- Tests: `bun test` and `python3 opencode/verify.py`. Never use the real bot or call Telegram `getUpdates` in tests.
- No CI: run both before every push. Differences from the official plugin: `CHANGES.md`.
- When publishing a heartbeat, claim, or leader change, restart all bot sessions.
