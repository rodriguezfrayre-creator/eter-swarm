# .eter Swarm

Interfaz local para coordinar proyectos, agentes, chat y misiones. El servidor FastAPI sirve la interfaz y la API en `127.0.0.1:7700`. El cliente recibe actualizaciones en `/ws`. El proceso MCP habla JSON-RPC por entrada y salida estándar y llama al servidor local por HTTP.

## Instalación y arranque

Usa Python 3.11 o posterior, uv y Git. Desde la raíz del proyecto, en una instalación nueva, ejecuta

```bash
uv lock --check
uv sync --locked --group dev
.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 7700
```

Abre [la interfaz local](http://127.0.0.1:7700/). Si el puerto ya está en uso, comprueba la instancia existente antes de lanzar otra. Para MCP, configura el cliente para ejecutar `.venv/bin/python mcp_server.py` desde esta carpeta usando rutas absolutas. Las herramientas que consultan el estado necesitan el servidor HTTP en marcha.

Configura al menos dos perfiles de Codex para Leader y Crítico. Si solo quedan esas dos unidades disponibles, el Crítico puede actuar después como Worker en un turno independiente. Para editar hace falta un Worker con escritura. Asigna a Codex las tareas con adjuntos privados. OpenCode Go también dispone de terminal sin red para los Workers editables. Para extraer texto de PDF instala Poppler con `pdfinfo` y `pdftotext`. Los modelos y los perfiles personales se administran fuera del repositorio.

## Comprobaciones del Swarm remoto

En Linux x86_64, con Node, npm y uv disponibles, prepara las herramientas desde la raíz del repositorio.

```bash
uv sync --inexact --locked --group dev
.venv/bin/python tools/install_checks.py
./tools/swarm-check.cjs doctor
```

El instalador guarda las versiones fijadas en `~/.local/share/eter-swarm-tools`. Los Workers Codex, las vistas previas y las comprobaciones del servicio reciben esa ruta al arrancar. Python usa el entorno `.venv` del proyecto si existe. Para ejecutar los comandos desde tu terminal puedes sustituir `swarm-check` por `./tools/swarm-check.cjs`.

Para modificar el propio Swarm, selecciona **.eter Swarm** y permite escritura al aprobar el plan. La interfaz activa carga `static/index.html`, `static/app.js` y los recursos enlazados. `static/frontend` es un prototipo independiente. Si OpenCode figura sin terminal, asigna las comprobaciones de terminal a un Worker Codex.

- `swarm-check doctor` verifica los ejecutables y las bibliotecas.
- `swarm-check ui` verifica la sintaxis y simula el chat, la aprobación y el escuadrón sin conexión.
- `swarm-check test` ejecuta `ui` y luego pytest. Excluye la prueba del servidor HTTP de vista previa, pero incluye `tests/test_admin_ops.py::test_terminal_result`, que necesita un socket Unix local. Puede fallar si el entorno bloquea esos sockets, aunque la prueba no necesite Internet.
- Con **Red** y escritura habilitadas, `swarm-check browser /tmp/capturas` comprueba la interfaz en Chromium a 390 y 1366 píxeles con datos simulados. La carpeta de capturas es opcional. El navegador necesita sockets locales. Usa `python -m pytest -q` para la suite completa.

## Pruebas

```bash
.venv/bin/python -m pytest -q
node --check static/app.js
git diff --check
```

Node se usa para verificar la sintaxis de JavaScript. La suite usa SQLite temporal, Git y una vista previa HTTP en el puerto local 8105. Las pruebas de extracción real requieren Poppler. Antes de importar el servidor, `tests/conftest.py` crea `eter-swarm-tests-*` en el directorio temporal del sistema (normalmente `/tmp`). `tests/_isolation.py` redirige allí el directorio personal, la configuración y otros datos de prueba. También pueden aparecer `.pytest_cache/` y `__pycache__/` en el proyecto. Importar `server` directamente fuera de pytest inicializa la configuración y la base local en `~/.config/eter-swarm/`.

## Uso del chat y aprobación

1. Selecciona el proyecto. En [Chat](http://127.0.0.1:7700/?view=chat) escribe la idea y selecciona el permiso de escritura. También puedes solicitar un borrador para el proyecto activo desde la terminal con `eter-swarm propose "idea"`. La opción `--write` pide permiso para editar una vez aprobado el plan.
2. El IA Leader crea el plan y lo revisa con el IA Crítico hasta dos veces. La respuesta exacta `APROBADO_SIN_CAMBIOS` solo termina la revisión interna. Los permisos del proceso de planificación son de lectura.
3. Revisa el objetivo, el rol, la instrucción completa de cada tarea y las dependencias en Chat o Misiones. Escribe los cambios que quieras. Cada modificación válida crea una nueva versión. Para cambiar el permiso de escritura, ajusta el interruptor y envía una petición de cambio.
4. Pulsa **Aprobar plan** o escribe **Apruebo**. El servidor comprueba el proyecto, la carpeta, el identificador, la versión y el permiso. Solo ejecuta la versión visible una vez. Puedes cerrar la pestaña mientras trabaja.
5. **Escuadrón** muestra la actividad por agente. **Misiones** muestra las tareas y sus estados. El Leader resume los hitos, el resultado y los bloqueos. Los mensajes anteriores a la migración se conservan en SQLite. Ajustes muestra el historial reciente.

## Motor

- `hierarchy.py` coordina cada proyecto. La secuencia es `IDLE → PLANNING → DEBATING → WAITING_APPROVAL → EXECUTING → COMPLETED`. Una nueva solicitud después de la entrega inicia otro plan. Una revisión conserva el estado de espera. El efecto de cancelar depende de la [fase de la misión](#copia-y-cancelación).
- `hierarchy_contracts.py` contiene los tres prompts, la validación estricta del JSON y el control de dependencias. Rechaza ciclos, identificadores duplicados, dependencias desconocidas, estados iniciales falsos y claves adicionales. El límite actual es de 32 tareas por plan.
- Por defecto, `Coordinator.plan` en `hierarchy.py` da prioridad a Astra Prime (unidad 1) y después a la unidad 5 para dirigir el plan. El usuario puede elegir otro Leader disponible. La unidad 4 tiene prioridad para la crítica si está libre y no dirige el plan. `SwarmHub.hierarchy_roster` en `server.py` exige sesión activa, disponibilidad y más del 30 % libre en cada ventana de cuota, incluida la mensual si existe. Excluye las unidades reservadas, ocupadas o en pausa.
- `hierarchy_provider.py` lanza un proceso por intento de Codex u OpenCode Go. El Leader recibe el historial y, opcionalmente, contexto del proyecto. Cada Worker del proveedor recibe su rol, instrucción y resultados de dependencias directas. Codex también puede recibir adjuntos de la misión. Los Workers comparten la carpeta de trabajo. Conviene ordenar cambios sobre los mismos archivos mediante dependencias.
- El motor inicia tareas independientes en paralelo y serializa los turnos de cada unidad. El fallo de una rama bloquea a sus descendientes y permite terminar el resto. En una copia aislada sin adjuntos, `mission_control.select_worker` puede anunciar un relevo antes de iniciar la tarea si hay otra unidad Codex editable prevista en el plan. `SwarmHub.hierarchy_turn` también puede cambiar el modelo automático de Codex si detecta saturación antes de empezar.
- `hierarchy_provider.invoke` limita la espera de respuesta por intento a 5 minutos para planificación y crítica con Codex y a 30 minutos para Workers. Codex tiene además un límite inicial de 120 segundos. Si se elige a Claude como Leader, `chat_access.claude_turn` usa 210 segundos.
- El motor asigna tareas de edición a Codex y OpenCode Go. OpenCode Go puede editar sin red si el rol es editable, la unidad tiene `workspace-write` y el plan autoriza escritura. No recibe adjuntos privados. Fairy sigue fuera del reparto automático. Las rondas antiguas y las órdenes directas de chat, Discord, MCP, Kanban y pipelines quedan desactivadas para mantener la aprobación humana. Los servicios personales y recuerdos de Fairy son independientes del plan.

El panel distingue sesión ausente, reserva y cuota baja. OpenCode muestra una estimación local de cuota. Los valores de Codex se actualizan periódicamente cuando hay usuarios conectados.

## Permisos de los Workers

### Permisos efectivos por rol

La aprobación vincula el plan, la revisión, la carpeta, los roles y los permisos. `new_flow` y `ChatReq` parten sin escritura ni red. En modo Agente, el compositor de `static/app.js` recuerda la preferencia de escritura y la activa por defecto si no hay una elección previa. Revisa las casillas antes de aprobar. Pedir red exige escritura y cambiar permisos exige revisar el plan. `Coordinator.submit`, `plan_fingerprint` y `Coordinator.execute` en `hierarchy.py` comprueban el alcance aprobado. Leader y Crítico planifican sin escritura ni terminal de proyecto (`Coordinator.turn`, `hierarchy_provider.invoke` y `chat_access.claude_turn`).

| Rol efectivo en una tarea del plan | Condición | Codex | OpenCode Go |
| --- | --- | --- | --- |
| Solo lectura | `allow_write` desactivado, rol marcado «solo lectura» o sandbox ausente o distinto de `workspace-write` | `read-only`, terminal sin red | Lectura y búsqueda, sin terminal |
| Escritura | `allow_write`, rol editable y `workspace-write`, sin `allow_network` | Edición y terminal sin red | Lectura, edición y terminal sin red |
| Escritura con red | Misma escritura efectiva y `allow_network` | Edición y terminal con `sandbox_workspace_write.network_access=true` | Lectura, edición y terminal con red |

En `server.py`, `SwarmHub.hierarchy_roster` marca el rol de solo lectura. En `hierarchy.py`, `Coordinator.work` filtra escritura y red por rol. En `hierarchy_provider.py`, `invoke` vuelve a comprobar el sandbox de la unidad. La matriz describe los permisos configurados para las herramientas de los Workers de `SwarmHub.hierarchy_turn`. La red se refiere a los comandos del Worker. La conexión del proveedor con su modelo es independiente. Las operaciones administrativas y la instalación de skills usan adaptadores locales. El método separado `SwarmHub.dispatch_slot` usa `workspace-write` como último valor por defecto.

### OpenCode Go y entorno de ejecución

`server.py` (`SwarmHub.hierarchy_turn`) rechaza adjuntos privados para OpenCode. El adaptador de misiones en `hierarchy_provider.py` (`invoke`, `oc_response`) ejecuta `opencode run --standalone`. En `opencode_ops.py`, `go_model` selecciona el modelo y `parse_opencode_event` interpreta los eventos JSON.

- `oc_permissions` deniega por defecto, permite `read`, `glob`, `grep` y `list`, y con escritura añade `edit`, `write` y `apply_patch`. El acceso a directorios externos y el uso directo de `bash` siguen denegados.
- `oc_config` y `oc_terminal_available` habilitan `execute` y el MCP local `workspace` con escritura efectiva, `/usr/bin/bwrap` ejecutable y `tools/workspace_exec.py` presente, con o sin red. Si falta un componente, se mantiene la edición autorizada. El flag de red solo decide si el comando pasa `network` o `none`; `tools/workspace_exec.py` añade `--unshare-net` cuando no hay red. La herramienta `exec` pasa por `dispatch`, `run` y `command` en `tools/workspace_exec.py`. Bubblewrap limpia el entorno, fija un `HOME` temporal, monta la carpeta de trabajo con escritura y protege `.git`, `.codex` y `.agents` en lectura si existen y no son enlaces.
- Para ambos proveedores, `invoke` hereda el entorno salvo `CODEX_*` y fija `PWD` y `NO_COLOR`. `worker_tools.py` (`environment`) adapta `PATH`, selecciona `VIRTUAL_ENV` del proyecto o del kit si existe y configura `NODE_PATH` y `PLAYWRIGHT_BROWSERS_PATH` si hay módulos. Codex recibe `CODEX_HOME` del perfil y esas cuatro variables de herramientas disponibles en su política de shell. OpenCode elimina `OPENCODE_PERMISSION`, `OPENCODE_CONFIG` y `OPENCODE_CONFIG_DIR`, sustituye `OPENCODE_CONFIG_CONTENT` y desactiva la configuración del proyecto y de Claude Code.

### Copia y cancelación

En planes ordinarios con escritura, todos los Workers comparten `~/.local/state/eter-swarm/missions/<sha256 del proyecto>/<clave>/tree`. El hash se calcula sobre el identificador del proyecto. La copia excluye, entre otros, los metadatos Git, enlaces, dependencias y ciertos archivos sensibles. Un plan de lectura usa la carpeta original. Los planes con `allow_admin` o instalación de skills quedan fuera de esta copia (`mission_control.py`, `prepare_plan` y `workspace`, `mission_checks.py`, `storage`, `mission_workspace.py`, `Workspace.prepare` y `_scan`, `hierarchy.py`, `Coordinator.execute` y `work`).

`mission_control.py` (`finish`, `validate`) exige que todas las tareas terminen en `DONE` y que la copia supere `mission_checks.py` (`verify`). Si el fallo no es de configuración ni de límites, puede pedir una sola corrección a un Worker Codex editable sin concederle red (`Coordinator.execute`, función interna `repair`). Tras la corrección exige que el conjunto de rutas modificadas siga siendo el mismo y vuelve a validarlo. Si falla la validación, la copia queda sin publicar. En `mission_workspace.py`, `Workspace.commit` comprueba las huellas del original y de la versión revisada, respalda los archivos y aplica altas, cambios y bajas. El diario registra el avance archivo por archivo. `release_tree` intenta liberar la copia y conserva el respaldo. Esta operación no crea un commit de Git.

| Momento de la cancelación | Resultado habitual |
| --- | --- |
| Planificación, debate o espera de aprobación | Se cancela el plan y se vuelve a `IDLE`. Si ya había una copia recuperada, se intenta descartar. |
| Preparación, ejecución de Workers o validación | Se espera a que termine la preparación si estaba en curso. Se detienen los procesos del proveedor y se intenta descartar la copia sin publicar. Se vuelve a `IDLE`. |
| Aplicación en curso | Se espera a que termine `commit`, se intenta revertir con `rollback` y después descartar la copia. Si no se confirma el descarte, se avisa para revisar la copia y el respaldo. |
| Aplicación ya registrada, incluida la síntesis | Se conserva lo aplicado y su respaldo. La misión pasa a `COMPLETED`. Se puede solicitar la reversión por separado. |
| Misión ya completada | Cancelar no deshace cambios. La reversión requiere respaldo disponible, proyecto, hilo, plan y revisión vigentes. Si detecta modificaciones posteriores incompatibles, se detiene. |

Las rutas están en `server.py` (`api_cancel_plan`, `rollback_mission`), `hierarchy.py` (`Coordinator.cancel`, `execute`, `rollback`), `hierarchy_provider.py` (`_stop_group`), `mission_control.py` (`finish`) y `mission_workspace.py` (`Workspace.discard`, `rollback`, `_preflight`). Fuera de la copia, cancelar conserva los efectos ya realizados.

Al cerrar el servidor, `Coordinator.shutdown` cancela las tareas sin ejecutar el descarte de `Coordinator.cancel`. Al reiniciar, `Coordinator.recover` mantiene la opción de revertir una aplicación interrumpida. Si la misión local cumple los requisitos de `mission_control.py` (`recoverable`, `checkpoint`), conserva la copia y pide aprobar una nueva revisión antes de continuar.

### Registro de cada Worker

En `db.py`, `init_db`, `append_mission_event` y `list_mission_events` crean, escriben y leen la tabla `mission_events`. Cada fila incluye secuencia, misión, revisión, fecha, evento, tarea opcional y detalles JSON. En `mission_events.py`, `record` y `cancelled` registran el ciclo del plan, el origen de la cancelación y las operaciones de copia. `_append` omite el evento si falta un identificador de misión válido o si el flujo está en modo de conversación. Si falla la escritura, emite un aviso y permite continuar. En `hierarchy.py`, `Coordinator.worker_result` crea el registro del intento del proveedor y `local_result` hace lo propio para operaciones locales. Un rechazo previo a `Worker.start` puede dejar la tarea sin eventos de inicio ni de fin.

- `Worker.start` registra `worker_started` por intento con rol y modelo filtrados, `write`, `network`, `execute`, `mcp`, `prompt_bytes` y `prompt_sha256`. Estos indicadores describen la configuración del intento. No prueban que se haya ejecutado un comando. En OpenCode, `network` puede estar activo aunque `execute` y `mcp` estén desactivados. Del prompt solo guarda el tamaño en bytes UTF-8 y la huella SHA-256. En `hierarchy_provider.py`, `invoke` entrega a `Worker.start` el texto preparado para la entrada estándar antes de lanzar el proceso. OpenCode incluye las instrucciones de sistema y Codex las pasa por separado. En `hierarchy.py`, `local_result` usa un prompt vacío para administración e instalación de skills.
- `Worker.streams`, `attempt` y `finish` registran en `worker_finished` la duración en milisegundos, código de salida (puede ser `null`), tamaños en bytes de stdout y stderr y, si procede, una categoría de diagnóstico. Las operaciones locales dejan el código en `null` y ambos tamaños en cero. Estos eventos omiten el texto de comandos, salidas y excepciones.

La limitación al tamaño y la huella se refiere a los eventos. El chat y el estado de orquestación pueden conservar instrucciones y resultados (`db.py`, `add_chat_message`, `save_flow`, `_write_flow`). `Coordinator.view` en `hierarchy.py` sustituye `output` por `null` en la vista pública del plan. Las instrucciones de las tareas siguen visibles.

### Autorización de administrador

**Nunca escribas claves en el chat.** La escritura del proyecto no concede privilegios de administrador. En modo Agente se requieren `allow_admin`, escritura, un rol editable y autorización separada por operación. `ADMIN` admite órdenes validadas de `systemctl`, `pacman` e `id -u`. Instalar con `pacman -S` requiere red. Se puede confirmar desde el equipo o la sesión móvil habilitada. `ADMIN_EXEC` comprueba el ejecutable y los argumentos y exige autorización desde el navegador que aprobó el plan. El plazo inicial para responder es de cinco minutos. En `ADMIN`, si se conecta la terminal local, el servidor espera hasta diez minutos más para recibir el resultado.

Consulta `hierarchy.py` (`Coordinator.submit`, `work`, `run_program`), `admin_ops.py` (`command`, `request`, `execute`), `admin_program.py` (`Program.from_plan`, `invocation`) y `mobile_approval.py` (`offer`, `authorize`).

**Pendiente de implementación.** La reversión de la copia cubre los cambios de archivos que la misión alcanzó a aplicar, incluso durante una aplicación interrumpida. No hay reversión automática de acciones administrativas o efectos externos al cancelar (`Coordinator.cancel`, `Workspace.rollback`).

## API y recuperación

`POST /api/chat` comprueba el proyecto y el hilo activos (`project_id`, `thread_id`). Recibe `message`, `mode` y los permisos `allow_write`, `allow_network` y `allow_admin`. El compositor inicia una sesión de adjuntos en `/api/chat/attachment-session` y envía `attachment_ids` con una clave de envío para impedir duplicados. Para editar o aprobar se requieren además `plan_id` y `revision` vigentes. El botón de aprobación utiliza `action="approve"` y `message="Apruebo"`. `POST /api/orchestration/cancel` recibe el identificador de proyecto. Las rutas antiguas de despacho devuelven HTTP 409.

`GET /api/state` incluye `orchestration`. El WebSocket emite `agent_progress` con el proyecto y el evento, y envía el estado actualizado. El último evento por agente se recupera al reconectar. Los resultados completos de los Workers permanecen en el motor y se omiten de la vista pública del plan.

El servidor toma un bloqueo exclusivo con `flock` sobre el archivo `swarm.server.lock` junto a la base SQLite (`server.py`, `lifespan`). Al reiniciar, conserva los planes pendientes de aprobación y borra las autorizaciones de ejecución. Una revisión interrumpida vuelve a la versión anterior. Una ejecución interrumpida se detiene sin reintentar automáticamente. Revisa los archivos antes de volver a pedir trabajo.

La vista previa muestra hasta 80 mensajes del hilo activo del proyecto. Limpiar el chat (`DELETE /api/chat`) abre un hilo nuevo. Al cambiar de hilo, `odyssey_store._set_active` guarda el estado del plan terminado en el hilo anterior sin autorización ni salidas de las tareas.

Para medir las actualizaciones del panel con datos sintéticos ejecuta `.venv/bin/python -m pytest -q -s tests/bench_long_missions.py`. Evita publicar el contenido de `/api/state`, los perfiles o las conversaciones.
