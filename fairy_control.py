"""Fairy supervises a small queue of owner-requested jobs, independently of chat memory."""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import os
import secrets
import selectors
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path

from fastapi import HTTPException, Request

from fairy_jobs import Jobs

LOG = logging.getLogger(__name__)
LIVE = {}
ORDER = (4, 5, 2, 1, 7, 3)
NAMES = {1:'Astra',2:'Hoshimi',3:'Silver',4:'Stelle',5:'Bangboo',7:'OpenCode'}


def probe(sid, home, executable):
    """Account limit read only. No thread, prompts, or generated tokens."""
    try:
        with subprocess.Popen([executable,'app-server','--listen','stdio://'],
                env=dict(os.environ,CODEX_HOME=str(home)), cwd=home,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                bufsize=0) as p, selectors.DefaultSelector() as sel:
            def send(**data):
                p.stdin.write(json.dumps(data).encode()+b'\n')
            try:
                sel.register(p.stdout,selectors.EVENT_READ)
                send(id=1,method='initialize',params={'clientInfo':{'name':'swarm_quota','version':'1.0'}})
                end=time.monotonic()+9
                buf=b''
                while time.monotonic()<end and sel.select(max(0,end-time.monotonic())):
                    part=os.read(p.stdout.fileno(),65536)
                    if not part or len(buf)>2000000:
                        break
                    buf+=part
                    while b'\n' in buf:
                        line,buf=buf.split(b'\n',1)
                        obj=json.loads(line)
                        if obj.get('id')==1:
                            send(method='initialized')
                            send(id=2,method='account/rateLimits/read',params={})
                        if obj.get('id')==2:
                            raw=obj['result']['rateLimits']
                            q={'available':True,'unlimited':False,'source':'live','checked':time.time()}
                            for k in ('primary','secondary'):
                                v=raw[k]
                                q[k+'_used']=float(v['usedPercent'])
                                q[k+'_free']=max(0,100-q[k+'_used'])
                                q[k+'_resets_at']=v.get('resetsAt')
                            q['label']=f"5h: {q['primary_free']:.0f}% · 7d: {q['secondary_free']:.0f}%"
                            return q
            finally:
                if p.poll() is None:
                    p.terminate()
                    try: p.wait(1)
                    except subprocess.TimeoutExpired: p.kill()
    except (OSError,KeyError,TypeError,ValueError,subprocess.SubprocessError):
        pass
    return None


def live_quota(profile):
    q=LIVE.get(str(profile))
    if q and time.time()-q['checked'] < 300:
        return q.copy()


class Control:
    def __init__(self,hub,root,executable,profile,quota,recipe_busy):
        self.hub,self.root,self.exe=hub,root,executable
        self.profile,self.quota,self.busy=profile,quota,recipe_busy
        self.store=None
        self.lock=asyncio.Lock()
        self.check_lock=asyncio.Lock()
        self.last=0

    def start(self):
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        path=self.root/'fairy-jobs.sqlite'
        self.store=Jobs(path)
        path.chmod(0o600)

    def allowed(self,request):
        f=Path.home()/'.config/discord-fairy/swarm.key'
        if not f.is_file() or f.stat().st_mode & 0o077:
            return False
        key=f.read_text().strip()
        return bool(len(key)>=32 and secrets.compare_digest(key,request.headers.get('X-Fairy-Key','')))

    async def refresh(self, *, force=False):
        async with self.check_lock:
            if not force and time.time()-self.last < 90:
                return
            ids=[s['id'] for s in self.hub.config['slots'] if s['id'] in NAMES and s.get('provider')=='codex']
            def run():
                with concurrent.futures.ThreadPoolExecutor(2) as pool:
                    return list(pool.map(lambda sid:probe(sid,self.profile(sid),self.exe),ids))
            for sid,q in zip(ids,await asyncio.to_thread(run)):
                path=str(self.profile(sid))
                if q: LIVE[path]=q
                else: LIVE.pop(path,None)
            self.last=time.time()

    def roster(self):
        out=[]
        for s in self.hub.config['slots']:
            i=s['id']
            if i not in NAMES:continue
            rt=self.hub.runtimes[i]
            q=(self.quota(s,float(self.hub.config.get('opencode_go_monthly_usd') or 60))
               if i==7 else live_quota(self.profile(i))) or {}
            h,w=q.get('primary_free'),q.get('secondary_free')
            reason=''
            if s.get('reserved'):reason='reservado'
            elif not rt.auth.get('logged_in'):reason='sin sesión'
            elif rt.status=='running' or rt.cooldown_until>time.time():reason='ocupado'
            elif i==7 and self.busy():reason='recetas'
            elif q.get('available') is False or h is None or w is None:reason='sin verificar'
            elif h<20 or w<10 or q.get('monthly_free',100)<10:reason='cuota baja'
            out.append({'slot': i,'name': NAMES[i],'model': s.get('model') or 'auto',
                            'primary': h,'weekly': w,'estimated': i==7,'reason': reason})
        return out

    def overview(self):
        keys=('id','slot','status','project','mode','created','updated')
        return {'checked': self.last,'roster': self.roster(),
                    'jobs': [{k:j[k] for k in keys} for j in self.store.list(limit=12)] if self.store else []}

    def choose(self,ids,mode,prompt):
        slots=self.roster()
        available={r['slot']:r for r in slots if not r['reason'] and not (mode=='write' and r['slot']==7)}
        if ids:
            if any(i not in available for i in ids):
                raise HTTPException(409,'Agente ocupado, reservado, sin cuota verificada o incompatible con el modo.')
            return ids
        order=list(ORDER)
        import re
        for i,pattern in [(2,'interfaz|diseño|sekai'),(5,'rendimiento|linux|disco'),(1,'arquitectura|auditoría')]:
            if re.search(pattern,prompt.lower()):order.remove(i);order.insert(0,i);break
        for i in order:
            if i in available and available[i]['primary']>=30:return [i]
        raise HTTPException(409,'No hay una unidad libre con cuota suficiente.')

    async def submit(self,owner,channel,request_id,ids,mode,prompt,project):
        if mode not in ('read','write') or not 1<=len(prompt.strip())<=3000 or len(ids)>2 or len(ids)!=len(set(ids)) or (mode=='write' and len(ids)>1):
            raise HTTPException(400,'Usa hasta dos unidades para consulta y solo una para editar.')
        await self.refresh()
        async with self.lock:
            if project!=self.hub.active_project()['id']: raise HTTPException(409,'El proyecto activo cambió.')
            prev=[j for j in self.store.list(owner=owner,limit=80) if j['request_id'].startswith(request_id+'-')]
            if prev:return prev
            dest=self.choose(ids,mode,prompt)
            active=[j for j in self.store.pending() if j['status'] in ('queued','running')]
            if active and (mode=='write' or any(j['mode']=='write' or j['slot'] in dest for j in active)):
                raise HTTPException(409,'Ya hay trabajo pendiente en esa unidad o una edición en curso.')
            if len(active)+len(dest)>2:
                raise HTTPException(409,'Fairy ya tiene trabajo pendiente. Máximo dos encargos simultáneos.')
            result=[]
            for n,sid in enumerate(dest):
                job,_=self.store.create(owner,channel,f'{request_id}-{n}',project,sid,prompt,mode)
                result.append(job)
            return result

    def finish(self,j):
        rt=self.hub.runtimes[j['slot']]
        if rt.run_id==j['run_id']:
            state,answer=rt.status,rt.last_message
        else:
            row=None
            if (self.root/'swarm.db').exists():
                with closing(sqlite3.connect((self.root/'swarm.db').as_uri()+'?mode=ro',uri=True)) as db:
                    row=db.execute('SELECT status,last_message FROM runs WHERE run_id=? AND slot_id=?',
                                   (j['run_id'],j['slot'])).fetchone()
            if (not row or row[0]=='running') and time.time()-j['updated']<60:
                return
            state,answer=row or ('error','No se pudo confirmar el resultado tras reiniciar.')
            if state=='running':state='error'
        if state!='running':
            end={'done':'done','stopped':'cancelled'}.get(state,'error')
            self.store.update(j['id'],'running',status=end,result=(answer or '')[:30000])

    async def tick(self):
        async with self.lock:
            for j in self.store.pending():
                if j['status']=='running':
                    if j['run_id']:self.finish(j)
                    elif time.time()-j['updated']>20:
                        rt=self.hub.runtimes[j['slot']]
                        mission='fairy-'+j['id']
                        recovered=rt.run_id if getattr(rt,'mission_id',None)==mission else None
                        if not recovered and (self.root/'swarm.db').exists():
                            with closing(sqlite3.connect((self.root/'swarm.db').as_uri()+'?mode=ro',uri=True)) as db:
                                row=db.execute('SELECT run_id FROM runs WHERE mission_id=? AND slot_id=? AND project_id=?',
                                               (mission,j['slot'],j['project'])).fetchone()
                                recovered=row[0] if row else None
                        if recovered:
                            self.store.update(j['id'],'running',run_id=recovered)
                        elif time.time()-j['updated']>=60:
                            self.store.update(j['id'],'running',status='error',result='Interrupción, sin reenvío automático.')
                if j['status']!='queued':continue
                await self.refresh()
                sid=j['slot']
                if not self.store.update(j['id'],'queued',status='running'):continue
                try:
                    proj=self.hub.active_project()
                    if j['project']!=proj['id'] or time.time()-j['created']>300:
                        raise HTTPException(409,'Caducó el encargo o cambió el proyecto.')
                    self.choose([sid],j['mode'],j['prompt'])
                    prompt=j['prompt']
                    if j['request_id'].endswith('-1'):
                        prompt='Verifica de manera independiente, prioriza riesgos y pruebas. '+prompt
                    res=await self.hub.dispatch_slot(slot_id=sid, prompt=prompt, cwd=proj['cwd'],
                        sandbox='read-only' if j['mode']=='read' else 'workspace-write',
                        effort='low',auto_learn=False,allow_failover=False,mission_id='fairy-'+j['id'],
                        project_id=proj['id'],resume=False,use_worktree=False)
                    self.store.update(j['id'],'running',run_id=res['run_id'])
                except Exception as e:  # noqa: BLE001 - isolate failed jobs from the queue
                    LOG.warning('Fairy job %s rejected (%s)',j['id'],type(e).__name__)
                    self.store.update(j['id'],'running',status='error',result='Encargo detenido. Revisa proyecto, sesión y cuota.')

    async def loop(self):
        while True:
            try:await self.tick()
            except Exception as e:LOG.warning('Fairy queue: %s',type(e).__name__)  # noqa: BLE001 - isolate failed jobs from the queue
            await asyncio.sleep(3)

    async def cancel(self,owner,id):
        async with self.lock:
            j=self.store.get(id)
            if not j or j['owner']!=owner:raise HTTPException(404,'Misión desconocida.')
            if j['status']=='running':
                rt=self.hub.runtimes[j['slot']]
                if not j['run_id'] or j['run_id']!=rt.run_id or rt.status!='running':
                    raise HTTPException(409,'Ya no se está ejecutando esa misión.')
                await self.hub.stop_slot(j['slot'])
            if j['status'] not in ('queued','running'):raise HTTPException(409,'Ya terminó.')
            self.store.update(id,j['status'],status='cancelled',notified=1)
            return {'ok':True}


def register(app,ctrl):
    @app.get('/api/fairy/ops')
    async def overview():
        return await asyncio.to_thread(ctrl.overview)

    @app.post('/api/fairy/quotas')
    async def quotas():
        await ctrl.refresh()
        return await asyncio.to_thread(ctrl.overview)

    @app.post('/api/fairy/control')
    async def private(request: Request):
        if not ctrl.allowed(request):raise HTTPException(403,'Solo puente local.')
        obj=await request.json()
        op=obj.get('op')
        owner=str(obj.get('owner',''))
        if not owner.isdecimal():raise HTTPException(400,'Falta propietario.')
        if op=='idle':
            return {'idle':not ctrl.hub.coordinator.jobs and not any(rt.status=='running' for rt in ctrl.hub.runtimes.values())
                    and not any(j['status'] in ('queued','running') for j in ctrl.store.pending())}
        if op=='quota':
            await ctrl.refresh()
            return {'roster': ctrl.roster(),'project': ctrl.hub.active_project()['id']}
        if op=='submit':
            raise HTTPException(409, "La delegación requiere aprobación en el chat del IA Leader.")
        if op=='cancel':return await ctrl.cancel(owner,obj['id'])
        if op=='list':return {'jobs':ctrl.store.list(owner,8)}
        if op=='pending':return {'jobs':[j for j in ctrl.store.pending() if j['owner']==owner and j['status'] in ('done','error','cancelled')]}
        if op=='ack':
            j=ctrl.store.get(obj['id'])
            if j and j['owner']==owner and j['status'] in ('done','error','cancelled'):
                return {'ok':ctrl.store.update(j['id'],j['status'],notified=1)}
        raise HTTPException(400,'Operación inválida.')
