"use strict";
(()=> {
const $=id=>document.getElementById(id), panel=$("subtab-settings-remote"), form=$("sshHostForm");
let hosts=[], token=null, selected=null, pending=false, stage="manual";
const request=async(path,body,method="POST")=>{
 const r=await fetch("/api/remote"+path,{method,headers:{"Content-Type":"application/json"},...(body?{body:JSON.stringify(body)}:{})});
 const d=await r.json();
 if(!r.ok)throw Error(Array.isArray(d.detail)?d.detail.map(e=>e.msg).join(" · "):d.detail||"No se pudo completar la solicitud");
 return d;
};
function notice(t){$("sshNotice").textContent=t}
function invalidate(){token=null;$("sshReview").hidden=true;$("sshApprove").disabled=true;$("sshProposal").replaceChildren();$("sshProposal").hidden=true}
function busy(value){pending=value;panel.querySelectorAll("button,input,select,textarea").forEach(b=>b.disabled=value);$("sshApprove").disabled=value||!token}
async function run(fn){if(pending)return;busy(true);notice("");try{await fn()}catch(e){notice(e.message)}finally{busy(false)}}
async function load(){
 const data=await request("",null,"GET");hosts=data.hosts;
 const choice=$("sshTarget").value, agent=$("sshAgent").value;
 $("sshTarget").replaceChildren(new Option("Selecciona un equipo",""),...hosts.map(h=>new Option(h.name+" · "+h.user+"@"+h.host+" · "+(h.system==="linux"?"Linux":"Windows"),h.id)));
 $("sshAgent").replaceChildren(new Option("Selecciona un minion",""),...(data.agents||[]).map(a=>new Option(a.name+" · "+a.provider,a.id)));
 if(hosts.some(h=>h.id===choice))$("sshTarget").value=choice;
 if((data.agents||[]).some(a=>String(a.id)===agent))$("sshAgent").value=agent;
 $("sshEmpty").hidden=hosts.length>0;
}
document.querySelector('[data-settings-subtab="remote"]').addEventListener("click",()=>run(load));
form.onsubmit=e=>{e.preventDefault();run(async()=>{
 const f=form.elements;
 const data={name:f.namedItem("name").value.trim(),host:f.host.value.trim(),user:f.user.value.trim(),port:Number(f.port.value),system:f.system.value,identity:f.identity.value.trim()};
 const item=await request("",data);
 await load();$("sshTarget").value=item.id;form.reset();form.closest("details").open=false;invalidate();notice("Equipo registrado. Revisa un diagnóstico para probar la conexión.");
})};
$("sshTarget").onchange=()=>{invalidate();$("sshOutput").textContent="";notice("")};
$("sshScript").oninput=invalidate;
$("sshIssue").oninput=invalidate;
$("sshAgent").onchange=invalidate;
$("sshDelete").onclick=()=>run(async()=>{
 const id=$("sshTarget").value;if(!id)return notice("Selecciona un equipo.");
 if(!confirm("¿Quitar este equipo del registro de Swarm?"))return;
 await request("/"+id,null,"DELETE");invalidate();await load();notice("Equipo retirado del registro.");
});
function destination(host){$("sshDestination").textContent=host.name+" · "+host.user+"@"+host.host+":"+host.port+" · "+host.system}
async function plan(action,assisted=false){
 const id=$("sshTarget").value;
 if(!id)return notice("Selecciona un equipo.");
 if(assisted&&(!$("sshAgent").value||!$("sshIssue").value.trim()))return notice("Elige un minion y describe el problema.");
 invalidate();
 const data={action,script:action==="command"?$("sshScript").value:""};
 if(assisted)Object.assign(data,{agent_id:Number($("sshAgent").value),issue:$("sshIssue").value.trim()});
 const d=await request("/"+id+"/plan",data);
 selected=id;token=d.token;stage=assisted?"diagnose":"manual";
 destination(d.host);
 $("sshEffect").textContent=d.effect;
 $("sshPreview").hidden=false;$("sshPreview").textContent=d.script;
 $("sshLogin").textContent=d.login_command;
 $("sshApprove").textContent=assisted?"Autorizar diagnóstico y análisis":"Aprobar y ejecutar en este equipo";
 $("sshReview").hidden=false;$("sshApprove").disabled=false;
 $("sshReview").scrollIntoView({block:"nearest"});
}
function proposal(result){
 const p=result.proposal, box=$("sshProposal");
 box.replaceChildren();box.hidden=false;
 const add=(tag,text,parent=box)=>{const node=document.createElement(tag);node.textContent=text;parent.append(node);return node};
 add("h5",p.summary);add("p",p.diagnosis);
 if(p.risks.length){add("h5","Riesgos y requisitos");const ul=add("ul","");p.risks.forEach(r=>add("li",r,ul))}
 if(p.status==="repair"){
   p.steps.forEach((s,i)=>{add("h5",(i+1)+". "+s.title);add("pre",s.script);add("p","Resultado esperado · "+s.expected)});
   add("h5","Verificación final");add("pre",p.verification.script);add("p","Resultado esperado · "+p.verification.expected);
 }
 $("sshPreview").hidden=true;
 $("sshEffect").textContent=p.status==="repair"?"Al aprobar se ejecutarán estas órdenes en este orden y después la verificación mostrada. Se detendrá la secuencia si una orden falla.":"No hay órdenes pendientes. Puedes aportar más datos y solicitar otro diagnóstico.";
 $("sshReview").hidden=false;stage="repair";
 token=result.repair_token||null;$("sshApprove").disabled=!token;$("sshApprove").hidden=!token;
 $("sshApprove").textContent="Aprobar reparación y verificación";
 $("sshReview").scrollIntoView({block:"start"});
}
function output(r){
 const status=r.timed_out?"Tiempo agotado. Estado remoto sin confirmar.":r.exit_code===0?"Orden finalizada correctamente.":"La orden terminó con código "+r.exit_code+".";
 return [r.title,status,r.notice,r.truncated?"Salida recortada a 64 KiB por canal.":"",r.stdout,r.stderr].filter(Boolean).join("\n\n");
}
$("sshDiagnose").onclick=()=>run(()=>{$("sshApprove").hidden=false;return plan("diagnose")});
$("sshAssist").onclick=()=>run(()=>{$("sshApprove").hidden=false;return plan("diagnose",true)});
$("sshPrepare").onclick=()=>run(()=>{$("sshApprove").hidden=false;return plan("command")});
$("sshApprove").onclick=()=>run(async()=>{
 if(!token||selected!==$("sshTarget").value)return invalidate();
 const used=token;token=null;$("sshApprove").disabled=true;
 notice(stage==="diagnose"?"Obteniendo diagnóstico y consultando al minion…":stage==="repair"?"Ejecutando reparación y comprobando el resultado…":"Conectando y ejecutando…");
 const result=await request("/"+selected+"/execute",{token:used});
 $("sshReview").hidden=true;
 if(result.results){
   const messages=[result.execution_status==="completed"?"Órdenes y verificación terminadas.":"La secuencia se detuvo. Revisa la salida antes de repetir cualquier orden.",...result.results.map(output)];
   if(result.evaluation)messages.push("Evaluación del minion · "+({resolved:"Problema resuelto según las evidencias",not_resolved:"Problema sin resolver",uncertain:"Resultado sin confirmar"}[result.evaluation.status]),result.evaluation.summary);
   if(result.analysis_error)messages.push(result.analysis_error);
   $("sshOutput").textContent=messages.join("\n\n");notice("Operación terminada. Revisa el resultado y la evaluación.");
 }else{
   $("sshOutput").textContent=output(result);notice(result.analysis_error||"Operación terminada.");
   if(result.proposal){proposal(result);notice(result.repair_token?"Propuesta lista. Revisa y aprueba la reparación.":"El minion terminó el análisis.")}
 }
});
})();
