import {LOCAL_ENDPOINT, emptyDraft, sessionIdFor, taskKeyFor} from '../contracts.js';
export function createFixtures() {
  const s={entities:{projectsById:{},sessionsById:{},messagesById:{},messageIdsBySession:{},agentsById:{},plansById:{},tasksByKey:{},modelCatalogByAgent:{}},orchestrationByProject:{},connection:{status:'online',synchronized:true,lastReceivedAt:null},ui:{route:{view:'squad'},selectedProjectId:'launch',selectedSessionId:sessionIdFor('launch'),draftsBySession:{},overlay:null,selectedTaskKey:null,selectedAgentId:null,tabs:{},scrollByRoute:{},pinnedBottomBySession:{},preferences:{theme:'system',reducedMotion:false,defaultView:'squad'},modeBySession:{}},pending:{},errors:{}};
  const catalog=[{slug:'auto',name:'Auto',supportedEfforts:['medium']},{slug:'qwen2.5-coder:7b',name:'Qwen 2.5 Coder 7B',provider:'LOCAL',endpoint:LOCAL_ENDPOINT,supportedEfforts:['low','medium','high']},{slug:'gpt-4.1',name:'GPT-4.1',provider:'API',supportedEfforts:['medium']}];
  for (const [id,role,name] of [['leader','leader','Astra · Leader'],['critic','critic','Crítico · calidad'],['worker','worker','Worker · implementación']]) {
    s.entities.agentsById[id]={id,code:id.toUpperCase(),provider:id==='worker'?'LOCAL':'API',displayName:name,authState:'simulated',runtimeState:'idle',assignedRole:role,configuredModel:id==='worker'?'qwen2.5-coder:7b':'gpt-4.1',configuredEffort:'medium',effectiveModel:null,effectiveEffort:null,reserved:false,quotas:{simulated:true,remaining:100}};
    s.entities.modelCatalogByAgent[id]=structuredClone(catalog);
  }
  const examples=[['launch','Portal de soporte','WAITING_APPROVAL'],['build','Buscador de documentos','EXECUTING'],['delivery','Informe de accesibilidad','COMPLETED'],['draft','Nueva idea','IDLE']];
  for (const [p,title,engineState] of examples) {
    const session=sessionIdFor(p), planId=`plan:${p}`;
    s.entities.projectsById[p]={id:p,name:title};
    s.entities.sessionsById[session]={id:session,projectId:p,title,messageIds:[],currentPlanId:engineState==='IDLE'?null:planId};
    s.entities.messageIdsBySession[session]=[]; s.ui.draftsBySession[session]=emptyDraft(); s.ui.modeBySession[session]='swarm';
    s.orchestrationByProject[p]={engineState,planId:engineState==='IDLE'?null:planId,revision:engineState==='IDLE'?0:1,allowWrite:false,busy:false,error:null,eventsByAgent:{}};
    if(engineState==='IDLE') continue;
    addMessage(s,p,'user',`Prepara ${title.toLowerCase()} con criterios verificables y sin modificar producción.`);
    addMessage(s,p,'leader','Paso 1/3 · Propongo inventariar requisitos, implementar un prototipo y validar resultados.','leader');
    addMessage(s,p,'critic','Paso 2/3 · Incluye accesibilidad por teclado y una alternativa cuando falten documentos.','critic');
    addMessage(s,p,'leader','Paso 3/3 · Incorporo ambos criterios y las dependencias. El plan queda pendiente de aprobación humana.','leader');
    const plan=makePlan(p,planId,1,`Preparar ${title.toLowerCase()}`,false); s.entities.plansById[planId]=plan.plan;
    Object.assign(s.entities.tasksByKey,plan.tasks);
    if(engineState==='EXECUTING') { s.entities.tasksByKey[plan.plan.taskKeys[0]].status='completed'; s.entities.tasksByKey[plan.plan.taskKeys[1]].status='running'; }
    if(engineState==='COMPLETED') { for(const k of plan.plan.taskKeys) s.entities.tasksByKey[k].status='completed'; addMessage(s,p,'leader','Entrega simulada: informe, prototipo y comprobaciones completados.','leader'); }
  }
  return s;
}
export function addMessage(s,p,role,content,agentId) {
  const session=sessionIdFor(p), id=`${session}:message:${(s.entities.messageIdsBySession[session]?.length || 0)+1}:${s.messageSequence=(s.messageSequence||0)+1}`;
  s.entities.messagesById[id]={id,projectId:p,sessionId:session,role,agentId,content,attachments:[],createdAt:new Date().toISOString(),truncated:false,delivery:'sent'};
  s.entities.messageIdsBySession[session].push(id); s.entities.sessionsById[session].messageIds.push(id); return id;
}
export function makePlan(p,id,revision,objective,allowWrite) {
  const instructions=['Inventariar requisitos y definir criterios de aceptación.','Construir un prototipo navegable y documentar decisiones.','Validar teclado, estados vacíos y resultados; preparar entrega.'];
  const tasks={}; const keys=instructions.map((_,i)=>taskKeyFor(id,revision,String(i+1)));
  instructions.forEach((instruction,i)=>{tasks[keys[i]]={key:keys[i],id:String(i+1),planId:id,revision,role:i===2?'critic':'worker',instruction,dependencyIds:i?[String(i)]:[],assignedAgentId:i===2?'critic':'worker',status:'queued',originalStatus:'PENDING',tools:i===0?['documentos (simulado)']:['editor (simulado)','pruebas (simulado)']};});
  return {plan:{id,projectId:p,revision,objective,allowWrite,leaderId:'leader',criticId:'critic',taskKeys:keys},tasks};
}
/** Timer boundary is injectable for deterministic tests; contains no fetch/socket/agent calls. */
export function createMockAdapter({schedule=setTimeout,clear=clearTimeout}={}) {
  const handles=new Set();
  return {schedule(callback,delay){let h; h=schedule(()=>{handles.delete(h);callback();},delay); handles.add(h); return h;},clear(h){clear(h);handles.delete(h);},dispose(){for(const h of handles) clear(h);handles.clear();}};
}
