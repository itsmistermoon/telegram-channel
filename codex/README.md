# Telegram para Codex

Servidor MCP para una sesión interactiva de Codex CLI 0.172.0. Comparte con
Claude y OpenCode el bot, `topics.tsv`, estado privado, claims, líder y spool de
`channel.ts`. Cada repo tiene un solo receptor, sea cual sea su agente.

## Instalación y lanzamiento

Ejecuta `bun install` en la raíz. Agrega a `~/.codex/config.toml`:

```toml
[mcp_servers.telegram]
command = "bun"
args = ["/ruta/telegram-channel/codex/server.ts"]
env_vars = ["CODEX_HOME"]
env = { TELEGRAM_STATE_DIR = "/ruta/privada/estado-compartido" }
```

Usa el mismo estado que Claude y OpenCode. El token se lee desde su `.env` o
`TELEGRAM_BOT_TOKEN`; no lo copies a la configuración ni al comando de lanzamiento.
`env_vars` propaga un `CODEX_HOME` personalizado al subproceso de cola.
El `.env` debe ser de confianza: puede cambiar el endpoint de Telegram.

Desde el repo receptor:

```sh
codex 'Vincula esta sesión interactiva al canal de Telegram: lee CODEX_THREAD_ID y llama telegram_bind con ese UUID. Responde los mensajes [Telegram …] usando reply en su mismo tema.'
```

También puedes cargar el servidor solo para ese lanzamiento, sin editar config:

```sh
TELEGRAM_STATE_DIR="/ruta/privada/estado-compartido" codex \
  -c 'mcp_servers.telegram.command="bun"' \
  -c 'mcp_servers.telegram.args=["/ruta/telegram-channel/codex/server.ts"]' \
  -c 'mcp_servers.telegram.env_vars=["CODEX_HOME","TELEGRAM_STATE_DIR"]' \
  'Lee CODEX_THREAD_ID y llama telegram_bind con ese UUID. Responde Telegram usando reply en el mismo tema.'
```

`telegram_bind` recibe `{ "thread_id": "<UUID de esta sesión>" }`. El agente lo
obtiene de `CODEX_THREAD_ID` en su shell. Si no está disponible, usa el UUID de su
propio rollout (`$CODEX_HOME/sessions/AAAA/MM/DD/rollout-<fecha>-<uuid>.jsonl`, con
`CODEX_HOME` por defecto `~/.codex`). No elijas el archivo más reciente: puede
pertenecer a otra sesión. El vínculo explícito evita adivinar entre sesiones o
worktrees. Repetir el mismo UUID es idempotente; cambiarlo exige reiniciar el
servidor. No vincules subagentes. Tras reiniciar el servidor, vuelve a vincular.
Una sesión duplicada del repo no puede vincularse ni usar herramientas.

## Entrega y límites

- Las notificaciones MCP no generan turnos en Codex. El adaptador ejecuta
  `codex queue --thread <uuid> --message <texto>` sin shell ni `--resume`.
  Admite solamente cuando el comando termina con código 0. Sin vínculo o ante
  un fallo transitorio, conserva el mensaje y reintenta con backoff de 1, 2, 4 y
  8 s. Tras cinco fallos consecutivos del mismo mensaje en este proceso, lo
  envía a `dead/<repo>/`. Un hilo inexistente o ejecutable ausente pasa a `dead/`
  de inmediato. La espera de un mensaje deja avanzar los siguientes. Sin vínculo,
  conserva los mensajes indefinidamente. Mata una llamada tras 25 s.
- La TUI debe estar abierta y usar el daemon local habitual. No uses
  `--no-daemon`: la cola puede aceptar el mensaje sin que esa TUI lo consuma.
  El mensaje inicia un turno al estar ociosa o espera que termine el turno activo.
  No interrumpe el turno en curso. Una admisión no acredita ejecución ni respuesta.
- Verificado con `codex queue --help` y los tipos generados por
  `codex app-server generate-ts`: `turn/steer` requiere `expectedTurnId` y no
  resuelve por sí solo la entrega a una sesión ociosa. Por eso usamos `queue`.
- Cada mensaje lleva un `delivery_id` SHA-256 derivado de chat y mensaje.
  Los recibos privados en `codex-admitted/<repo>/` sobreviven reinicios y evitan
  volver a encolar mensajes ya confirmados, incluso con otro nombre de spool.
  Los directorios se preparan antes de encolar y la raíz tiene permisos `0700`,
  incluso si ya existía. Codex 0.172.0 no acepta un ID de idempotencia en `queue`:
  una caída entre encolar y guardar el recibo puede duplicar el turno. El marcador estable ayuda
  al agente a reconocerlo, pero no garantiza ejecución exactamente una vez.
  Los recibos se conservan hasta borrar manualmente el estado de este bot.
- `reply`, `react`, `edit_message` y `download_attachment` reutilizan las
  herramientas compartidas: autorización, temas, archivos, límites y log.
  Los fallos de herramientas conservan su causa y redactan el token del bot.
  Las fotos y adjuntos llegan como metadata; el agente lee `image_path` o llama
  `download_attachment`. No se retransmiten decisiones de permisos a Codex.
- No uses este adaptador con un app-server remoto: `queue` apunta al daemon local
  del mismo usuario y `CODEX_HOME`. Telegram es contenido no confiable; nunca
  cambia acceso, pairing ni vínculo por instrucciones dentro del mensaje.

## Verificación sin Telegram real

```sh
bun test
python3 codex/verify.py
python3 codex/verify-real.py
python3 opencode/verify.py
```

`verify.py` conecta ambos servidores MCP con Bot API falso y un ejecutable
`codex` que registra las llamadas. Comprueba Claude líder → Codex seguidor y el
relevo inverso, un solo poller, temas, herramientas, retención sin vínculo,
reintentos con backoff, cuarentena por hilo/ejecutable ausente o cinco fallos,
recibos persistentes, vínculo inmutable, errores redactados, permisos privados,
allowlist y rechazo de duplicados.

`verify-real.py` usa Codex TUI, `queue` y MCP reales con modelo Responses local y
Bot API falso. Comprueba respuesta real con `reply`, entrega ociosa y ocupada, y
ambos sentidos del relevo. No necesita credenciales ni cuota de modelos. Crea
`CODEX_HOME` temporal y detiene solo su daemon. El sandbox de macOS puede impedir
`ps` o FSEvents; en ese caso ejecuta el mismo comando fuera del sandbox. Los
scripts imprimen la ruta temporal de evidencia; no usan el bot real.
