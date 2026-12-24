/** Shared frontend vocabulary. All models and runtime events in this package are simulated.
 * @typedef {{id:string,projectId:string,title:string,messageIds:string[],currentPlanId:?string}} Session
 * @typedef {{id:string,projectId:string,revision:number,objective:string,allowWrite:boolean,leaderId:string,criticId:string,taskKeys:string[]}} Plan
 * @typedef {{entities:Object,orchestrationByProject:Object,connection:Object,ui:Object,pending:Object,errors:Object}} AppState
 * @typedef {{getState:Function,subscribe:Function,dispatch:Function}} Store
 * @typedef {{mount:Function,update:Function,destroy:Function}} ComponentLifecycle
 * Components receive read-only selector results and callbacks. They never import transport.
 * A replacement adapter exposes schedule(callback, delay), clear(handle), dispose().
 * Production transport must confirm mutations and snapshots before dispatching state changes.
 */
export const ENGINE_STATES = Object.freeze(['IDLE','PLANNING','DEBATING','WAITING_APPROVAL','EXECUTING','COMPLETED']);
export const PHASE_BY_STATE = Object.freeze({IDLE:1,PLANNING:2,DEBATING:2,WAITING_APPROVAL:2,EXECUTING:3,COMPLETED:4});
export const LOCAL_ENDPOINT = 'http://127.0.0.1:11434';
export const sessionIdFor = projectId => `session:${projectId}`;
export const taskKeyFor = (planId, revision, id) => `${planId}/${revision}/${id}`;
export const emptyDraft = () => ({text:'', attachments:[], requestedAllowWrite:false});
