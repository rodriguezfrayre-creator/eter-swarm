"use strict";
window.bindRemote = function (api) {
const $=id=>document.getElementById(id), form=$("sshHostForm");
let hosts=[], token=null, selected=null, stage="manual", revision=0, loadVersion=0;
const request=(path,body,method="POST")=>api("/api/remote"+path,
  {method,...(body?{body:JSON.stringify(body)}:{})});
function notice(t){$("sshNotice").textContent=t}
function invalidate(){
 revision++;token=null;$("sshReview").hidden=true;$("sshApprove").disabled=true;
 $("sshProposal").replaceChildren();$("sshProposal").hidden=true;
}
async function run(control,fn,byHost=true){
 const id=byHost?$("sshTarget").value:null;
 notice("");
 try{await api.guard(["ssh",control,id],()=>!byHost||$("sshTarget").value===id?control:null,fn)}
 catch(e){notice(e.message)}
 finally{$("sshApprove").disabled=!token;api.sync()}
}
async function load(){
 const version=++loadVersion, data=await request("",null,"GET");
 if(version!==loadVersion)return;
 hosts=data.hosts;
 const choice=$("sshTarget").value, agent=$("sshAgent").value;
 $("sshTarget").replaceChildren(new Option("Selecciona un equipo",""),...hosts.map(h=>new Option(h.name+" · "+h.user+"@"+h.host+" · "+(h.system==="linux"?"Linux":"Windows"),h.id)));
 $("sshAgent").replaceChildren(new Option("Selecciona un minion",""),...(data.agents||[]).map(a=>new Option(a.name+" · "+a.provider,a.id)));
 if(hosts.some(h=>h.id===choice))$("sshTarget").value=choice;
 if((data.agents||[]).some(a=>String(a.id)===agent))$("sshAgent").value=agent;
 $("sshEmpty").hidden=hosts.length>0;
}
document.querySelector('[data-settings-subtab="remote"]').addEventListener("click",()=>run('[data-settings-subtab="remote"]',load,false));
form.onsubmit=e=>{e.preventDefault();run("#sshHostForm [type=submit]",async()=>{
 const f=form.elements;
 const data={name:f.namedItem("name").value.trim(),host:f.host.value.trim(),user:f.user.value.trim(),port:Number(f.port.value),system:f.system.value,identity:f.identity.value.trim()};
 const snapshot=JSON.stringify([...new FormData(form)]), before=revision;
 const item=await request("",data);
 await load();
 if(before===revision){$("sshTarget").value=item.id;invalidate()}
 if(snapshot===JSON.stringify([...new FormData(form)])){form.reset();form.closest("details").open=false}
 notice("Equipo registrado. Revisa un diagnóstico para probar la conexión.");
},false)};
$("sshTarget").onchange=()=>{invalidate();$("sshOutput").textContent="";notice("")};
$("sshScript").oninput=invalidate;
$("sshIssue").oninput=invalidate;
$("sshAgent").onchange=invalidate;
$("sshDelete").onclick=()=>run("#sshDelete",async()=>{
 const id=$("sshTarget").value;if(!id)return notice("Selecciona un equipo.");
 if(!confirm("¿Quitar este equipo del registro de Swarm?"))return;
 await request("/"+id,null,"DELETE");if($("sshTarget").value===id)invalidate();await load();notice("Equipo retirado del registro.");
});
function destination(host){$("sshDestination").textContent=host.name+" · "+host.user+"@"+host.host+":"+host.port+" · "+host.system}
async function plan(action,assisted=false){
 const id=$("sshTarget").value;
 if(!id)return notice("Selecciona un equipo.");
 if(assisted&&(!$("sshAgent").value||!$("sshIssue").value.trim()))return notice("Elige un minion y describe el problema.");
 invalidate();
 const review=revision;
 const data={action,script:action==="command"?$("sshScript").value:""};
 if(assisted)Object.assign(data,{agent_id:Number($("sshAgent").value),issue:$("sshIssue").value.trim()});
 const d=await request("/"+id+"/plan",data);
 if(review!==revision||$("sshTarget").value!==id)return notice("La solicitud cambió. Vuelve a revisar la orden.");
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
$("sshDiagnose").onclick=()=>run("#sshDiagnose",()=>{$("sshApprove").hidden=false;return plan("diagnose")});
$("sshAssist").onclick=()=>run("#sshAssist",()=>{$("sshApprove").hidden=false;return plan("diagnose",true)});
$("sshPrepare").onclick=()=>run("#sshPrepare",()=>{$("sshApprove").hidden=false;return plan("command")});
$("sshApprove").onclick=()=>run("#sshApprove",async()=>{
 if(!token||selected!==$("sshTarget").value)return invalidate();
 const used=token, review=revision, id=selected;token=null;
 notice(stage==="diagnose"?"Obteniendo diagnóstico y consultando al minion…":stage==="repair"?"Ejecutando reparación y comprobando el resultado…":"Conectando y ejecutando…");
 const result=await request("/"+id+"/execute",{token:used});
 if(review!==revision||$("sshTarget").value!==id)return notice("Cambió la selección. Comprueba el resultado en el equipo anterior.");
 $("sshReview").hidden=true;
 if(result.results){
   const messages=[result.execution_status==="completed"?"Órdenes y verificación terminadas.":"La secuencia se detuvo. Revisa la salida antes de repetir cualquier orden.",...result.results.map(output)];
   if(result.evaluation)messages.push("Evaluación del minion · "+({resolved:"Problema resuelto según las evidencias",not_resolved:"Problema sin resolver",uncertain:"Resultado sin confirmar"}[result.evaluation.status]),result.evaluation.summary);
   if(result.analysis_error)messages.push("No se confirmó la evaluación. Revisa el equipo antes de continuar.");
   $("sshOutput").textContent=messages.join("\n\n");notice(result.execution_status==="completed"&&!result.analysis_error?
     "Operación terminada. Revisa la evaluación.":"No se confirmó toda la operación. Comprueba el equipo antes de repetir.");
 }else{
   $("sshOutput").textContent=output(result);notice(result.analysis_error||result.timed_out||result.exit_code!==0?
     "No se confirmó toda la operación. Comprueba el equipo antes de repetir.":"Orden terminada.");
   if(result.proposal){proposal(result);notice(result.repair_token?"Propuesta lista. Revisa y aprueba la reparación.":"El minion terminó el análisis.")}
 }
});
};
