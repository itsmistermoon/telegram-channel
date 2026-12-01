# Telegram for OpenCode

V2 server plugin, tested with OpenCode 2.4.1. Shares `channel.ts` with Claude:
access, per-repo claims, a single leader, handoff, spool, topics, `reply`, and log.
The adapter uses in-memory MCP to reuse the `reply` tool; it does not start
another process or polling protocol.

## Local installation

From the repo root, run `bun install` and then `bun install --cwd opencode`.
Add the plugin's absolute directory to the OpenCode configuration:

```json
{
  "plugins": [{
    "package": "/path/telegram-channel/opencode",
    "options": {"stateDir": "/private/path/to/shared-state"}
  }]
}
```

Claude and OpenCode must use the same state directory, bot, and `topics.tsv`.
The token is read from `<stateDir>/.env` or `TELEGRAM_BOT_TOKEN`; it is not added
to the OpenCode configuration.

In the root session that will receive messages, run `/telegram-bind`. The command
can rebind another root session in the same repo. An unbound session retains its
messages in the spool. Duplicate repo sessions can save a binding while waiting for the owner to exit or its lease to expire. The binding applies when the duplicate claims the repo; until then it neither receives messages nor replies.
Worktrees share their main repo's key through `git-common-dir`.

Admitted messages arrive with `delivery: "steer"`. `reply` keeps Claude's
parameters: `chat_id`, `text`, `message_thread_id`, `reply_to`, `files`.
Only the bound session can use this tool. Access rules, text splitting, file
limits, and private state protection remain in place.

Leader, owner, and claim records renew their heartbeat every 5 s. An existing PID
without a heartbeat for over 30 s stops counting as alive. When updating, restart
all bot sessions: older versions do not renew these records.

The spool is deleted after message admission. An OpenCode ID derived from the
chat and message prevents repeating a turn if admission is retried after a
crash. Claude's MCP transport acknowledges sending the notification, not turn
execution. Claude changes from **at most once** to **at least once**: a crash
between notification and deletion can redeliver the message. Claude has no
execution deduplication.

Admission times out after 30 s and the queue proceeds with subsequent messages.
If the call is still pending, it is not retried in parallel; late admission
acknowledges the original file. An admission already being processed by the API
cannot be canceled. Transient failures retain the file; unsupported OpenCode
attachments move to `dead/<repo>/` with a single notice. Unbound text messages
are retained indefinitely: binding late is valid and does not justify losing
messages. A repeated error is reported at most once every 30 s.

## Verification without real Telegram

```sh
bun test
python3 opencode/verify.py
```

The integration starts a Claude MCP server with a mock client, real OpenCode,
a fake Bot API, and a local model provider. It uses temporary repos and XDG
configuration, a fake token, and no production credentials. Checks routing in
both directions, handoff, rejected senders, in-topic replies, files, unbound
retention, retries, `steer` while busy, and multiple locations in one process.
Prints the temporary evidence and log paths. Includes heartbeats, quarantine,
and redacted download errors. Does not require `ps`.

`TELEGRAM_API_ROOT` (Claude) and `options.apiRoot` (OpenCode) allow targeting the
fake Bot API. Omit them in production to use Telegram's endpoint.
`TELEGRAM_API_ROOT` can also come from `.env`: this file must be trusted because
it controls which server receives the credential.

## Pending

- OpenCode permissions through Telegram buttons.
- Incoming OpenCode attachments: kept in `dead/` for manual review without
  blocking subsequent messages. Claude retains its support.
- Launcher integration.
