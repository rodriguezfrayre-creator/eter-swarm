import {PHASE_BY_STATE, emptyDraft, sessionIdFor} from '../contracts.js';
export const orchestration = (s, p = s.ui.selectedProjectId) => s.orchestrationByProject[p];
export const phase = (s, p) => PHASE_BY_STATE[orchestration(s,p)?.engineState] || 1;
export const draft = (s, p = s.ui.selectedProjectId) => s.ui.draftsBySession[sessionIdFor(p)] || emptyDraft();
export const currentPlan = (s, p = s.ui.selectedProjectId) => s.entities.plansById[orchestration(s,p)?.planId];
export const operational = s => s.connection.status === 'online' && s.connection.synchronized;
export const hasPending = (s,p) => Object.keys(s.pending).some(k => k.endsWith(`:${p}`) && s.pending[k]);
export function canSend(s,p=s.ui.selectedProjectId) {
  const o=orchestration(s,p), d=draft(s,p);
  return Boolean(operational(s) && o && !o.busy && !hasPending(s,p) && ['IDLE','COMPLETED'].includes(o.engineState) && (d.text.trim() || d.attachments.length));
}
export function canApprove(s,p=s.ui.selectedProjectId) {
  const o=orchestration(s,p), plan=currentPlan(s,p), d=draft(s,p);
  return Boolean(operational(s) && plan && o.engineState==='WAITING_APPROVAL' && !o.busy && !hasPending(s,p) && o.revision===plan.revision && !d.text.trim() && !d.attachments.length && d.requestedAllowWrite===plan.allowWrite);
}
export const canCancel = (s,p=s.ui.selectedProjectId) => Boolean(operational(s) && orchestration(s,p) && !s.pending[`cancel:${p}`] && ['PLANNING','DEBATING','WAITING_APPROVAL','EXECUTING'].includes(orchestration(s,p).engineState));
export const visibleMessages = (s,session=s.ui.selectedSessionId) => (s.entities.messageIdsBySession[session] || []).map(id=>s.entities.messagesById[id]);
export function taskProgress(s,p=s.ui.selectedProjectId) {
  const tasks=(currentPlan(s,p)?.taskKeys || []).map(k=>s.entities.tasksByKey[k]);
  return {total:tasks.length, completed:tasks.filter(t=>t.status==='completed').length, running:tasks.filter(t=>t.status==='running').length, blocked:tasks.filter(t=>t.status==='blocked'||t.status==='failed').length};
}
export const effectiveModel = (s,id) => {const a=s.entities.agentsById[id]; return a?.runtimeState==='running' ? a.effectiveModel : a?.configuredModel;};
export function viewModel(s) {
  return {state:s, phase:phase(s), messages:visibleMessages(s), plan:currentPlan(s), progress:taskProgress(s), canSend:canSend(s), canApprove:canApprove(s), canCancel:canCancel(s)};
}
