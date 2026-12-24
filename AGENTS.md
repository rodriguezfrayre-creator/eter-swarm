# Reglas de Arquitectura (.eter Swarm)

1. **Separación por responsabilidad real (sin micro-archivos artificiales):** Ningún archivo `.py` nuevo o modificado puede superar el **tope duro de 500 líneas** (zona sana orientativa: 100–400 L). Si un archivo cohesivo está entre 400 y 499 L, **no** lo partas artificialmente si no existe una sub-responsabilidad real; tampoco hay mínimo de líneas (un router, estado compartido, WebSocket o fachada de 40–90 L está bien si tiene una responsabilidad clara y completa).
2. **Modularidad general (cero fragmentación artificial):** Prohibido concentrar UI, estado, lógica de negocio, rutas/servicios y configuración en un solo archivo, y prohibido crear micro-parches CSS/JS de 10–30 L, recortes `parte1`/`parte2` del mismo flujo o wrappers inútiles de 1–2 funciones sin aislamiento real.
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
