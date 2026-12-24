# Referencia inicial para ambas unidades y T3

Fecha: 2026-12-16. Destinatarios: unidad frontend, unidad backend e integrador T3. Este documento compartido es el canal de entrega; el contexto no proporciona identificadores de sus procesos para notificación directa. No se modificó código ni se inició la instancia real.

## Preservación y respaldo

El árbol ya contenía numerosos cambios staged, unstaged y archivos sin seguimiento. Se conservaron. Estado inicial y diff binario contra HEAD: `/tmp/eter-audit-92fwm3an/initial-status.txt` y `previous-changes.patch`. Copia del árbol de trabajo, incluidos archivos no versionados: `workspace/` en ese directorio.

Respaldo privado: `/tmp/eter-audit-92fwm3an/backup/`, directorio superior 0700, archivos copiados 0600, fuera del repositorio para evitar publicación accidental. Incluye el árbol accesible de ~/.config/eter-swarm, configuración OpenCode, tema Eter y configuración MCP. No publicar su contenido ni manifest.json. El respaldo es temporal, no una política durable de recuperación.

Se verificaron por SHA-256 3669 archivos sin sidecars. SQLite se copió mediante backup online y se comprobó integrity_check cuando fue accesible. Hay 28 errores OperationalError en bases de perfiles y una discrepancia posterior en una base del perfil 5. Los sidecars WAL/SHM copiados no constituyen un respaldo válido independiente. No se garantiza consistencia global entre archivos ni cobertura de enlaces simbólicos y servicios externos. Este respaldo es PARCIAL: no autoriza operaciones sobre datos reales. Toda comprobación afectada se restringió a una copia en /tmp con estado sintético. No detener procesos, migrar datos ni restaurar este respaldo automáticamente.

## Estructura y dependencias

Python >=3.11, FastAPI, Uvicorn standard, websockets, ddgs; pytest en grupo dev. uv.lock resuelve 30 paquetes. Entorno instalado Python 3.12.15. No hay compilación frontend empaquetada: JavaScript y CSS estáticos, módulos ES sin framework. Node no está disponible en PATH; Poppler, uv y OpenCode sí. Codex no se encontró en PATH (el servidor admite ruta de fallback; no se verificó autenticación).

Backend principal: server.py, db.py, hierarchy*.py, fairy*.py, *_ops.py, mcp_server.py. Presentación: static/index.html, app.js, styles.css, themes.css, odysseus.css, fairy-ops.{js,css}. Demo de estado: static/frontend/{index.js,state/,data/,contracts.js}, documentada como simulada, sin transporte real ni montaje automático.

## Persistencia y restricciones

~/.config/eter-swarm contiene config.json, swarm.db, fairy_memory.db, fairy-jobs.sqlite, otros SQLite Fairy, JSON/JSONL, perfiles con credenciales/sesiones, runs, uploads, library, proyectos y datos de entrenamiento. Aproximadamente 1.4 GB, incluyendo 1.1 GB de perfiles. Las tablas incluyen proyectos, ejecuciones, kanban, pipelines, orquestación, chat, conocimiento, inbox y documentos/chunks.

Otros recursos: ~/.local/share/opencode/opencode.db, ~/.config/eter/theme.json, ~/.gemini/config/mcp_config.json, ~/.codex/models_cache.json; ~/proyectos/fairy-mando, /home/eter/proyectos/fairy-tools, ~/proyectos/whatsapp-fairy y clave ~/.config/discord-fairy/swarm.key. Worktrees /tmp/eter-swarm-worktrees y reserva /tmp/whatsapp-recetas-busy.lock. No se respaldaron integralmente esos servicios externos.

Importar server crea configuración/directorios/SQLite. Su lifespan toma swarm.server.lock, recupera ejecuciones y orquestación, inicia Fairy y consulta autenticación/uso de proveedores. Evitar importación o Uvicorn contra HOME real. tests/conftest.py y tests/_isolation.py aíslan HOME/XDG y rutas absolutas antes de importar; las pruebas se ejecutaron en copia temporal. Ninguna prueba real de envío, login, dispatch, generación o webhook está autorizada por este diagnóstico.

## Reparto de archivos

Frontend exclusivo: nuevos componentes/vistas y estilos bajo static/, excluidos los archivos de integración compartidos listados abajo. Backend exclusivo: implementación interna de db.py, hierarchy.py, hierarchy_provider.py, fairy*.py, *_ops.py y pruebas backend, sin alterar contratos públicos unilateralmente.

Reservados a T3: server.py (rutas, modelos HTTP, publicación WebSocket y montaje), static/index.html y static/app.js (arranque e integración), static/frontend/index.js y contracts.js, hierarchy_contracts.py, pyproject.toml, uv.lock, .gitignore y documentación común. T3 coordina cualquier otro archivo que ambas unidades necesiten. Esta es una reserva operativa propuesta para esta misión, no un bloqueo técnico del filesystem. No tocar cambios previos ajenos.

## Contratos para integración

HTTP local 127.0.0.1:7700. GET /api/state devuelve snapshot, incluida orchestration. POST /api/chat usa modelo estricto: project_id, message (1..100000), action=message|approve, plan_id, revision>=1, allow_write=false, images máximo 8. Aprobación: enviar proyecto/plan/revisión vigentes, action=approve y message=Apruebo, confirmando permiso visible. Las imágenes deben cargarse por /api/uploads y corresponder a rutas válidas del directorio de uploads. Cancelación POST /api/orchestration/cancel con project_id. Lectura completa GET /api/chat/{message_id}/content?project_id=...; 409 si cambió proyecto, 404 si falta mensaje. Rutas antiguas de dispatch/pipelines devuelven 409.

WebSocket /ws entrega primero {type:state,state:...}; eventos incluyen {type:agent_progress,project_id,event}, slot_update y slot_event. Evento de agente contiene agent_id, role, state, current_task y log_snippet. Cola de 64 mensajes por cliente; consumidor lento recibe cierre 1013. Reconexión debe obtener snapshot y reconciliar proyecto/plan/revisión antes de habilitar mutaciones. No convertir confirmaciones de demo en confirmaciones del servidor.

Estados del motor: IDLE, PLANNING, DEBATING, WAITING_APPROVAL, EXECUTING, COMPLETED. Tareas reales: pending, working, done, blocked, error; resultados Worker: DONE|BLOCKED|ERROR con summary, output y error_detail. El frontend debe normalizarlos conservando el valor original y fallback unknown. Plan estricto: plan_id, objective, tasks (1..32), cada tarea con task_id, role, instruction, dependencies, status=pending, output=null; DAG sin ciclos ni IDs/dependencias duplicados o desconocidos. La vista pública omite resultados completos. La demo usa camelCase y claves planId/revision/id: requiere adaptador explícito, no es contrato HTTP existente.

## Integraciones y verificaciones sin efectos externos

- Codex: CLI, perfiles autenticados, modelos/cuota y sandbox; verificar construcción de comandos/parser con mocks. No ejecutar login ni misiones.
- Ollama: OLLAMA_HOST o 127.0.0.1:11434, modelos locales y Modelfile.fairy; verificar parsers y fixtures. No consultar/iniciar modelos reales.
- OpenCode Go: CLI, autenticación y base de uso SQLite; verificar comandos/eventos con mocks. No consumir cuota.
- MCP: JSON-RPC stdio, puente HTTP a 127.0.0.1:7700; handshake/tools-list probado sin ejecutar herramientas mutantes.
- Web: ddgs, HTTP y Wikipedia; usar respuestas sintéticas, sin consultas externas.
- PDF: pdfinfo/pdftotext y SQLite FTS5; pruebas sobre documentos temporales, sin importar biblioteca personal.
- Git: CLI y worktrees; pruebas en repositorios temporales. No aplicar/limpiar worktrees reales.
- Preview: HTTP local, prueba usa 8105; no iniciar vistas previas personales.
- Fairy/Discord/WhatsApp/notificaciones: procesos/rutas/claves locales; sólo inspección de código y mocks. Las rutas antiguas de despacho están desactivadas.

## Línea base obtenida

- Sintaxis Python: PASS, compile() de 47 archivos sin importarlos.
- Dependencias: PASS, uv lock --check --offline en copia con UV_CACHE_DIR privado. Primer intento con caché predeterminada falló por filesystem de sólo lectura; restricción ambiental, no defecto del lock.
- git diff --check: PASS en árbol original antes del informe.
- Suite focal: PASS, 67 pruebas en 2.33 s: hierarchy, hierarchy_provider, dispatch_safety, recovery, worktree_safety, quota_resets. Todo en copia y estado temporal.
- Suite completa: llegó al menos a 126 pruebas sin fallo mostrado; no completó y se interrumpió (130) por bloqueo prolongado. Se había bloqueado socket.connect excepto preview sintético 8105. No declarar suite completa verde ni atribuir el bloqueo a un defecto de producto sin aislarlo.
- Arranque: importación, lifespan y /api/state PASS en estado sintético (69 rutas), sustituyendo autenticación, Fairy, lectura de cuota/uso y asyncio.to_thread por stubs síncronos. No equivale a arranque real de Uvicorn ni conectividad de proveedores. Primer intento con to_thread quedó bloqueado y se interrumpió. Un stub de uso incompleto produjo KeyError totals; fallo del arnés, corregido en el segundo smoke.
- JavaScript y tests de estado: NO EJECUTADOS, falta Node. Ejecutar node --check static/app.js y node --experimental-default-type=module static/frontend/tests/state.test.mjs en entorno adecuado.

No se identificó un fallo funcional preexistente demostrado por las 67 pruebas. Limitaciones preexistentes verificadas: frontend demo sin transporte productivo, importación con efectos de persistencia, ausencia de Node y respaldo global no garantizable. Las otras comprobaciones pendientes deben mantener aislamiento y no usar credenciales/datos personales.
