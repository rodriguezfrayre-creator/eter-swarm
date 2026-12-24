# Entrega de diagnóstico a frontend, backend y T3

Fecha: 2026-12-16. Complementa AUDIT_HANDOFF.md sin reemplazar su contenido.

## Estado preservado

Se encontraron 21 rutas en el diff contra HEAD, además de numerosos módulos, pruebas y archivos frontend sin seguimiento. Incluyen persistencia, memoria Fairy, jerarquía, proveedores, MCP, interfaz y lockfile. No se revirtieron ni se prepararon cambios en el índice. No se alteró persistencia real, configuración personal ni servicios existentes.

Artefactos privados de esta inspección: `/tmp/eter-baseline-pshkcjcp/` (0700), estado inicial, diff binario contra HEAD y verification.json (0600), además de una copia de archivos versionados y no ignorados del árbol en workspace/ (0600). Los archivos temporales no son respaldo durable.

## Respaldos y recuperación

Se contrastó el respaldo anterior `/tmp/eter-audit-92fwm3an/backup/` con su manifiesto: 3669 hashes coinciden, 1 difiere y 14 entradas no tienen archivo en la ruta esperada. El manifiesto ya registra 28 errores. Se restauraron mediante SQLite backup las 12 bases con hash válido y método sqlite-online-backup en `restore/` del nuevo directorio privado. Todas pasaron `PRAGMA integrity_check`; archivos 0600 y directorios 0700. Esto acredita recuperación estructural de esas copias, no equivalencia funcional ni consistencia global del conjunto. No se copiaron sidecars a las bases restauradas.

El respaldo completo sigue siendo PARCIAL. No se realizaron migraciones ni restauraciones sobre datos reales; no fue necesario generar una nueva copia de producción para este diagnóstico. Antes de alterar persistencia debe obtenerse un snapshot consistente de las bases afectadas y resolver la cobertura incompleta. No restaurar automáticamente el respaldo parcial.

## Causas verificadas y corrección local

La suite normal se detiene en tests/test_fairy_rounds.py::test_full_round_no_replay_and_chat. Faulthandler sitúa la espera en asyncio.Runner.close. Un caso mínimo que ejecuta asyncio.to_thread(lambda:42) imprime 42 y no termina en 8 segundos: el bloqueo existe sin código del producto. Crear un socket AF_INET en este sandbox devuelve PermissionError errno 1. La combinación es compatible con la pérdida de notificaciones de despertar del selector bajo las restricciones del anfitrión; no prueba un fallo funcional de Fairy.

Se añadió tools/run_baseline.py con opción explícita --poll-selector. Acota a 50 ms las esperas del selector únicamente en el proceso de pruebas, conserva hilos y ejecución asíncrona reales y no modifica el servidor. El caso mínimo con esta política termina correctamente. No cambia permisos ni evita restricciones del sistema.

Con el ejecutor, la suite completa termina: **257 passed, 1 failed en 7.94 s**. El único fallo es test_preview_manager_start_serve_and_stop: requiere HTTP en 127.0.0.1:8105 y el anfitrión impide crear sockets. No se cambió la prueba para ocultarlo.

## Comandos reproducibles

Desde la raíz:

```bash
UV_CACHE_DIR=/tmp/eter-baseline-uv-cache uv lock --check --offline
# Instalación en un entorno que permita descargar dependencias:
uv sync --locked --group dev
# Suite normal en anfitrión sin estas restricciones:
.venv/bin/python -m pytest -q
# Suite en este sandbox; el test HTTP seguirá fallando:
timeout 90s .venv/bin/python tools/run_baseline.py --poll-selector -q -o faulthandler_timeout=20
# Línea base ejecutable de las pruebas restantes:
timeout 30s .venv/bin/python tools/run_baseline.py --poll-selector -q -k 'not test_preview_manager_start_serve_and_stop'
git diff --check
```

Línea base sin la prueba HTTP: **257 passed, 1 deselected en 5.65 s**. La exclusión es explícita y no acredita la suite completa.

Lock offline: PASS, 30 paquetes. Sintaxis Python mediante compile sin importar módulos: PASS, 49 archivos. git diff --check: PASS antes de esta entrega. No hay compilación frontend ni empaquetador: archivos estáticos. Node no está instalado en PATH; quedan pendientes node --check static/app.js y node --experimental-default-type=module static/frontend/tests/state.test.mjs. No se instaló software en el anfitrión.

Arranque documentado: `.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 7700`. Importar server inicializa persistencia y su lifespan inicia tareas de proveedores: no usar este comando contra el HOME real durante la auditoría. No se acredita arranque HTTP en este sandbox, que impide sockets. El smoke sintético anterior del handoff sólo acredita importación/lifespan con mocks.

## Reserva y contrato entregado a ambas unidades

Este documento y AUDIT_HANDOFF.md son la entrega compartida. No se proporcionaron identificadores de unidades activas para envío directo; no se afirma recepción ni aceptación.

- Frontend exclusivo: vistas/componentes/estilos nuevos bajo static/, excepto las rutas compartidas siguientes.
- Backend exclusivo: db.py, hierarchy.py, hierarchy_provider.py, fairy*.py, *_ops.py y pruebas backend; respetar modificaciones previas y mantener contratos públicos.
- Reservados para T3: server.py, static/index.html, static/app.js, static/frontend/index.js, static/frontend/contracts.js, hierarchy_contracts.py, pyproject.toml, uv.lock, .gitignore y documentación común. Esta entrega constituye la excepción de documentación de diagnóstico; otros cambios comunes se integran por T3. tools/run_baseline.py queda entregado a T3 como herramienta compartida.

HTTP /api/state y WS /ws son las fuentes del estado real. WS inicia con {type:state,state:...}; agent_progress incluye project_id y event. Cola de 64; cierre 1013 para clientes lentos. Tras reconexión reconciliar snapshot/proyecto/plan/revisión. POST /api/chat usa project_id, message, action, plan_id, revision, allow_write e images; la aprobación requiere proyecto/plan/revisión vigentes, action=approve y message=Apruebo. Cancelación: POST /api/orchestration/cancel con project_id. Dispatch antiguo devuelve 409.

Motor: IDLE, PLANNING, DEBATING, WAITING_APPROVAL, EXECUTING, COMPLETED. Tareas: pending, working, done, blocked, error; resultado Worker DONE|BLOCKED|ERROR. La demo static/frontend usa camelCase y carece de transporte productivo: requiere adaptación explícita al contrato HTTP. No habilitar aprobación a partir de estado simulado. Ninguna unidad cambia contratos unilateralmente ni ejecuta proveedores, login o restauración real como parte de las verificaciones de esta línea base.
