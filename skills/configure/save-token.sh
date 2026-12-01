#!/bin/bash
# save-token.sh: saves the Telegram bot token without passing it through chat.
# Run it in your own terminal: reads the hidden token and writes it to <state-dir>/.env with permissions 600.
set -euo pipefail
dir="${TELEGRAM_STATE_DIR:-${CLAUDE_CONFIG_DIR:-$HOME/.claude}/channels/telegram}"
mkdir -p "$dir"
read -rsp "BotFather token (hidden): " token; echo
[[ "$token" =~ ^[0-9]+:[A-Za-z0-9_-]{30,}$ ]] || { echo "save-token: does not look like a BotFather token; nothing saved" >&2; exit 1; }
env="$dir/.env"; tmp="$env.tmp"
umask 077
{ [[ -f "$env" ]] && grep -v '^TELEGRAM_BOT_TOKEN=' "$env" || true; printf 'TELEGRAM_BOT_TOKEN=%s\n' "$token"; } > "$tmp"
mv "$tmp" "$env"; chmod 600 "$env"; unset token
echo "save-token: token saved to $env (600). Restart the session or run /reload-plugins."
