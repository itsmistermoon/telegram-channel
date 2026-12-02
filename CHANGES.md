# Changes from claude-plugins-official/telegram 0.0.7

Upstream request: https://github.com/anthropics/claude-plugins-official/issues/836

- **Topics in and out.** Inbound messages carry `message_thread_id`, `topic` (topic name), and `quoted` (text of the message being replied to). `reply` takes `message_thread_id`; text and files stay in that topic. The server instructions tell the session to reply in-topic.
- **Routing by repo.** Every session started with the channel claims its repo key: the basename of the main git repo of its project dir (worktrees count as their repo). One session, the leader, polls the bot and routes each message by topic name: to a live session with that key, else to the current leader, unless `TELEGRAM_HOME_KEY` selects a fixed home repo key. Other sessions read their spool under `$TELEGRAM_STATE_DIR/spool/<key>/`. When the leader exits, another session takes over within 5 s. The leader (or configured home session) also drains General and spools of keys with no live session.
- **Shared topic registry.** `TELEGRAM_TOPICS_FILE` (default `$TELEGRAM_STATE_DIR/topics.tsv`, lines `name<TAB>thread_id`) maps topic ids to names; a notifier script can write it when it creates a topic.
- **Permission replies** (text or buttons) are broadcast to every live session; each ignores request ids it does not own.
- **Duplicate sessions.** Only the first session for a repo key claims and receives that key; later sessions get a warning in stderr and MCP instructions, then keep watching. After the owner exits or its heartbeat expires (over 30 s), one waiting session claims the key exclusively and drains its spool. OpenCode and Codex still require an explicit bind, which duplicates can save while waiting and use automatically after takeover. Waiting sessions keep their repo routable during the handoff. A former owner checks its lease before each admission and stops receiving when ownership changes. Duplicate sessions cannot use outbound tools. Stderr announces the takeover. Restart all bot sessions when updating this behavior.
- **Local history.** Accepted messages, sends and edits are recorded in daily local-time logs, with credential redaction. Claims identify the session with an active channel to Claude hooks.

## Shared channel with OpenCode

- `channel.ts` contains the shared transport and protocol; `server.ts` keeps
  Claude's MCP entry point and `opencode/index.ts` adapts delivery to `steer`.
- `/telegram-bind` explicitly binds one root session per repo. `reply` uses
  Claude's same Bot API, authorization, topics, and files.
- The spool acknowledges after admission and serializes concurrent reads.
  OpenCode uses stable IDs to avoid repeating turns on retries.
- Initial leader election uses exclusive creation and distinguishes locations
  within the same process. Process detection uses `kill(pid, 0)`, without `ps`.
- `TELEGRAM_API_ROOT` and `options.apiRoot` enable tests with a fake Bot API.
- Pending: OpenCode permission buttons, incoming attachments, and launcher
  integration. See `opencode/README.md` for limits and a reproducible test.

## Admission and shared state fixes

- Leader, owner, and claim heartbeats run every 5 s; records without a heartbeat
  for over 30 s stop counting as alive even if the PID exists. Restart all bot
  sessions when updating: older processes do not renew these records.
- Admission times out after 30 s: a failure neither blocks subsequent files nor
  triggers parallel calls for the same pending file. Unsupported OpenCode
  attachments move to `dead/<repo>/` with a single notice. Unbound text messages
  are retained; repeated errors are reported at most every 30 s.
- Claude changes from **at most once** to **at least once** for spool messages:
  a crash between notification and deletion can redeliver the message.
  OpenCode deduplicates admissions using stable IDs; Claude does not deduplicate
  turn execution. Exactly-once execution is not promised for Claude.
- Downloads use the configured API root and errors redact the token.
- The integration removes all inherited `TELEGRAM_*` variables, keeps state and
  topics inside the scratch directory, and aborts if any path escapes it.

## Shared channel with Codex

- `codex/server.ts` exposes the shared tools and `telegram_bind` to explicitly
  bind an interactive session UUID per repo.
- Messages are admitted when `codex queue` exits with code 0. Unbound messages
  and failures stay in the spool; busy sessions receive them after their turn
  ends. Shares leader election and handoff with Claude and OpenCode without
  changing their routes.
- Stable IDs and persistent receipts prevent requeuing acknowledged messages.
  The CLI has no idempotency key: a crash between queuing and saving the receipt
  can duplicate a turn. Exactly-once execution is not guaranteed.
- Fake Bot API integrations: mock queue executable and real Codex TUI with a
  local provider, idle/busy delivery, and handoff in both directions.
- Requires a local daemon and binding after restart. No Codex permission relay
  or `fleet cm` integration. See `codex/README.md`.

- Codex failures caused by a missing thread or executable move to `dead/`
  immediately. Transient failures retry with 1, 2, 4, and 8 s backoff; the fifth
  consecutive failure for a message in the process also moves it to `dead/`.
  Backoff lets other messages proceed, and missing bindings retain the spool.
- Codex binding is immutable until restart; repeating the UUID is valid.
  Directories are prepared before queuing, the receipt root is protected with
  `0700`, and MCP errors preserve their cause while redacting the token.

## Bind receipts

OpenCode `/telegram-bind` and Codex `telegram_bind` atomically write `<stateDir>/bindings/<key>.json` (0600; directory 0700) after accepting the binding, including while duplicate. Fields: `adapter`, `sessionID`, `directory`, `key`, `boundAt` (UTC ISO timestamp). One file per repo key; each bind replaces it. It contains no Telegram messages, chat IDs or credentials. This confirms bind execution only, not claim ownership or message delivery. Consumers must match the adapter, session ID and directory, and require a timestamp newer than their launch to reject stale receipts.
