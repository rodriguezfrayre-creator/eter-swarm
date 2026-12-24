const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../static/app.js'), 'utf8');
const fragment = source.slice(source.indexOf('  let phaseUsageProject = null;'), source.indexOf('  function renderQuotas() {'));
function setup(api) {
  const nodes = Object.fromEntries(['phaseUsageRows', 'phaseUsageStatus', 'refreshPhaseUsage', 'phaseUsagePanel'].map(k => [k, {innerHTML:'', textContent:'', addEventListener(){}}]));
  const ctx = vm.createContext({api, state:{data:{active_project:{id:'p'}}},
    document:{getElementById:k=>nodes[k]}, encodeURIComponent,
    escapeHtml: s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')});
  vm.runInContext(fragment, ctx);
  return {nodes, ctx, refresh:()=>vm.runInContext('refreshPhaseUsage()',ctx)};
}
test('unknown counts stay unknown and provider text is escaped', async()=>{
  const kit=setup(async()=>({groups:[{phase:'review',provider:'<private>',attempts:1,failed_attempts:0,measured_attempts:0,
    input_tokens:null,cached_input_tokens:null,cache_write_input_tokens:null,output_tokens:null,reasoning_output_tokens:null}]}));
  await kit.refresh();
  assert.match(kit.nodes.phaseUsageRows.innerHTML,/—/);
  assert.match(kit.nodes.phaseUsageRows.innerHTML,/&lt;private&gt;/);
  assert.doesNotMatch(kit.nodes.phaseUsageRows.innerHTML,/<private>/);
});
test('partial zero is visibly marked rather than presented as a complete total',async()=>{
  const kit=setup(async()=>({groups:[{phase:'execution',provider:'opencode',attempts:2,failed_attempts:1,measured_attempts:1,
    input_tokens:30,cached_input_tokens:0,cache_write_input_tokens:null,output_tokens:10,reasoning_output_tokens:null,
    metric_coverage:{input_tokens:2,cached_input_tokens:0,output_tokens:1}}]}));
  await kit.refresh();
  assert.match(kit.nodes.phaseUsageRows.innerHTML,/0\* \/ —/);
  assert.match(kit.nodes.phaseUsageRows.innerHTML,/10\*/);
});
test('a stale project response cannot overwrite the current project',async()=>{
  const pending=[];const kit=setup(()=>new Promise(resolve=>pending.push(resolve)));
  const first=kit.refresh();kit.ctx.state.data.active_project.id='other';const second=kit.refresh();
  pending[1]({groups:[]});await second;
  pending[0]({groups:[{phase:'review',provider:'stale'}]});await first;
  assert.doesNotMatch(kit.nodes.phaseUsageRows.innerHTML,/stale/);
});
test('network error is visible without replacing counts with zero',async()=>{
  const kit=setup(async()=>{throw new Error('offline')});await kit.refresh();
  assert.match(kit.nodes.phaseUsageStatus.textContent,/No se pudo/);
  assert.equal(kit.nodes.phaseUsageRows.innerHTML,'');
});
