import {emptyDraft,sessionIdFor} from '../contracts.js';
import {clone} from './store.js';
import * as selectors from './selectors.js';
import {addMessage,makePlan} from '../data/mock.js';
/** Local command service. Returns {ok,error?}; validation is independent of buttons. */
export function createActions(store, adapter, {delay=700,clipboard=null,preferences=null}={}) {
  let token=0, disposed=false, sequence=0;
  const handles=new Set();
  const read=store.getState;
  const update=fn=>{if(disposed)return; const next=clone(read());fn(next);store.dispatch({type:'state/replace',state:next});};
  const result=(ok,error)=>({ok,...(error?{error}:{})});
  const project=()=>read().ui.selectedProjectId;
  const later=fn=>{const context=token,p=project(); let h; h=adapter.schedule(()=>{handles.delete(h);if(!disposed&&context===token&&p===project())fn();},delay);handles.add(h);};
  function stop() {
    token++;for(const h of handles)adapter.clear(h);handles.clear();
    update(s=>{
      for(const key of Object.keys(s.pending)) delete s.pending[key];
      for(const o of Object.values(s.orchestrationByProject)) {
        if(o.busy || ['PLANNING','DEBATING','EXECUTING'].includes(o.engineState)) {o.busy=false;o.error='Simulación interrumpida; no se reanudará automáticamente.';}
      }
      for(const a of Object.values(s.entities.agentsById)) a.runtimeState='idle';
    });
  }
  function planning(p,objective,allowWrite,revision) {
    const planId=`plan:${p}`;
    update(s=>{const o=s.orchestrationByProject[p];o.busy=true;o.engineState='PLANNING';s.pending[`plan:${p}`]=true;addMessage(s,p,'leader','Paso 1/3 · Prepararé requisitos, prototipo y validación.','leader');});
    later(()=>{update(s=>{s.orchestrationByProject[p].engineState='DEBATING';addMessage(s,p,'critic','Paso 2/3 · Revisar teclado, datos vacíos y dependencias antes de ejecutar.','critic');});
      later(()=>{update(s=>{const generated=makePlan(p,planId,revision,objective,allowWrite);s.entities.plansById[planId]=generated.plan;Object.assign(s.entities.tasksByKey,generated.tasks);s.entities.sessionsById[sessionIdFor(p)].currentPlanId=planId;Object.assign(s.orchestrationByProject[p],{engineState:'WAITING_APPROVAL',planId,revision,allowWrite,busy:false,error:null});s.ui.draftsBySession[sessionIdFor(p)].requestedAllowWrite=allowWrite;delete s.pending[`plan:${p}`];addMessage(s,p,'leader',`Paso 3/3 · Plan v${revision} preparado con la revisión del Crítico. Requiere tu aprobación.`, 'leader');});});
    });
  }
  function runNext(p) {
    const s=read(), plan=selectors.currentPlan(s,p), tasks=plan.taskKeys.map(k=>s.entities.tasksByKey[k]);
    const task=tasks.find(t=>t.status==='queued'&&t.dependencyIds.every(id=>tasks.find(other=>other.id===id)?.status==='completed'));
    if(!task) { update(n=>{const blocked=tasks.some(t=>t.status!=='completed');Object.assign(n.orchestrationByProject[p],{engineState:'COMPLETED',busy:false,error:blocked?'Hay tareas bloqueadas.':null});delete n.pending[`execute:${p}`];addMessage(n,p,'leader',blocked?'Entrega parcial: revisa las tareas bloqueadas.':'Entrega simulada: requisitos, prototipo y validación disponibles.','leader');});return; }
    update(n=>{const t=n.entities.tasksByKey[task.key];t.status='running';t.originalStatus='RUNNING';const a=n.entities.agentsById[t.assignedAgentId];a.runtimeState='running';a.effectiveModel=a.configuredModel==='auto'?'gpt-4.1':a.configuredModel;a.effectiveEffort=a.configuredEffort;n.orchestrationByProject[p].eventsByAgent[a.id]={taskKey:t.key,content:t.instruction,simulated:true};});
    later(()=>{update(n=>{const t=n.entities.tasksByKey[task.key];t.status=t.simulatedOutcome||'completed';t.originalStatus=t.status.toUpperCase();t.summary='Resultado simulado revisado y disponible.';if(t.status!=='completed'){t.error='Bloqueo simulado: falta un documento de referencia.';for(const key of selectors.currentPlan(n,p).taskKeys){const dependent=n.entities.tasksByKey[key];if(dependent.status==='queued'){dependent.status='blocked';dependent.error='Dependencia sin completar.';}}}n.entities.agentsById[t.assignedAgentId].runtimeState='idle';});runNext(p);});
  }
  const actions={
    navigate(route) {
      const aliases={kanban:'missions',quotas:'squad'}, allowed=['chat','missions','squad','focus','docs','supervisor','fairy'];
      const view=aliases[route.view]||route.view;
      update(s=>{s.ui.route={view:allowed.includes(view)?view:'squad'};s.ui.selectedTaskKey=view==='missions'&&s.entities.tasksByKey[route.task]?.planId===selectors.currentPlan(s)?.id?route.task:null;s.ui.selectedAgentId=view==='focus'&&s.entities.agentsById[route.agent]?route.agent:null;if(!allowed.includes(view))s.errors.route='Ruta desconocida';});return result(true);
    },
    selectProject(p) {if(!read().entities.projectsById[p])return result(false,'Proyecto desconocido');if(p===project())return result(true);stop();update(s=>{s.ui.selectedProjectId=p;s.ui.selectedSessionId=sessionIdFor(p);s.ui.overlay=null;s.ui.selectedTaskKey=null;s.ui.selectedAgentId=null;});return result(true);},
    selectSession(id){const session=read().entities.sessionsById[id];return session?actions.selectProject(session.projectId):result(false,'Sesión desconocida');},
    createSession(title='Nuevo proyecto') {const p=`local-${Date.now()}-${++sequence}`,sid=sessionIdFor(p);stop();update(s=>{s.entities.projectsById[p]={id:p,name:title.trim()||'Nuevo proyecto',local:true};s.entities.sessionsById[sid]={id:sid,projectId:p,title:title.trim()||'Nuevo proyecto',messageIds:[],currentPlanId:null};s.entities.messageIdsBySession[sid]=[];s.orchestrationByProject[p]={engineState:'IDLE',planId:null,revision:0,allowWrite:false,busy:false,error:null,eventsByAgent:{}};s.ui.draftsBySession[sid]=emptyDraft();s.ui.modeBySession[sid]='swarm';s.ui.selectedProjectId=p;s.ui.selectedSessionId=sid;});return {ok:true,projectId:p,sessionId:sid};},
    searchSessions(query=''){const q=query.toLocaleLowerCase();return Object.values(read().entities.sessionsById).filter(s=>s.title.toLocaleLowerCase().includes(q)||selectors.visibleMessages(read(),s.id).some(m=>m.content.toLocaleLowerCase().includes(q)));},
    updateDraft(patch) {update(s=>{const d=s.ui.draftsBySession[s.ui.selectedSessionId];if(typeof patch.text==='string')d.text=patch.text;if(typeof patch.requestedAllowWrite==='boolean')d.requestedAllowWrite=patch.requestedAllowWrite;});return result(true);},
    selectFiles(files) {const added=[];for(const file of Array.from(files)){added.push({id:`attachment-${Date.now()}-${++sequence}`,name:file.name,type:file.type,size:file.size,kind:file.type?.startsWith('image/')?'image':'file',simulated:true});}update(s=>s.ui.draftsBySession[s.ui.selectedSessionId].attachments.push(...added));return {ok:true,attachments:added};},
    attachImage(file){if(!file.type?.startsWith('image/'))return result(false,'Selecciona una imagen');return actions.selectFiles([file]);},
    removeAttachment(id){update(s=>{const d=s.ui.draftsBySession[s.ui.selectedSessionId];d.attachments=d.attachments.filter(a=>a.id!==id);});return result(true);},
    submitMessage() {
      const p=project(),s=read();if(!selectors.canSend(s,p))return result(false,'Envío no disponible');const d=clone(selectors.draft(s,p)),mode=s.ui.modeBySession[s.ui.selectedSessionId];
      update(n=>{const id=addMessage(n,p,'user',d.text);n.entities.messagesById[id].attachments=d.attachments;n.ui.draftsBySession[sessionIdFor(p)]={...emptyDraft(),requestedAllowWrite:d.requestedAllowWrite};});
      if(mode==='direct') {update(n=>{n.pending[`direct:${p}`]=true;});later(()=>update(n=>{addMessage(n,p,'leader','Respuesta directa simulada: he registrado tu solicitud. Puedes concretar criterios o continuar con otra pregunta.','leader');delete n.pending[`direct:${p}`];}));}
      else planning(p,d.text||'Analizar archivos adjuntos',d.requestedAllowWrite,(selectors.orchestration(s,p).revision||0)+1);
      return result(true);
    },
    requestRevision(text=selectors.draft(read()).text) {const p=project(),s=read(),o=selectors.orchestration(s,p),plan=selectors.currentPlan(s,p),d=clone(selectors.draft(s,p));if(!selectors.operational(s)||o.engineState!=='WAITING_APPROVAL'||o.busy||selectors.hasPending(s,p)||!plan||(!text.trim()&&d.requestedAllowWrite===plan.allowWrite))return result(false,'Revisión no disponible');update(n=>{addMessage(n,p,'user',text||'Solicito cambiar el permiso de escritura.');n.ui.draftsBySession[sessionIdFor(p)]={...emptyDraft(),requestedAllowWrite:d.requestedAllowWrite};});planning(p,`${plan.objective}\nAjustes: ${text}`,d.requestedAllowWrite,plan.revision+1);return result(true);},
    approvePlan(expected) {const p=project(),s=read(),plan=selectors.currentPlan(s,p);if(!selectors.canApprove(s,p))return result(false,'Aprobación no disponible');if(expected&&(expected.projectId!==p||expected.planId!==plan.id||expected.revision!==plan.revision||expected.allowWrite!==plan.allowWrite))return result(false,'Versión obsoleta: revisa el plan vigente');update(n=>{n.pending[`execute:${p}`]=true;Object.assign(n.orchestrationByProject[p],{engineState:'EXECUTING',busy:true,approvedRevision:plan.revision});addMessage(n,p,'user',`Apruebo el plan v${plan.revision}.`);});runNext(p);return result(true);},
    cancelPlan(){const p=project();if(!selectors.operational(read())||!['PLANNING','DEBATING','WAITING_APPROVAL','EXECUTING'].includes(selectors.orchestration(read(),p).engineState))return result(false,'Cancelación no disponible');stop();update(s=>Object.assign(s.orchestrationByProject[p],{engineState:'IDLE',busy:false,error:null}));return result(true);},
    editMessage(id,content){const m=read().entities.messagesById[id];if(!m||m.sessionId!==read().ui.selectedSessionId||m.role!=='user')return result(false,'Mensaje no editable');update(s=>{s.entities.messagesById[id].content=content;s.entities.messagesById[id].editedAt=new Date().toISOString();});return result(true);},
    deleteMessage(id){const m=read().entities.messagesById[id];if(!m||m.sessionId!==read().ui.selectedSessionId)return result(false,'Mensaje desconocido');update(s=>{delete s.entities.messagesById[id];s.entities.messageIdsBySession[m.sessionId]=s.entities.messageIdsBySession[m.sessionId].filter(x=>x!==id);s.entities.sessionsById[m.sessionId].messageIds=s.entities.messageIdsBySession[m.sessionId].slice();});return result(true);},
    async copyMessage(id){const m=read().entities.messagesById[id];if(!m)return result(false,'Mensaje desconocido');try{if(clipboard)await clipboard.writeText(m.content);return {ok:true,text:m.content};}catch{return result(false,'No se pudo copiar');}},
    loadFullMessage(id){return read().entities.messagesById[id]||null;},
    setMode(mode){const o=selectors.orchestration(read());if(!['swarm','direct'].includes(mode)||!['IDLE','COMPLETED'].includes(o.engineState)||selectors.hasPending(read(),project()))return result(false,'Modo no disponible');update(s=>{s.ui.modeBySession[s.ui.selectedSessionId]=mode;});return result(true);},
    configureAgent(id,config){const s=read(),a=s.entities.agentsById[id];if(!a)return result(false,'Agente desconocido');const model=config.model||a.configuredModel,effort=config.effort||a.configuredEffort,option=s.entities.modelCatalogByAgent[id].find(m=>m.slug===model);if(!option?.supportedEfforts.includes(effort))return result(false,'Modelo o esfuerzo no admitido');update(n=>{Object.assign(n.entities.agentsById[id],{configuredModel:model,configuredEffort:effort,provider:option.provider||a.provider});});return result(true);},
    configureRole(role,config){const a=Object.values(read().entities.agentsById).find(a=>a.assignedRole===role);return a?actions.configureAgent(a.id,config):result(false,'Rol desconocido');},
    setSimulatedOutcome(key,outcome){const t=read().entities.tasksByKey[key];if(!t||!['completed','failed','blocked'].includes(outcome)||selectors.orchestration(read()).engineState!=='WAITING_APPROVAL')return result(false,'Resultado no configurable');update(s=>{s.entities.tasksByKey[key].simulatedOutcome=outcome;});return result(true);},
    testModel(id){if(!read().entities.agentsById[id]||read().pending[`test:${id}:${project()}`])return result(false,'Prueba no disponible');const p=project();update(s=>{s.pending[`test:${id}:${p}`]=true;});later(()=>update(s=>{delete s.pending[`test:${id}:${p}`];s.entities.agentsById[id].modelTest={status:'passed',simulated:true,latencyMs:42,endpoint:s.entities.agentsById[id].provider==='LOCAL'?'http://127.0.0.1:11434':null};}));return result(true);},
    setPreferences(patch){const allowed={};if(['system','light','dark'].includes(patch.theme))allowed.theme=patch.theme;if(typeof patch.reducedMotion==='boolean')allowed.reducedMotion=patch.reducedMotion;if(['squad','chat','missions'].includes(patch.defaultView))allowed.defaultView=patch.defaultView;update(s=>Object.assign(s.ui.preferences,allowed));try{preferences?.save(read().ui.preferences);}catch{update(s=>{s.errors.preferences='No se pudieron guardar preferencias';});}return result(true);},
    openOverlay(overlay){const kinds=['sessionPicker','newProject','modelEffort','taskDetail','attachmentPreview','confirmCancel','confirmClear'];if(!overlay||!kinds.includes(overlay.type))return result(false,'Overlay desconocido');update(s=>{s.ui.overlay=clone(overlay);});return result(true);},
    closeOverlay(){update(s=>{s.ui.overlay=null;});},
    setConnection(status){if(!['connecting','online','reconnecting','offline'].includes(status))return result(false,'Conexión desconocida');stop();update(s=>{s.connection.status=status;s.connection.synchronized=false;});return result(true);},
    synchronize(){update(s=>{s.connection={status:'online',synchronized:true,lastReceivedAt:new Date().toISOString()};});return result(true);},
    dispose(){stop();disposed=true;adapter.dispose();}
  };
  return actions;
}
