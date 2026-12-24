# Entrega backend a T3 — 2026-12-16

Rutas respetadas: db.py, hierarchy.py y pruebas backend. No se modificaron rutas reservadas a T3, datos reales, esquemas ni contratos públicos. Se conservaron los cambios preexistentes. Esta entrega por archivo no acredita recepción directa: no hay identificador ni canal de T3 disponible en esta sesión.

## Correcciones

- db.connection_scope abre BEGIN explícito. sqlite3 no inicia transacciones con SELECT; reutilizar la conexión permitía que distintas lecturas de una instantánea observaran commits distintos. La regresión usa una base temporal WAL, confirma revision=2 por una conexión independiente entre dos lecturas y comprueba que ambas siguen viendo revision=1 hasta salir del scope. Se conserva commit/rollback/cierre del contexto exterior y reutilización anidada.
- Coordinator.execute vuelve a validar el contrato Plan y los roles antes de despachar tareas. Un plan recuperado o dañado con ciclos podía entrar en un bucle sin await, bloquear todo el event loop e impedir cancelación. El planificador también detecta ausencia de progreso como defensa adicional, conservando la propagación de dependencias bloqueadas. La regresión introduce un ciclo tras presentar el plan y verifica estado recuperable IDLE, liberación del job y ausencia de llamadas Worker.

## Verificación

Comando ejecutado en entorno temporal aislado por tests/conftest.py:

```
timeout 50s .venv/bin/python tools/run_baseline.py --poll-selector -q -k 'not test_preview_manager_start_serve_and_stop'
```

Resultado: 259 passed, 1 deselected en 5.64 s. git diff --check pasa. La suite incluye persistencia atómica chat/estado, rollback y cierre, reclamación concurrente e identidad de jobs, revisiones/aprobación y permisos, privacidad de snapshots, dependencias fallidas, bloqueo por rol, cancelación y recuperación, timeout/cancelación de procesos reales sintéticos, fallos de persistencia y liberación de done_event. Ningún proveedor real fue invocado.

Se inspeccionaron además los límites temporales del proveedor jerárquico y comunicaciones HTTP de operaciones, y el cierre de tareas send/receive del endpoint WebSocket. No se afirma verificación de transporte HTTP/WS real: sigue pendiente ejecutarla en anfitrión con sockets permitidos, incluida test_preview_manager_start_serve_and_stop. Se conserva el diagnóstico T0 del bloqueo externo de asyncio y su ejecutor de sondeo; no se alteró el event loop productivo.

## Integración compartida para T3

- Mantener hub.snapshot() dentro de db.connection_scope para obtener lecturas coherentes. El scope es exclusivamente síncrono: no mantenerlo abierto a través de await ni trasladarlo a otras tareas/hilos. La transacción ahora dura todo el snapshot; mantenerlo breve para no prolongar bloqueos de escritura en modo journal tradicional.
- Mantener autorizaciones y contratos de aprobación/revisión vigentes. No añadir reintentos automáticos de Workers bloqueados/fallidos: pueden haber efectuado cambios; requieren nueva planificación y aprobación.
- Validar HTTP y WebSocket en entorno con sockets: reconciliación del snapshot tras reconexión, clientes lentos/cierre 1013 y liberación de send/receive. No hace falta cambiar contratos por las correcciones de esta entrega.
- No restaurar el respaldo parcial T0 ni ejecutar migraciones sobre datos reales a partir de estas pruebas.
