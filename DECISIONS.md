# Registro de decisiones

## 2026-12-18 · Terminal OpenCode Go sin red

El adaptador de misiones de OpenCode Go habilitaba `execute` y el MCP local `workspace` solo con escritura y red. Como `tools/workspace_exec.py` ya soportaba `--unshare-net`, `oc_config` ahora habilita la terminal para cualquier Worker editable aprobado (con o sin red) y solo cambia el último argumento del MCP (`network` o `none`) según el permiso de red. `oc_permissions` y `oc_terminal_available` no cambian: la terminal sigue exigiendo escritura efectiva, bubblewrap ejecutable y el script presente. El rótulo del escuadrón pasa a «terminal con escritura».

## 2026-12-18 · Permisos de los Workers

Documentamos en [Permisos de los Workers](README.md#permisos-de-los-workers) cómo la aprobación y el sandbox determinan el acceso, qué ocurre al cancelar y qué registra cada intento. La autorización administrativa se solicita por separado.
