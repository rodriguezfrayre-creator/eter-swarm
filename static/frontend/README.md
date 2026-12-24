# Estado y demo local (T2)

Módulos ES sin framework. No modifican app.js, HTML, CSS ni componentes de T3; no se montan automáticamente. No crean sockets, peticiones, procesos o agentes reales. Los catálogos son ejemplos de capacidades **simuladas**, no una detección de proveedores reales. Cada proyecto tiene exactamente una sesión derivada de su ID; crear una sesión crea un proyecto local en memoria.

```js
import {createFrontend, selectors} from './frontend/index.js';
const frontend = createFrontend();
const {store, actions} = frontend;
const component = mount(container, selectors.viewModel(store.getState()), actions);
const unsubscribe = store.subscribe(selectors.viewModel, vm => component.update(vm));
// Al desmontar la aplicación:
unsubscribe(); component.destroy(); frontend.destroy();
```

El integrador es dueño del arranque, History API, URL, scroll y portapapeles. `navigate({view, task, agent})` actualiza únicamente selección local y normaliza kanban/quotas. No se conecta simultáneamente con la orquestación antigua. Las vistas reciben snapshots congelados; nunca deben mutarlos. `subscribe(selector, listener)` devuelve cleanup. La primera lectura es explícita con `getState()`.

`createFrontend({initialState, adapter, clock, delay, clipboard, preferences})` permite inyectar fixtures, reloj y servicios de navegador. `adapter` implementa `schedule(callback, delay)`, `clear(handle)` y `dispose()`. Solo coordina la temporización de la demo. Una futura integración API/WebSocket debe sustituir el servicio de acciones manteniendo sus nombres y los selectores, normalizar snapshots a AppState y confirmar cada mutación antes de actualizar el store. No debe reutilizar las confirmaciones automáticas de esta demo como confirmaciones del servidor. `normalizeTaskStatus` conserva el estado original y proporciona un estado de presentación, con fallback unknown.

Acciones principales:

- Sesiones: `createSession(title)`, `searchSessions(query)`, `selectSession(id)`, `selectProject(id)`.
- Chat: `updateDraft({text, requestedAllowWrite})`, `selectFiles(FileList)`, `attachImage(file)`, `removeAttachment(id)`, `submitMessage()`, `editMessage(id, text)`, `copyMessage(id)`, `deleteMessage(id)`, `loadFullMessage(id)`.
- Plan: `requestRevision(text?)`, `approvePlan({projectId, planId, revision, allowWrite}?)`, `cancelPlan()`.
- Configuración: `setMode('swarm'|'direct')`, `configureAgent(id,{model,effort})`, `configureRole(role, config)`, `testModel(id)`, `setPreferences(patch)`.
- Navegación: `navigate(route)`, `openOverlay({type,...})`, `closeOverlay()`.
- Escenarios: `setConnection(status)`, `synchronize()`, `setSimulatedOutcome(taskKey,'completed'|'failed'|'blocked')` antes de aprobar.

Los comandos devuelven `{ok,error?}`; búsquedas y lectura de mensaje devuelven datos, copiar devuelve una Promise. Pasar la versión visible a approvePlan permite detectar un callback obsoleto. Envío/aprobación/revisión validan conexión sincronizada, fase y operaciones pendientes. El snapshot inicial de ejecución es informativo: no arranca tareas al abrirlo. Aprobar un plan nuevo inicia una única cadena temporal, respeta dependencias y conserva modelo efectivo durante cada tarea. Una revisión conserva el plan anterior hasta quedar lista la nueva versión; el permiso solo cambia mediante revisión.

Cambiar proyecto, perder conexión o destruir invalida callbacks y limpia temporizadores, incluidas pruebas de modelos. No hay reanudación automática: una simulación interrumpida muestra error y puede cancelarse para empezar de nuevo. Los borradores y selecciones de archivos son locales. Los adjuntos conservan metadatos, sin leer/subir contenido ni crear URLs de objetos. `clipboard` es opcional: sin servicio, copiar devuelve el texto para que el consumidor lo gestione.

Persistencia opcional: `createPreferences(storage)` recibe explícitamente un Storage y solo guarda theme, reducedMotion y defaultView. No se persisten conversaciones, archivos, configuración de proveedores ni credenciales. Ningún acceso implícito a localStorage.

Fixtures iniciales: aprobación con debate Leader/Crítico de tres pasos, ejecución con tarea completada/ejecutándose/en cola, entrega y proyecto vacío. Modelos LOCAL/API, endpoint de ejemplo `http://127.0.0.1:11434`. Herramientas y resultados se etiquetan como simulados. No se comprueban interfaz, viewports o accesibilidad: eso corresponde a presentación/integración.

Pruebas deterministas sin dependencias:

```sh
node --experimental-default-type=module static/frontend/tests/state.test.mjs
```
