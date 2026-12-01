# telegram-channel

Canal de Telegram para Claude Code (servidor MCP con canal) y OpenCode (plugin de servidor V2). Repo público: nada de tokens, IDs reales de chat o grupo, ni rutas personales.

- `channel.ts`: transporte compartido (acceso, claims, líder, spool, temas, log). `server.ts`: entrada de Claude. `opencode/`: adaptador de OpenCode.
- Pruebas: `bun test` y `python3 opencode/verify.py`. Nunca uses el bot real ni `getUpdates` contra Telegram en pruebas.
- Sin CI: corre ambas antes de cada push. Diferencias con el plugin oficial: `CHANGES.md`.
- Al publicar un cambio en latidos, claims o líder, todas las sesiones del bot deben reiniciarse.
