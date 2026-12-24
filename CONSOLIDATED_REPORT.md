# Revisión consolidada de .eter Swarm — 2026-12-16

Trabajo realizado por una sola unidad, sin delegación. Se conservaron el índice, las modificaciones previas, los archivos no versionados y la estética existente. No hubo migraciones, arranque del servidor real, acceso a proveedores reales ni modificación de configuración protegida. El conjunto completo de la solicitud sigue pendiente de validación visual y de transporte en un anfitrión adecuado.

## Inventario y trazabilidad

La solicitud vigente es la instrucción del usuario de ejecutar inspección, respaldo, corrección y regresión sin efectos externos. Las evidencias previas son `AUDIT_HANDOFF.md`, `BASELINE_REPORT.md`, `BACKEND_T3_HANDOFF.md`, README, los tests existentes y el historial Git. Se revisaron los cinco commits recientes: cuotas/modelos (`444b5d8`), OpenCode (`eec0673`), Fairy/PDF (`358e34f`) y estética (`0727729`, `d4725e5`). No se consultó un rastreador externo de incidencias: no se proporcionó ninguno.

| Pendiente / evidencia original | Criterio verificable | Acción y archivos | Resultado / límite |
| --- | --- | --- | --- |
| Evitar publicación de respaldos privados: `.recovery/` aparecía en `git status`; AUDIT_HANDOFF advierte de credenciales | Git debe ignorar el árbol privado | Añadida `.recovery/` a `.gitignore` | `git check-ignore .recovery/unit03-20261216T064404/manifest.json` devuelve la ruta. No se encontraron archivos de ese árbol en el índice; no elimina copias ya existentes |
| Respaldo restaurable: solicitud etapa 2; informes anteriores registran cobertura parcial y discrepancias | Copiar archivos afectados antes de editar; hashes y ensayo aislado; WAL confirmado recuperable, integridad y configuración conservadas | Respaldo nuevo del código; nuevos `tools/recovery_snapshot.py`, `tests/test_recovery_snapshot.py`, `RECOVERY.md` | 81 archivos iniciales copiados/restaurados y hashes coincidentes. Cuatro tests nuevos pasan, incluida base WAL abierta durante el respaldo, registro Unicode, versión SQLite, JSON, corrupción y rechazo de sidecars |
| Lecturas coherentes de snapshots: BACKEND_T3_HANDOFF, transacciones SELECT ausentes | Dos lecturas conservan revisión aunque otro escritor confirme entre ellas | Conservado `db.connection_scope` y su prueba existente en `tests/test_backend_persistence.py` | Prueba pasa; no se atribuye esta corrección previa a esta intervención |
| Plan recuperado cíclico: BACKEND_T3_HANDOFF | Rechazo sin lanzar Workers ni bloquear el event loop | Conservadas validación y defensa de progreso en `hierarchy.py`; `test_inconsistent_dependencies_fail_without_busy_loop` | Pasa |
| Planificación, aprobación y ejecución: README, contrato HTTP del handoff | Versiones obsoletas rechazadas; revisión y aprobación válidas; dependencia fallida bloquea sólo descendientes; cancelación/reinicio sin replay | Conservados `hierarchy*.py`, `server.py`; suites hierarchy, provider, dispatch_safety, recovery | Pasan con proveedores simulados y procesos sintéticos en directorios temporales. No equivalen a transporte HTTP/WS ni CLI autenticado real |
| Persistencia y conversaciones: README y `tests/test_project_chat.py` | Reapertura y reinicio de proceso conservan chat; aislamiento entre proyectos; rollback atómico | Conservados `db.py`, `server.py`, pruebas backend_persistence/project_chat/recovery | Pasan, incluido `test_chat_persists_across_process_restart` |
| Fairy y memoria/PDF: commit `358e34f`, suites fairy | Recuperación sin replay, exclusividad, límites, memoria y búsqueda PDF sobre datos sintéticos | Conservados módulos Fairy y sus pruebas existentes | Pasan. Discord/WhatsApp/modelos personales no ejecutados |
| Perfiles, modelos y cuotas: commits `444b5d8`, `eec0673` | Parseo, reservas, selección y reinicio de ventana de cuota con fixtures | Conservados adaptadores y tests quota_resets, dispatch_safety, phase4 | Pasan; no acredita disponibilidad o autenticación real de los proveedores |
| Integración, MCP y Git: AUDIT_HANDOFF y suites phase1/2/4/worktree_safety | Handshake MCP sin mutaciones; conflictos y limpieza respetan trabajo previo | Conservados adaptadores y pruebas | Pasan en repositorios/datos temporales |
| Preview: fallo previo reproducible en BASELINE_REPORT | Servir HTML por HTTP local y detener proceso | Ejecutada la prueba existente sin ocultar el fallo | FALLA al iniciar el servidor. Crear un socket mínimo también devuelve `PermissionError errno 1`; no se modifica Preview para sortear permisos |
| Navegación, renderizado, sincronización y ajustes: handoff/frontend README | Sintaxis JS, pruebas de estado y recorrido visual; reconexión reconciliada antes de mutar; conservar Sekai | Inspeccionados controles de aprobación, envío, WebSocket y README de frontend; conservados `static/*` | Sin defecto nuevo reproducido. Node no está disponible; pruebas JS, navegador, responsive y accesibilidad pendientes |
| Integración de la demo frontend: `static/frontend/README.md` | Cualquier montaje requiere adaptador de contratos y confirmación del servidor | Se preserva demo explícitamente simulada y no montada | Ambigüedad: no existe solicitud concreta que defina reemplazar la interfaz actual por esa demo. No se inventa ese alcance |

## Respaldo de esta intervención

Antes de editar `.gitignore` se creó `/tmp/eter-final-backup-o4n4f6gt/`: `snapshot/`, `restore/`, `manifest.json`, `initial.patch`. Se copiaron 81 archivos regulares versionados/no ignorados del proyecto, conservando los cambios existentes; se excluyeron respaldos previos, enlaces y directorios protegidos. SHA-256 de original, copia y restauración coincidió para cada archivo. La comprobación de sintaxis de los originales también valida el contenido restaurado idéntico. Este respaldo corresponde al código afectado, no a todos los datos personales.

No se alteró persistencia de producción, por lo que no se generó una nueva copia global de sus bases/perfiles. Sus respaldos antiguos siguen siendo parciales. El ensayo nuevo de SQLite usa exclusivamente datos sintéticos con WAL abierto, no reclama cobertura de producción. El procedimiento de recuperación está en RECOVERY.md y debe cumplirse antes de futuras migraciones.

## Validación

- Línea base antes de editar: `timeout 50s .venv/bin/python tools/run_baseline.py --poll-selector -q -k 'not test_preview_manager_start_serve_and_stop'`: **259 passed, 1 deselected**, 6.22 s.
- Suite completa después de añadir las verificaciones: **263 passed, 1 failed**, 5.83 s. Fallo: `tests/test_phase3.py::test_preview_manager_start_serve_and_stop`, proceso Preview termina con exit 1. Socket mínimo: `PermissionError: [Errno 1] Operation not permitted`.
- Repetición final excluyendo explícitamente sólo Preview: **263 passed, 1 deselected**, 5.70 s. No sustituye el resultado de la suite completa.
- Ejecución CLI de la herramienta sobre los cinco archivos finales: **PASS**, copia y ensayo en `/tmp/eter-final-files-verified/`. El informe incluido allí corresponde al momento anterior a añadir estas dos líneas de resultados; el respaldo inicial del código se conserva por separado.
- Sintaxis Python: **51 archivos** compilados mediante `compile()` sin importar el servidor.
- `UV_CACHE_DIR=/tmp/eter-final-uv-cache uv lock --check --offline`: **PASS**, 30 paquetes.
- `git diff --check`: **PASS**.
- JavaScript y pruebas de estado: **NO EJECUTADAS**, falta Node. No existe build frontend empaquetado; los archivos son estáticos.
- Uvicorn/HTTP/WS y navegador real: **NO EJECUTADOS**, sockets restringidos y sin navegador configurado. Quedan por verificar reconexión, consumidores lentos, navegación visual, ajustes y estética.
- Proveedores, servicios personales y cuotas reales: **NO EJECUTADOS**, deliberadamente sustituidos por fixtures/mocks para cumplir la solicitud de evitar efectos externos y gasto.

Pytest aísla HOME/XDG/TMPDIR y rutas de trabajo antes de importar `server`, mediante `tests/conftest.py` y `tests/_isolation.py`. Los Workers de prueba usan procesos sintéticos, mocks o repositorios temporales. El ejecutor `--poll-selector` ya existente limita esperas sólo dentro de las pruebas para resolver el bloqueo ambiental documentado; no modifica el event loop productivo. No se declaró un fallo de producto a partir del bloqueo ambiental.

## Pendientes residuales y alcance

La corrección de exclusión Git y la herramienta de recuperación tienen evidencia suficiente. Las correcciones previas permanecen y sus regresiones pasan. No se ha demostrado que toda la aplicación esté libre de defectos. Para cerrar el conjunto faltan Node y un anfitrión con sockets/navegador que permita ejecutar Preview, sintaxis/estado JS y recorridos HTTP/WS y visuales con datos aislados. Las pruebas de reinicio y del ciclo de Workers son del motor con proveedores simulados; el recorrido completo desde navegador sigue pendiente. No se necesitan permisos para modificar sistemas protegidos ni consumir cuotas para completar esas verificaciones aisladas.

## Actualización backend, integración y Preview — 2026-12-16

Esta sección actualiza los estados anteriores sin borrar evidencias ni avances. Lista compartida local; no se publicaron datos ni se contactó a terceros.

| Componente | Defecto o pendiente contrastado | Estado actual |
| --- | --- | --- |
| Preview / arranque | stderr descartado impedía distinguir permisos, comando inválido y errores del proceso | CORREGIDO: drenaje continuo con memoria acotada a 8 bloques de 1024 bytes; error temprano incluye exit y stderr |
| Preview / continuidad | Se detenía la instancia anterior antes de validar directorio; slots fuera de 1..6 permitidos por manager | CORREGIDO: validación previa a stop; regresión demuestra conservación ante petición inválida |
| HTTP Preview | RuntimeError/OSError de lanzamiento escapaban como 500 sin detalle útil | CORREGIDO: 503 con detail; ValueError sigue como 400; slot inexistente en start sigue como 404 |
| WebSocket | Timeout al cerrar una conexión congestionada escapaba de la limpieza normal | CORREGIDO: TimeoutError tratado como desconexión; regresión verifica cancelación del writer y retirada del cliente al desconectar |
| Apagado | Una excepción en shutdown del coordinador omitía detener Preview | CORREGIDO: stop_all en finally |
| Persistencia | Coherencia de snapshots, rollback, reinicio y planes recuperados | CONSERVADO y regresiones verificadas; no migración ni cambio de datos reales |
| HTTP/WS real | Transporte en sockets, clientes lentos y reconexión en navegador | PENDIENTE ambiental: socket.socket falla con PermissionError errno 1; pruebas de funciones y tareas no sustituyen transporte real |
| Preview HTTP real | test_preview_manager_start_serve_and_stop | BLOQUEADO por entorno: repetida y falla con traceback explícito en creación de socket, no por selección de intérprete ni HTML |
| Frontend | Sintaxis, pruebas JS y recorrido visual | PENDIENTE: Node ausente; interfaz y demo conservadas |
| Preview readiness | running indica proceso vivo tras 150 ms, no garantía de HTTP listo | LIMITACIÓN contractual existente: frontend debe esperar disponibilidad de URL; no afirmar readiness por running |

Respaldo anterior a los cambios: `.recovery/backend-current-fix/`, con manifest, hashes y restore-rehearsal verificado mediante tools/recovery_snapshot.py. Incluye preview_ops.py, server.py e informe previo. No se tocaron bases de producción, perfiles, directorios protegidos ni respaldos existentes.

Archivos de esta intervención: preview_ops.py, server.py, tests/test_preview_diagnostics.py y CONSOLIDATED_REPORT.md. El resto de modificaciones del árbol preceden a esta intervención.

Contratos para frontend:

- POST `/api/slots/{slot_id}/preview/start`, body opcional `{command: string|null}`. `{PORT}` se sustituye por 8100 + slot_id. Respuesta conserva slot_id, port, url, command, cwd, running, pid, started_at. URL loopback; comandos personalizados deben respetar HOST/PORT. Error 400 por directorio inválido, 404 por unidad inexistente, 503 por fallo de lanzamiento con `{detail: string}`. Mostrar detail como texto. Validar antes de detener no garantiza conservar la instancia si un comando válido falla después de reemplazarla.
- POST `/api/slots/{slot_id}/preview/stop` conserva `{slot_id, running:false}`. GET `/api/state` y eventos state incluyen previews activas.
- `/ws`: snapshot inicial `{type:"state",state:...}` y actualizaciones; `agent_progress` lleva project_id y event. Tras cierre 1013 o desconexión se requiere reconectar y recibir snapshot antes de permitir acciones sobre versiones del plan. No reintentar aprobaciones automáticamente.
- POST `/api/chat`: project_id, message, allow_write; revisión/aprobación requieren plan_id y revision vigentes; aprobación action="approve". Estos contratos y la persistencia no cambian.

Validación de la intervención: 267 passed, 1 deselected en 5.68 s con tools/run_baseline.py --poll-selector, excluyendo explícitamente el único test que requiere socket Preview. Repetición separada del test Preview: 1 failed por PermissionError errno 1. No se ocultó mediante skip ni se cambió el event loop productivo. Las pruebas nuevas usan proceso sintético, API invocada directamente y WebSocket simulado; no acreditan transporte HTTP/WS real.

Cierre de validación: añadida regresión de lifespan que fuerza fallo de shutdown y verifica stop_all. Suite final: **268 passed, 1 deselected en 5.77 s**; cinco pruebas nuevas pasan. `git diff --check` pasa. Los conteos anteriores se conservan como evidencia cronológica.

## Actualización frontend

- WebSocket: el indicador muestra «Sincronizando» hasta recibir un snapshot válido; las acciones del plan siguen bloqueadas hasta entonces y no se reintentan aprobaciones.
- Preview: se comunica que el proceso puede tardar en estar disponible y se muestran errores al detenerlo. El inicio ya presenta el detalle de error mediante la función API existente.
- Backend para T3: `running` sólo confirma proceso vivo, no disponibilidad HTTP; se necesita un contrato de readiness si se desea indicar que Preview está listo. No se identificaron otras incompatibilidades verificables en esta intervención.
- Quedan pendientes las comprobaciones de sintaxis JavaScript, transporte y recorridos visuales en un entorno con Node, sockets y navegador. La aceptación visual corresponde al usuario.
