"use strict";
window.createAgentAccounts = function({api, units, showToast}) {
  const groups = {
    cli: {
      codex: ["Codex", "Perfil independiente. Guarda y abre Iniciar sesión en la PC para vincular otra cuenta.", "Automático"],
      claude: ["Claude Code", "Usa la sesión de Claude Code de esta PC. Los chats y las rutinas son independientes.", "Predeterminado de Claude"],
      opencode: ["OpenCode Go", "Usa la sesión de OpenCode Go de esta PC. Para cambiarla, usa opencode auth login.", "opencode-go/…"]
    },
    api: {
      openai: ["OpenAI", "Envía los mensajes de este minion a OpenAI. El proveedor puede cobrar por el uso.", "ID del modelo"],
      openrouter: ["OpenRouter", "Envía los mensajes a OpenRouter y al proveedor del modelo. Puede tener costo.", "proveedor/modelo"]
    },
    local: {
      "ollama-local": ["Ollama", "Usa el servidor de esta PC en el puerto 11434. No lo inicia automáticamente.", "Modelo instalado"],
      lmstudio: ["LM Studio", "Usa el servidor de esta PC en el puerto 1234. Actívalo primero en LM Studio.", "Modelo cargado"]
    }
  };
  const $=id=>document.getElementById(id);
  const modal=$("accountDialog"), form=$("accountForm"), fields=form.elements;
  const {kind,connector,model,key,enabled}=fields;
  let agent=null, generation=0;
  const message=text=>{$("agentMessage").textContent=text};
  const label=id=>Object.values(groups).find(g=>g[id])?.[id][0] || id;
  function describe(){
    const info=groups[kind.value][connector.value], apiKey=kind.value==="api";
    model.required=kind.value!=="cli";
    model.placeholder=info[2];
    $("modelCaption").textContent=model.required?"Modelo":"Modelo (opcional)";
    key.value="";key.required=apiKey&&!agent;key.disabled=!apiKey;
    key.placeholder=agent?"En blanco conserva la clave actual":"Clave de tu cuenta";
    $("agentSecret").hidden=!apiKey;
    $("agentHint").textContent=info[1]+(apiKey?" La clave se guarda en un archivo privado en esta PC.":"");
    $("agentLogin").hidden=!agent||!["codex","claude"].includes(connector.value);
    message("");
  }
  function providers(){
    connector.replaceChildren(...Object.entries(groups[kind.value]).map(([id,value])=>new Option(value[0],id)));
    model.value="";describe();
  }
  kind.onchange=providers;
  connector.onchange=()=>{model.value="";describe()};
  function open(item=null){
    generation++;
    agent=item;form.reset();
    $("accountHeading").textContent=item?"Cuenta de "+item.name:"Agregar agente";
    $("accountSave").textContent=item?"Guardar cambios":"Agregar agente";
    $("accountIdentity").hidden=!!item;
    for(const field of $("accountIdentity").querySelectorAll("input"))field.disabled=!!item;
    kind.disabled=connector.disabled=!!item;
    $("agentActive").hidden=$("agentChecks").hidden=!item;
    kind.value=item?Object.keys(groups).find(k=>groups[k][item.connector]):"cli";
    providers();
    if(item){connector.value=item.connector;describe();model.value=item.model;enabled.checked=item.enabled;fields.missions.checked=!!item.missions}
    modal.showModal();
    modal.scrollTop=0;
    if(!item)fields.namedItem("name").focus();
  }
  async function run(control, action){
    const id=agent?.id, version=generation;
    const current=()=>version===generation && modal.open;
    message("");
    try{
      await api.guard([control,id],()=>agent?.id===id && $(control),()=>action(current));
    }catch(e){if(current())message(e.message);else showToast(e.message)}
  }
  modal.addEventListener("close",()=>{generation++;key.value=""});
  modal.querySelectorAll("[data-dismiss]").forEach(b=>b.onclick=()=>modal.close());
  $("agentLogin").onclick=()=>run("agentLogin",async current=>{
    await api(agent.connector==="claude"?"/api/chat/claude/login":"/api/agents/"+agent.id+"/login",{method:"POST"});
    if(current())message("Termina el inicio de sesión en la PC. Después pulsa Verificar conexión.");
  });
  $("agentVerify").onclick=()=>run("agentVerify",async current=>{
    if(model.value!==agent.model||key.value)return message("Guarda los cambios antes de verificar la conexión.");
    message("Verificando…");
    const r=await api("/api/agents/"+agent.id+"/verify",{method:"POST"});
    if(current())message(r.connected?(kind.value==="cli"?"Sesión vinculada.":"Servidor disponible y modelo encontrado."):"Revisa la sesión o el identificador del modelo.");
  });
  form.onsubmit=e=>{
    e.preventDefault();
    run("accountSave",async current=>{
      const data=agent?{enabled:enabled.checked}:{connector:connector.value};
      if(!agent)for(const k of ["name","handle","role"])data[k]=fields.namedItem(k).value.trim();
      data.model=model.value.trim();data.missions=fields.missions.checked;
      const headers={"Content-Type":"application/json"};
      if(!key.disabled&&key.value.trim())headers["X-Agent-Key"]=key.value.trim();
      const r=await api(agent?"/api/agents/"+agent.id+"/connection":"/api/agents",{method:agent?"PATCH":"POST",headers,body:JSON.stringify(data)});
      if(!current())return;
      key.value="";
      if(!agent&&connector.value==="codex"){
        open(r.slot);message("Agente creado. Vincula su cuenta para empezar.");
      }else{
        modal.close();showToast(agent?"Cuenta actualizada":"Agente agregado a Mis minions");
      }
    });
  };
  document.addEventListener("click",e=>{
    const target=e.target.closest("[data-agent-add],[data-agent-account]");
    if(!target)return;
    open(target.hasAttribute("data-agent-add")?null:units().find(s=>s.id===Number(target.dataset.agentAccount)));
  });
  return {label,open};
};
