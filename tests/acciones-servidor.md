# Acciones del frontend de .eter Swarm

Inventario sobre el árbol recibido de f2_datos. La página es `static/index.html`. Los archivos de cliente de las tablas están en `static/`. Los nombres precedidos por # identifican manejadores anónimos mediante el ID del control. Las rutas HTTP de las tablas omiten el prefijo `/api`. Se agrupan controles solo cuando comparten la operación y el comportamiento indicado.

## Cómo leer las tablas

- **Antes H/R** indica si se ignoraban un HTTP no satisfactorio y un fallo de red, en ese orden. **Sí** incluye rechazos sin capturar y errores silenciados. **No** incluye avisos con el texto crudo de la excepción, aunque fueran poco útiles o inseguros.
- **WS antes** indica si se omitía comprobar la conexión de estado antes de pedir la acción HTTP. **Sí** significa que la petición podía salir con el socket caído. **No** indica que se consultaba el estado de conexión, a veces solo mediante un botón desactivado. **N/A** identifica un flujo independiente de ese socket. Ningún control enviaba comandos por WebSocket.
- **Cambio** describe la corrección. «Conservado» identifica una protección previa que sigue en uso. Las excepciones se explican al final. Todas las filas HTTP activas, salvo la página aislada de autorización, usan ahora el transporte común con tiempo máximo y errores seguros. Las mutaciones requieren conexión sincronizada, salvo la preparación de la sesión del navegador. Las lecturas HTTP pueden seguir disponibles durante la reconexión.
- La confirmación requiere HTTP satisfactorio y el resultado de negocio indicado. El antiguo `app.js/api` comprobaba el estado HTTP, pero copiaba `detail` al error y sustituía el JSON ilegible por un objeto vacío. El resultado podía acabar en un aviso de éxito sin comprobar `ok`. Los nombres de resultados describen el contrato observado en el servidor, no un nuevo protocolo.

## Misiones, ejecución y equipo

Se consultaron `routers/chat.py`, `hierarchy.py`, `routers/slots.py`, `hub_ops.py`, `git_ops.py`, `preview_ops.py`, `routers/system.py` y `chat_access.py`.

| Archivo y función o control | Canal y ruta | Qué confirma el servidor | Antes H/R | WS antes | Cambio |
|---|---|---|---|---|---|
| app.js #stopAllBtn → mission-actions.js bindMissionActions, Detener | POST /stop-all | ok y resultados por slot tras cancelar rutinas, flujos y unidades | Sí/Sí | Sí | Bloqueo global exclusivo de Detener. Rechaza resultados vacíos, duplicados, en ejecución o sin alguna unidad esperada. |
| app.js #resumeMission → mission-actions.js change, Reanudar misión | POST /orchestration/resume | ok tras publicar una revisión que vuelve a requerir aprobación | No/No | No | Reserva proyecto, hilo, plan y revisión antes de obtener sesión. Comprueba la misión de nuevo antes de enviar. |
| app.js #rollbackMission → mission-actions.js change, Revertir última misión | POST /orchestration/rollback | ok tras restaurar el respaldo y publicar el estado | No/No | No | Misma identificación, mantiene la confirmación humana y el borrador. |
| app.js #cancelPlanBtn → mission-actions.js bindMissionActions | POST /orchestration/cancel | ok y cancelled. false significa que ya no había un plan activo | No/No | No | Clave por proyecto, alcance de la ruta. Ya no cambia chatSending. |
| app.js renderSquad → bind/patch, selector rápido | PATCH /slots/{id} | ok y slot guardado | Sí/Sí | Sí | Modelo por unidad, selector recuperable. |
| app.js renderSquad → bind/patch, Auto | PATCH /slots/{id} | ok y modelo vacío en slot | Sí/Sí | Sí | Comparte la operación de modelo por unidad. |
| app.js renderSquad → bind/patch, Reservar o activar | PATCH /slots/{id} | ok y slot actualizado | Sí/Sí | Sí | Reserva por unidad. El cambio de texto no crea otro envío. |
| app.js renderSquad → bind/patch, Aplicar | PATCH /slots/{id} | ok tras guardar modelo, esfuerzo y sandbox | Sí/Sí | Sí | Configuración por unidad. |
| app.js renderQuotas, elegir modelo OpenCode | PATCH /slots/7 | ok y slot actualizado | Sí/Sí | Sí | Modelo de unidad 7. |
| workbench.js #applyModel | PATCH /slots/{id} | ok y slot actualizado | No/No | Sí | Bloquea aplicar para ese agente y conserva el resto del selector. |
| app.js renderSquad, Login de unidad | POST /slots/{id}/login | ok al abrir Kitty o actualizar la sesión local de Ollama u OpenCode | No/No | Sí | No da por completada la autenticación. |
| app.js renderSquad y #claudeLink, accounts.js #agentLogin con Claude | POST /chat/claude/login | connected o pending | No/No | Sí | Diferencia iniciar el proceso y estar conectado. |
| app.js chooseAgent → refreshClaude | GET /chat/claude/status | installed, connected, pending y cuota | Sí/Sí | Sí | Advierte de error en el selector. El sondeo de sesión pendiente no repite el login. |
| app.js loadTuning, abrir, cambiar agente o reintentar | GET /chat/claude/status y /chat/models/{id} | sesión y catálogo models | No/No | Sí | Conserva versión de solicitud, caché y reintento manual. |
| app.js #refreshAuthBtn | POST /auth/refresh | ok y slots al terminar las consultas | Sí/Sí | Sí | Una verificación en curso. No afirma que todas estén conectadas. |
| app.js refreshPhaseUsage, abrir o actualizar | GET /usage/phases | mediciones groups del proyecto | No/No | Sí | Bloquea actualizar y descarta lecturas obsoletas. |
| workbench.js sheet → showResults, rendimiento | GET /usage/phases | performance del proyecto | No/No | Sí | Conserva aviso y versión de lectura. |
| app.js switchMissionSubtab, switchView y #refreshDiffsBtn → refreshDiffs/loadDiffs | GET /slots/{id}/diff | diff por unidad | Sí/Sí | Sí | Una actualización por proyecto. Expone el fallo de cada lectura en la tarjeta. |
| app.js openFocusSlot, switchView y #focusRefreshDiffBtn → refreshFocusDiff | GET /slots/{id}/diff | diff de la unidad seleccionada | Sí/Sí | Sí | Descarta otro proyecto o unidad. No presenta un error como un repositorio limpio. |
| workbench.js toggleDiff → loadDiff | GET /slots/{id}/diff | diff del repositorio | No/No | Sí | Bloquea actualizar y conserva cancelación al cerrar. |
| app.js renderCompare y renderFocus, Aplicar al repo | POST /slots/{id}/worktree/apply | ok. El mensaje distingue falta de cambios y commit omitido | No/No | Sí | Clave compartida por unidad. Conserva mensaje escrito. Omite el texto crudo de Git. |
| app.js renderCompare y renderFocus → cleanWorktree | POST /slots/{id}/worktree/cleanup | ok tras limpiar o indicar que no había entorno | No/No | Sí | Conserva confirmación humana y actualiza la vista. |
| app.js renderFocus #focusPreviewStart | POST /slots/{id}/preview/start | slot_id y running verdadero | No/No | Sí | Conserva comando por proyecto y unidad. No afirma que la página ya responda. |
| app.js renderFocus #focusPreviewStop, Detener vista previa | POST /slots/{id}/preview/stop | slot_id y running falso | No/No | Sí | Bloqueo independiente de Detener todas. |
| app.js renderFocus #focusRunGatesBtn | POST /slots/{id}/quality-gates | ok y results, que puede estar vacío | No/No | Sí | Distingue fallos y ausencia de comprobaciones. |

## Proyectos, memoria y preferencias

Se consultaron `routers/projects.py`, `routers/system.py`, `routers/library.py`, `routers/supervisor.py`, `docs_ops.py`, `routers/chat.py`, `routers/slots.py` y `agent_registry.py`.

| Archivo y función o control | Canal y ruta | Qué confirma el servidor | Antes H/R | WS antes | Cambio |
|---|---|---|---|---|---|
| app.js selectProject | POST /projects/{id}/select | ok y active.id seleccionado | No/No | Sí | Solo el proyecto solicitado. El estado en vivo sigue actualizando los borradores. |
| app.js openProjectDialog → browseProjectDir, subir, ocultas, accesos y carpetas | GET /fs/list | current, dirs, parent y shortcuts | No/No | Sí | Control de la ruta solicitada y descarte de respuestas desplazadas. |
| app.js #newProjectForm submit | POST /projects | proyecto creado con id, ya activo | No/No | Sí | Bloquea crear, conserva nombre y carpeta ante error. |
| app.js #saveDocBtn | POST /docs | ok, doc y bytes escritos | No/No | Sí | Clave por proyecto y documento. Solo elimina la versión guardada del borrador. |
| app.js #injectContextToggle | PATCH /projects/{id} | proyecto actualizado con el valor de inject_context | Sí/Sí | Sí | Restituye el estado conocido ante error. |
| app.js renderKnowledge, eliminar conocimiento | DELETE /knowledge/{id} | ok tras eliminar | Sí/Sí | Sí | Solo esa entrada. |
| app.js renderKnowledge, eliminar documento | DELETE /library/{id} | ok tras eliminar | Sí/Sí | Sí | Solo ese documento. |
| app.js uploadLibraryFiles → uploadBatch, selector y arrastre | POST /library/upload | ok y doc indexado | No/No | Sí | Una subida de lote desde lectura local. |
| app.js renderChat → fullAnswer → fijar decisión | POST /chat/pin-decision | ok al escribir DECISIONS.md | No/No | Sí | Bloqueo por acción, proyecto y mensaje, incluida lectura previa. |
| app.js renderChat → fullAnswer → guardar conocimiento | POST /knowledge | ok y entry creada | No/No | Sí | Clave distinta de fijar decisión. |
| app.js #ocBudgetSelect | POST /settings | ok tras guardar presupuesto | Sí/Sí | Sí | Restablece el valor conocido tras fallo. |
| app.js #themeSelect | POST /settings | ok tras guardar tema | Sí/Sí | Sí | Aplica el tema confirmado. |
| app.js #saveCwdBtn | POST /settings | ok tras guardar los campos enviados | Sí/Sí | Sí | Mantiene lo escrito en directorio y comprobaciones. |
| identity.js save, #saveBrandingBtn | POST /branding | ok y branding | No/No | Sí | Bloqueo de marca y borrador conservado. |
| identity.js saveUnit → save | PATCH /slots/{id}, /branding/claude o /agents/{id} | ok y slot según la unidad | No/No | Sí | Bloqueo por fila, también si se reemplaza. |
| theme-studio.js write → store, guardar | GET /state y POST /theme/custom | configuración actual y ok con custom_theme | No/No | Sí | Conserva la mezcla de borradores de f2_datos y cubre la consulta previa. |
| theme-studio.js write → store, restablecer | POST /theme/custom | ok y custom_theme vacío | No/No | Sí | Bloqueo de restablecer. |
| theme-studio.js write → store, importar | POST /settings opcional y POST /theme/custom | ambos acuses si se incluye baseTheme | No/No | Sí | Conserva el JSON fallido. Son dos operaciones del servidor sin transacción conjunta. |
| gemini-bridge.js submit → saveBridge | GET /state si falta clave y POST /supervisor/gemini-key | estado de clave, ok, configured y model | No/No | Sí | Mantiene protección de f2_datos y texto al fallar. |
| accounts.js run → #accountForm | POST /agents o PATCH /agents/{id}/connection | ok y slot creado o actualizado | No/No | Sí | Una acción por cuenta y formulario. Los botones restantes siguen disponibles. |
| accounts.js run → #agentLogin con Codex | POST /agents/{id}/login | ok al abrir el proceso | No/No | Sí | Pide terminar el acceso y verificar. |
| accounts.js run → #agentVerify | POST /agents/{id}/verify | connected verdadero o falso | No/No | Sí | Un resultado negativo pide revisar sesión o modelo. |

## Chat, adjuntos, conversaciones y rutinas

Se consultaron `routers/chat.py`, `routers/chat_attachments.py`, `hierarchy.py`, `odyssey_api.py` y `minion_routines.py`.

| Archivo y función o control | Canal y ruta | Qué confirma el servidor | Antes H/R | WS antes | Cambio |
|---|---|---|---|---|---|
| app.js studioAttachmentSession, también desde misiones, login y guías | POST /chat/attachment-session | política formats y cookie de sesión | No/No en acción, Sí/Sí en precarga | N/A | Conserva promesa compartida y caducidad de 15 s. La precarga al abrir es silenciosa. |
| app.js addChatAttachments → uploadChatAttachment, selector, pegar, soltar y reintentar | PUT /chat/attachments/{clave} | id de archivo de 32 dígitos hexadecimales | No/No | No en carga inicial, Sí en reintento | Por adjunto. Conserva el estado de error y reintento manual. |
| app.js discardChatAttachment, quitar | DELETE /chat/attachments/{clave} | ok | No/No | Sí | Conserva el adjunto si falla la eliminación de uno cargado. Si se quita durante la carga se limpia al terminar. |
| app.js sendStudioChat, enviar, Enter, cambiar plan o aprobar por texto | POST /chat | ok de aceptación del turno, no finalización del trabajo | No/No | No | Conservados chatSending, send_key, borrador por hilo y reintento manual. |
| app.js #approvePlanBtn → sendStudioChat(true) | POST /chat con approve | ok para plan y revisión enviados | No/No | No | Conservadas las verificaciones de permisos y doble clic. |
| app.js renderHistory, renderChat y agentChoices → fullAnswer | GET /chat/{id}/content | content del proyecto | No/No | Sí | Bloquea leer respuesta truncada al expandir, copiar, recuperar historial o reenviar. Sin petición si el texto ya está completo. |
| app.js chooseAgent → #agentChoices, repetir | GET de contenido si falta, POST /odyssey/thread si cambia minion y POST /chat | hilo activo del minion, luego aceptación del envío | No/No | No en envío | Reutiliza fullAnswer, enterMinion y sendStudioChat. |
| app.js loadOlderChat | GET /odyssey/thread | página messages y has_more del proyecto e hilo | No/No | Sí | Protege el botón reconstruido. |
| app.js #clearChatBtn | DELETE /chat | ok y nuevo active | No/No | No | Clave por hilo, conserva confirmación humana. |
| app.js createConversation, nuevo chat e historial | POST /odyssey/thread con new | ok y active | No/No | No | Comparte destino de chat nuevo y protege ambos accesos. |
| app.js openHistory → loadConversations, abrir o reintentar | GET /odyssey/overview o /minions/{id} | lista threads del proyecto o minion | No/No | Sí | Mantiene versión, error y reintento. |
| app.js loadConversations, elegir hilo | POST /odyssey/thread con switch | ok y active igual al destino | No/No | Sí en proyecto, No con minion | Por id de hilo. |
| app.js enterMinion → switchMinion, también minions.js enter | POST /odyssey/thread con new o switch | ok y active. Antes de mostrar, coteja general_chat.thread_id y agent_id | No/No | No | Por minion e hilo. No deduce éxito solo de una actualización. |
| minions.js open → load, pestañas, volver y reintentar | GET /minions/{id} | threads y routines | No/No | Sí | Versión por vista, bloqueo por minion y pestaña. |
| minions.js form → run → post | POST /minions/routines | id y thread_id de rutina | No/No | Sí | Conserva formulario ante error y actualiza la lista vigente. |
| minions.js panel.onclick → run → post, pausar, reanudar o eliminar rutina | POST /minions/routines/change | ok | No/No | Sí | Clave por acción, minion y rutina. |

## Odisea, guías, imágenes y equipos remotos

Se consultaron `odyssey_api.py`, `studio_skills.py`, `routers/chat.py`, `routers/chat_attachments.py`, `remote_service.py` y `mobile_approval.py`.

| Archivo y función o control | Canal y ruta | Qué confirma el servidor | Antes H/R | WS antes | Cambio |
|---|---|---|---|---|---|
| odyssey.js open → loadOverview → refresh | GET /odyssey/overview | threads, items, schedules y gallery del proyecto | No/No | Sí | Conserva el control de generación. Descarta lecturas desplazadas. |
| odyssey.js doThread → post, nuevo o bifurcar | POST /odyssey/thread | ok y active | No/No | Sí | Distingue new de fork por proyecto. |
| odyssey.js doSwitch → post | POST /odyssey/thread | ok y active solicitado | No/No | Sí | Por proyecto e hilo. |
| odyssey.js addItem → post | POST /odyssey/item | ok e id creado o editado | No/No | Sí | Solo el editor correspondiente. Respeta ediciones posteriores. |
| odyssey.js removeItem → post | POST /odyssey/remove | ok | No/No | Sí | Por entrada. |
| odyssey.js addSchedule → post | POST /odyssey/schedule | ok e id | No/No | Sí | Solo programar. |
| odyssey.js unschedule → post | POST /odyssey/unschedule | ok | No/No | Sí | Por tarea. |
| odyssey.js doCapture, botón y enlaces de otra captura | POST /odyssey/capture | ok e id de imagen almacenada | No/No | Sí | Solo la captura solicitada. |
| odyssey.js renderGalleryDetail → post, eliminar | POST /odyssey/delete-image | ok | No/No | Sí | Mantiene el detalle hasta confirmar. |
| odyssey.js doResearch | POST /odyssey/research | ok e id de informe | No/No | Sí | Solo investigar. |
| studio-plus.js open, Skills, Referencias, sugerencia e inspección | GET /chat/studio/skills | catálogo installed y galería opcional | No/No | Sí | Clave por proyecto y herramienta. |
| studio-plus.js preview → mutate, revisar, importar, actualizar y paquete | POST /chat/studio/skills con preview o package | ficha con source y digest | No/No | Sí | Bloqueo por operación y fuente antes de pedir sesión. |
| studio-plus.js #packFile → mutate | POST /chat/studio/skills con file | text del archivo revisado | No/No | Sí | Clave por archivo y fuente. |
| studio-plus.js change → mutate, habilitar, deshabilitar o quitar | POST /chat/studio/skills | ok | No/No | Sí | Bloqueo por fuente y acción. |
| studio-plus.js send → app.js sendStudioChat, proponer instalación o pedir referencias | POST /chat | ok del turno, sin afirmar instalación ni entrega | No/No | No en envío | Mantiene protección de borradores y aprobación. |
| studio-plus.js #pictureUse → addChatAttachments | GET de imagen local bajo /api y carga del adjunto | HTTP satisfactorio, blob de formato válido y después id de carga | No/No | No en carga | Comprueba imagen e hilo antes de adjuntar. |
| remote.js run → load → request | GET /remote | hosts y agents | No/No | Sí | Solo el control de consulta. |
| remote.js #sshHostForm → run → request | POST /remote | id registrado | No/No | Sí | Mantiene los campos si falla. |
| remote.js #sshDelete → run → request | DELETE /remote/{id} | ok | No/No | Sí | Por equipo y con confirmación humana. |
| remote.js #sshDiagnose, #sshAssist y #sshPrepare → run → plan → request | POST /remote/{id}/plan | token y host para revisar, sin ejecutar | No/No | Sí | Por operación y equipo. Invalida revisiones al editar. |
| remote.js #sshApprove → run → request, orden, diagnóstico o reparación | POST /remote/{id}/execute | exit_code y timed_out o execution_status y results. La evaluación es aparte | No/No | Sí | Un solo uso de la aprobación y comprobación del resultado, sin bloquear el panel. |
| autorizar.js start → request, página enlazada | POST /chat/admin/challenge | operación vigente y plazo | No/No | N/A | Mantiene página aislada sin socket. Añade plazo a la consulta. |
| autorizar.js submit → request, botón o Enter | POST /chat/admin/confirm | 202 solo acepta el envío a Linux | No/No | N/A | Conserva bloqueo de un solo uso y borrado de contraseña. Avisa de resultado desconocido al cortar o expirar. |
| autorizar.js #decline → request | POST /chat/admin/decline | 204 al consumir la solicitud | No/No | N/A | Mismo límite y aviso. |

## Transporte y exclusiones comprobadas

- `app.js/connectWs` abre `/ws`. `routers/ws.py` envía una instantánea y notificaciones. Su bucle de lectura descarta el texto recibido. Antes y después hay **cero acciones de la interfaz que envíen por WebSocket**. `state`, `chat`, `slot_update` y `agent_progress` actualizan la vista. Ninguno confirma una petición HTTP. Se ignoran sockets antiguos y se espera una instantánea válida tras el corte. La reconexión no reproduce la acción.
- `server-actions.js/createServerActions` coordina peticiones y tiempos de espera. `action-http.js/request` encapsula fetch y valida los contratos. `action-controls.js/createActionControls` reserva claves por acción y destino y vuelve a localizar controles. `send/observe` es un adaptador sin invocaciones desde la UI. Solo se ejercita con sockets simulados. Requiere una transición posterior de la misma acción y destino con versión superior. Si falta una transición identificable muestra «Solicitud enviada» y espera. El plazo habitual es de 30 s y para operaciones largas de 120 s. No hay reintento automático de operaciones.
- `app.js/checkClaudeSession` y `refreshVisibleClaude` son sondeos auxiliares compartidos al renderizar, abrir cuotas, volver al primer plano o expandir el equipo. Antes se silenciaban HTTP y red sin comprobar WS. Se conserva la deduplicación y la ausencia de avisos periódicos. El selector, la verificación manual y las consultas iniciadas al abrir el equipo o las cuotas sí informan del error. La precarga de sesión se trata de modo análogo.
- `fairy-ops.js/update` contiene GET /fairy/ops y POST /fairy/quotas, con verificación HTTP, aviso de red y bloqueo previo, sin comprobar WS. No está enlazado por la página activa. Se excluye para no activar otro panel ni sus sondeos.
- `app.js/renderChat`, `odyssey.js/imageUrl`, `studio-plus.js/visualSearch` y `picture` generan enlaces de descarga, imágenes y vistas previas nativas de uploads, referencias, galería, adjuntos y entregas. El navegador gestiona su GET. No hay llamada programática ni aviso de éxito al descargar. Se excluyen junto con recargar el iframe de vista previa, enlaces de navegación y carga de recursos estáticos. La descarga programática de «Usar en chat» sí se cubre.
- `runLearnTopic`, `odyssey.js/useSkill`, exportar el tema, copiar texto ya cargado, descartar borradores, aplicar ajustes locales del chat, filtros y navegación puramente local no mandan órdenes al servidor. No tienen acuse ni errores HTTP, de red o de socket propios.
