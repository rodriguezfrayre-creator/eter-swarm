(() => {
  const panel = document.getElementById('view-fairy');
  const grid = document.getElementById('fairyRoster');
  const missions = document.getElementById('fairyMissions');
  const refresh = document.getElementById('fairyQuotaCheck');
  const note = document.getElementById('fairyOperationNote');
  const labels = {queued:'En cola',running:'En curso',done:'Lista',cancelled:'Cancelada',error:'Falló'};
  const el = (tag, text) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    return node;
  };
  let busy = false, loaded = false;
  function render(data) {
    grid.replaceChildren(...data.roster.map(unit => {
      const row = el('li'), line = el('div');
      line.append(el('strong',unit.name),el('span',unit.reason || 'Libre'));
      row.append(line);
      const value = pct => pct == null ? '—' : Math.round(pct)+'%';
      const usage = el('progress');
      usage.max = 100;
      usage.value = unit.primary || 0;
      usage.setAttribute('aria-label',unit.name+' · cuota de cinco horas disponible');
      usage.hidden = unit.primary == null;
      row.dataset.state = unit.reason ? 'pause':'ready';
      row.append(usage,el('small','5 h · '+value(unit.primary)+'   /   7 d · '+value(unit.weekly)));
      const modelName = unit.model || 'Modelo no disponible';
      const model=el('span',modelName.split('/').pop().replace('gpt-','GPT-'));
      model.title=modelName;
      row.append(model);
      return row;
    }));
    missions.replaceChildren(...data.jobs.slice(0,6).map(job => {
      const line = el('li');
      const name=data.roster.find(u=>u.slot===job.slot)?.name || 'Unidad '+job.slot;
      line.append(el('code', job.id),el('strong',name),el('span',job.project),el('span',job.mode==='write'?'Edición':'Consulta'),el('strong',labels[job.status] || job.status || 'Estado desconocido'));
      return line;
    }));
    if (!data.jobs.length) missions.append(el('li','No hay encargos recientes.'));
    const time = data.checked ? new Date(data.checked*1000).toLocaleTimeString('es-MX',{hour:'2-digit',minute:'2-digit'}) : '';
    note.textContent = (time ? 'Consultado a las '+time+' · ' : 'Pulsa Verificar cuotas para consultar Codex. ')+'OpenCode es una estimación.';
  }
  async function update(check=false) {
    if (busy || !panel.classList.contains('is-visible') || document.hidden) return;
    busy=true;
    if(check) {
      refresh.setAttribute('aria-busy','true');
      refresh.disabled=true;
      note.textContent='Consultando los perfiles de Codex…';
    }
    try {
      const response = await fetch(check ? '/api/fairy/quotas' : '/api/fairy/ops',
        {method:check?'POST':'GET', cache:'no-store'});
      if (!response.ok) throw new Error();
      render(await response.json());
      loaded=true;
    } catch {
      note.textContent='No se pudo consultar el Swarm. Vuelve a intentarlo.';
    } finally {
      refresh.removeAttribute('aria-busy');
      refresh.disabled=false;
      busy=false;
    }
  }
  new MutationObserver(()=>update(!loaded)).observe(panel,{attributes:true,attributeFilter:['class']});
  refresh.addEventListener('click',()=>update(true));
  document.addEventListener('visibilitychange',()=>update(!loaded));
  setInterval(()=>update(),20000);
  update(true);
})();
