# Changes from claude-plugins-official/telegram 0.0.7

Upstream request: https://github.com/anthropics/claude-plugins-official/issues/836

- **Topics in and out.** Inbound messages carry `message_thread_id`, `topic` (topic name), and `quoted` (text of the message being replied to). `reply` takes `message_thread_id`; text and files stay in that topic. The server instructions tell the session to reply in-topic.
- **Routing by repo.** Every session started with the channel claims its repo key: the basename of the main git repo of its project dir (worktrees count as their repo). One session, the leader, polls the bot and routes each message by topic name: to a live session with that key, else to the current leader, unless `TELEGRAM_HOME_KEY` selects a fixed home repo key. Other sessions read their spool under `$TELEGRAM_STATE_DIR/spool/<key>/`. When the leader exits, another session takes over within 5 s. The leader (or configured home session) also drains General and spools of keys with no live session.
- **Shared topic registry.** `TELEGRAM_TOPICS_FILE` (default `$TELEGRAM_STATE_DIR/topics.tsv`, lines `name<TAB>thread_id`) maps topic ids to names; a notifier script can write it when it creates a topic.
- **Permission replies** (text or buttons) are broadcast to every live session; each ignores request ids it does not own.
- **Duplicate sessions.** Only the first session for a repo key claims and receives that key; later sessions get a warning in stderr and MCP instructions.
- **Local history.** Accepted messages, sends and edits are recorded in daily local-time logs, with credential redaction. Claims identify the session with an active channel to Claude hooks.

## Canal compartido con OpenCode

- `channel.ts` reúne el transporte y protocolo compartidos; `server.ts` conserva
  la entrada MCP de Claude y `opencode/index.ts` adapta la entrega a `steer`.
- `/telegram-bind` vincula explícitamente una sesión raíz por repo. `reply` usa
  el mismo Bot API, autorización, temas y archivos de Claude.
- El spool confirma después de la admisión y serializa lecturas simultáneas.
  OpenCode usa IDs estables para no repetir turnos al reintentar.
- La elección inicial del líder usa creación exclusiva y distingue ubicaciones
  dentro del mismo proceso. La detección de procesos usa `kill(pid, 0)`, sin `ps`.
- `TELEGRAM_API_ROOT` y `options.apiRoot` habilitan pruebas con Bot API falso.
- Pendientes: permisos de OpenCode por botones, adjuntos entrantes e integración
  con un launcher. Ver `opencode/README.md` para límites y prueba reproducible.

## Correcciones de admisión y estado compartido

- Latido cada 5 s en líder, dueño y claim; los registros con más de 30 s sin
  latido dejan de estar vivos aunque el PID exista. Reiniciar todas las sesiones
  del bot al actualizar: los procesos anteriores no renuevan estos registros.
- Admisión con timeout de 30 s: un fallo no bloquea los archivos siguientes, ni
  provoca llamadas paralelas para el mismo archivo pendiente. Los adjuntos no
  admisibles de OpenCode pasan a `dead/<repo>/` con un solo aviso. Los textos sin
  vínculo se conservan; los errores repetidos se informan como máximo cada 30 s.
- Claude cambia de **a lo más una vez** a **al menos una vez** para mensajes del
  spool: una caída entre notificación y borrado puede reentregar el mensaje.
  OpenCode deduplica admisiones mediante IDs estables; Claude no deduplica la
  ejecución del turno. No se promete ejecución exactamente una vez en Claude.
- Las descargas usan el API root configurado y los errores redactan el token.
- La integración elimina todas las variables `TELEGRAM_*` heredadas, fija estado
  y temas dentro del scratch y aborta si alguna ruta escapa de él.

## Canal compartido con Codex

- `codex/server.ts` expone las herramientas compartidas y `telegram_bind` para
  vincular explícitamente el UUID de una sesión interactiva por repo.
- Los mensajes se admiten con `codex queue` al terminar con código 0. Sin vínculo
  o ante fallos quedan en spool; las sesiones ocupadas los reciben al terminar
  su turno. Comparte líder y relevo con Claude y OpenCode, sin cambiar sus rutas.
- IDs estables y recibos persistentes evitan reencolar mensajes confirmados.
  El CLI no ofrece clave de idempotencia: una caída entre encolar y guardar el
  recibo puede duplicar un turno. No hay garantía de ejecución exactamente una vez.
- Integraciones con Bot API falso: ejecutable de cola simulado y Codex TUI real
  con proveedor local, entrega ociosa/ocupada y relevo en ambos sentidos.
- Requiere daemon local y vínculo tras reiniciar. Sin relay de permisos de Codex
  ni integración con `fleet cm`. Ver `codex/README.md`.

- Los fallos de Codex por hilo inexistente o ejecutable ausente pasan a `dead/`
  de inmediato. Los transitorios reintentan con backoff de 1, 2, 4 y 8 s; el
  quinto fallo consecutivo del mensaje en el proceso también pasa a `dead/`.
  El backoff deja avanzar otros mensajes y la falta de vínculo conserva el spool.
- El vínculo de Codex es inmutable hasta reiniciar; repetir el UUID es válido.
  Se preparan los directorios antes de encolar, se protege la raíz de recibos
  con `0700` y los errores MCP conservan su causa con redacción del token.
