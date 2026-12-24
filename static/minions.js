"use strict";
window.createMinions = function ({enterMinion, squadUnits, escapeHtml:esc, api, closeStudioDrawer, showToast, badge, openFocusSlot}) {
  const $ = id => document.getElementById(id);
  const panel=$("minionPanel"), body=$("minionBody"), notice=$("minionNotice");
  const action=(key,text,css="")=>`<button type="button" class="${css}" data-m-action="${key}">${text}</button>`;
  const date = seconds => new Date(seconds*1000).toLocaleString("es-MX",{dateStyle:"medium",timeStyle:"short"});
  const periods={once:"Una vez",daily:"Cada día",weekly:"Cada semana"};
  const status={done:"Completada",error:"Falló",running:"En curso",interrupted:"Interrumpida",pending:"Programada"};
  const post=(path,data)=>api("/api/minions/routines"+path,{method:"POST",body:JSON.stringify(data)});
  let sid, tab, version=0, data;
  function tell(msg=""){notice.hidden=!msg;notice.textContent=msg}
  function render() {
    const list = tab==="chats";
    const threads=data.threads.slice().sort((a,b)=>(b.updated_at||0)-(a.updated_at||0));
    const rows=list?threads.map(t=>action("thread:"+t.id,`
      <span><strong>${esc(t.title)}</strong><small>${t.count} ${t.count===1?"mensaje":"mensajes"} · ${date(t.updated_at)}</small></span>
      <span aria-hidden="true">${t.id===data.active?"Actual":"›"}</span>`,"mp-thread")).join(""):
      data.routines.map(r=>{
        const finished=r.repeat==="once" && r.at<=Date.now()/1000;
        const state=r.enabled?(r.status==="pending"?"Programada":status[r.status]):finished?status[r.status]:"En pausa";
        const detail=r.kind==="prompt"?"Consulta al minion":"Recordatorio";
        return `<article><div class="mp-line"><strong>${esc(r.title)}</strong><small>${state}</small></div>
          <small>${detail} · ${periods[r.repeat]}</small>
          ${r.prompt?"<p>"+esc(r.prompt)+"</p>":""}
          ${r.last_at?"<small>Última ejecución · "+date(r.last_at)+"</small>":""}
          ${!finished?"<small>"+(r.enabled?"Próxima":"Fecha")+" · "+date(r.at)+"</small>":""}
          <div class="mp-buttons">${action("thread:"+r.thread_id,"Abrir chat")}
          ${r.status==="running"?"":(!finished?action((r.enabled?"pause:":"resume:")+r.id,r.enabled?"Pausar":"Reanudar"):"")+action("delete:"+r.id,"Eliminar","mp-danger")}</div>
        </article>`;
      }).join("");
    const empty=list?"Aquí se guardarán tus conversaciones con "+esc(data.name)+".":"Programa un recordatorio o una consulta para "+esc(data.name)+".";
    body.innerHTML=`<div class="mp-line"><strong>${list?"Conversaciones":"Rutinas"} · ${list?threads.length:data.routines.length}</strong>
      ${action(list?"new":"form",list?"+ Nuevo chat":"+ Nueva rutina","mp-primary")}</div>
      ${rows||'<p class="mp-empty">'+empty+'</p>'}`;
  }
  async function load(section){
    const current=++version;
    tab=section;tell();
    panel.querySelectorAll("nav button").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.mAction===tab)));
    body.innerHTML="<p>Cargando…</p>";
    try{
      const id=sid;
      const result=await api("/api/minions/"+id,{key:["minion",id,section]},
        ()=>id===sid && api.byData("m-action",section));
      if(version!==current||!panel.open)return;
      data=result;render();
    }catch(e){if(current===version){tell(e.message);body.innerHTML=action("retry","Reintentar")}}
  }
  function open(id){
    const agent=squadUnits().find(s=>s.id===id);
    if(!agent)return;
    closeStudioDrawer();
    sid=id; data=null;
    $("minionTitle").textContent=agent.name;
    $("minionRole").textContent=agent.role;
    $("minionBadge").innerHTML=badge(agent);
    if(!panel.open)panel.showModal();
    load("chats");
  }
  function form(routine){
    version++;
    const dt=new Date(Date.now()+3600000);
    const local=new Date(+dt-dt.getTimezoneOffset()*60000).toISOString().slice(0,16);
    body.innerHTML=`<form id="mpForm">
      <label>Nombre ${routine?"":"(opcional)"}<input name="title" maxlength="100" ${routine?"required":""} placeholder="${routine?"Resumen de la semana":"Nueva conversación"}"></label>
      ${routine?`<label>Actividad<select name="kind"><option value="reminder">Recordatorio · sin consumir cuota</option>
        <option value="prompt">Consulta al minion · usa cuota</option></select></label>
        <label hidden id="mpInstruction">Instrucción<textarea name="prompt" rows="3" maxlength="4000" placeholder="Busca y resume las novedades de la semana. Incluye las fuentes."></textarea></label>
        <label>Fecha y hora local<input name="at" type="datetime-local" required value="${local}"></label>
        <label>Frecuencia<select name="repeat"><option value="once">Una vez</option><option value="daily">Cada día</option><option value="weekly">Cada semana</option></select></label>
        <small>Swarm debe estar encendido. El resultado llegará a un chat propio de esta rutina.</small>
        <small id="mpLimits" hidden>Solo lectura y búsqueda pública. Sin acceso a archivos, correo ni otros chats. No incluyas secretos.</small>`:""}
      <div class="mp-buttons">${action("back","Cancelar")}<button class="mp-primary" type="submit">${routine?"Programar":"Abrir chat"}</button></div>
    </form>`;
    const el=$("mpForm"), fields=el.elements;
    fields.title.focus();
    if(routine)fields.kind.onchange=()=>{
      const prompt=fields.kind.value==="prompt";
      $("mpInstruction").hidden=$("mpLimits").hidden=!prompt;
      fields.prompt.required=prompt;
    };
    el.onsubmit=e=>{e.preventDefault();run("form:"+tab,"#mpForm [type=submit]",async current=>{
      const values=Object.fromEntries(new FormData(el));
      if(!routine)return enter("",values.title.trim());
      if(!values.title.trim()||(values.kind==="prompt"&&!values.prompt.trim()))throw Error("Completa los campos de la rutina.");
      values.at=Date.parse(values.at)/1000;
      if(!(values.at>Date.now()/1000))throw Error("Elige una hora futura.");
      values.zone=Intl.DateTimeFormat().resolvedOptions().timeZone;
      if(values.kind!=="prompt")values.prompt="";
      await post("",{...values,agent_id:sid});if(current())await load("routines");
    })};
  }
  async function enter(thread,title){
    const previous=version;
    await enterMinion(sid,thread,title);
    if(previous===version)panel.close();
  }
  async function run(key,control,fn){
    const id=sid, previous=version;
    const current=()=>previous===version && panel.open;
    tell();
    try{await api.guard(["minion",id,key],()=>sid===id && control,()=>fn(current))}
    catch(e){if(current())tell(e.message);else showToast(e.message)}
  }
  document.addEventListener("click",e=>{
    const button=e.target.closest("[data-minion]");
    if(button)open(Number(button.dataset.minion));
  });
  panel.onclose=()=>{version++;data=null;body.replaceChildren()};
  panel.onclick=e=>{
    const key=e.target.closest("[data-m-action]")?.dataset.mAction;
    if(!key)return;
    const control=api.byData("m-action",key);
    const [op,id]=key.split(":");
    if(op==="close")return panel.close();
    if(op==="detail"){panel.close();return openFocusSlot(sid)}
    if(op==="chats"||op==="routines")return load(op);
    if(op==="retry"||op==="back")return load(tab);
    if(op==="new"||op==="form")return form(op==="form");
    if(op==="thread")return run(key,control,()=>enter(id));
    if(op==="delete"&&!confirm("¿Eliminar la rutina? Su historial se conservará."))return;
    run(key,control,async current=>{await post("/change",{agent_id:sid,id,action:op});if(current())await load("routines")});
  };
  return {open};
};
