# Reglas de Arquitectura (.eter Swarm)

1. **Límite estricto de tamaño:** Ningún archivo `.py` nuevo o modificado puede superar las **400 líneas** (objetivo sano: 150–350). Si una tarea va a cruzar ese límite, extrae un módulo nuevo antes de agregar lógica.
2. **Modularidad general:** Prohibido concentrar UI, estado, lógica de negocio, rutas/servicios y configuración en un solo archivo. Separa cada responsabilidad en su propio módulo.
3. **Orden de capas (prohibido importar hacia arriba):**
   - **Capa 0:** `config.py`, `models.py` (sin imports internos de la app)
   - **Capa 1:** `state.py` (estado compartido; nunca importa `server.py` ni `routers/`)
   - **Capa 2:** `slot_catalog.py`, `slot_runtime.py`, `arch_gate.py`, `slot_runners.py` (fachada), `runner_ollama.py`, `runner_opencode.py`, `runner_codex.py`
   - **Capa 3:** `hub.py`, `hub_dispatch.py`, `hub_ops.py`
   - **Capa 4:** `lifecycle.py`
   - **Capa 5:** `routers/*.py` (`__init__.py`, `system.py`, `chat.py`, `chat_attachments.py`, `pc_tools.py`, `projects.py`, `supervisor.py`, `library.py`, `kanban.py`, `slots.py`, `ws.py`) — prohibido importar `server.py`
   - **Capa 6:** `server.py` (solo entrypoint, menos de 150 líneas)
4. **Compatibilidad:** Usa `models.py`, `config.py` y `state.py` para evitar imports circulares; respeta `state.resolve` y `tests/_isolation.py` para mantener el aislamiento de tests.
5. **Verificación obligatoria:** Antes de cerrar cualquier tarea en este repo, ejecuta `ruff check`, `pytest tests/test_architecture.py -q` y la suite relevante. No se aceptan entregas que rompan estas reglas.
