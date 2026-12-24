"""Content-free per-attempt provider usage, attributed by the orchestrator."""
from __future__ import annotations
import asyncio
import contextvars
import json
import logging
import time
import uuid
from contextlib import contextmanager
import db

log = logging.getLogger(__name__)
_current = contextvars.ContextVar('swarm_usage_call', default=None)
METRICS = ('input_tokens', 'cached_input_tokens', 'cache_write_input_tokens',
           'output_tokens', 'reasoning_output_tokens')
PHASES = {'planning', 'review', 'consolidation', 'revision', 'execution', 'synthesis', 'chat', 'research'}


def phase(flow, system, data, worker):
    if worker:
        return 'execution'
    if flow.get('_usage_phase') in PHASES:
        return flow['_usage_phase']
    if flow.get('chatting'):
        return 'chat'
    if system.lstrip().startswith('Eres el IA Crítico'):
        return 'review'
    return {'PLANNING': 'planning', 'DEBATING': 'consolidation',
            'WAITING_APPROVAL': 'revision', 'COMPLETED': 'synthesis'}.get(data.get('phase'), 'chat')


@contextmanager
def scope(flow, sid, stage, compaction_saved_bytes=0):
    value = {'call_id': uuid.uuid4().hex[:16], 'agent_id': sid, 'phase': stage,
             'compaction_saved_bytes': compaction_saved_bytes,
             'project_id': flow.get('project_id', ''), 'revision': flow.get('revision', 0),
             'task_id': flow.get('_usage_task_id'),
             'mission_id': flow.get('chat_turn') or flow.get('mission_id') or
                           (flow.get('plan') or {}).get('plan_id'), 'attempt': 0}
    token = _current.set(value)
    try:
        yield
    finally:
        _current.reset(token)


def trace():
    current = _current.get() or {}
    return {k: current.get(k) for k in ('project_id', 'mission_id', 'phase')}


def _count(value):
    return value if type(value) is int and value >= 0 else None


class Attempt:
    def __init__(self, provider, model, effort, system, payload, image_count=0):
        self.context = _current.get()
        self.start = time.monotonic()
        self.usage = {k: None for k in METRICS}
        self.details = {'provider': provider, 'model': str(model or 'Auto')[:120],
                        'effort': str(effort or '')[:24], 'system_bytes': len(system.encode()),
                        'payload_bytes': len(payload.encode()), 'image_count': image_count,
                        'input_semantics': 'provider_reported', 'reported': False}
        if self.context is not None:
            self.context['attempt'] += 1
            self.number = self.context['attempt']

    def report(self, usage):
        for k in METRICS:
            self.usage[k] = _count(usage.get(k))
        self.details['reported'] = any(v is not None for v in self.usage.values())
        self.details['partial_metrics'] = [k for k in usage.get('_partial_metrics', []) if k in METRICS]

    def claude_chunk(self, chunk):
        # Keep completed-message usage if a streaming call is interrupted.
        # The final result aggregate replaces these partial subtotals.
        if getattr(self, '_claude_final', False):
            return
        buffer = getattr(self, '_claude_buffer', b'') + chunk
        if len(buffer) > 2 * 1024 * 1024:
            self._claude_buffer = b''
            return
        lines = buffer.split(b'\n')
        self._claude_buffer = lines.pop()
        for line in lines:
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(event, dict):
                continue
            if event.get('type') == 'result':
                usage = claude_usage(event)
                if usage:
                    self.report(usage)
                    self._claude_final = True
                continue
            message = event.get('message')
            if event.get('type') != 'assistant' or not isinstance(message, dict) or not isinstance(message.get('id'), str):
                continue
            messages = getattr(self, '_claude_messages', {})
            usage = claude_usage(message)
            if not usage:
                continue
            messages[message['id']] = usage
            self._claude_messages = messages
            total = {}
            for key in METRICS:
                values = [_count(u.get(key)) for u in messages.values()]
                known = [n for n in values if n is not None]
                total[key] = sum(known) if known else None
            total['_partial_metrics'] = [k for k in METRICS if total[k] is not None]
            self.report(total)

    def finish(self, status):
        if self.context is None or not self.context.get('mission_id'):
            return
        data = dict(self.details, **self.usage,
                    call_id=self.context['call_id'], agent_id=self.context['agent_id'],
                    project_id=self.context['project_id'], phase=self.context['phase'],
                    attempt=self.number, status=status,
                    compaction_saved_bytes=self.context.get('compaction_saved_bytes', 0),
                    duration_ms=round((time.monotonic()-self.start)*1000))
        try:
            db.append_mission_event(self.context['mission_id'], self.context['revision'],
                                    'model_usage', self.context.get('task_id'), data)
        except Exception:
            log.warning('No se pudo guardar el uso del proveedor')


@contextmanager
def attempt(provider, model, effort, system, payload, image_count=0):
    meter = Attempt(provider, model, effort, system, payload, image_count)
    status = 'ok'
    try:
        yield meter
    except BaseException as exc:
        status = 'cancelled' if isinstance(exc, asyncio.CancelledError) else 'error'
        raise
    finally:
        meter.finish(status)


def read_events(stream, provider):
    """Codex is cumulative within its fresh CLI; OpenCode reports per step.

    Keep provider-native input/output semantics; reasoning is a separate metric,
    never added to output. Missing fields stay unknown, including missing cache.
    """
    current = {k: None for k in METRICS}
    seen = set()
    steps = 0
    counts = {k: 0 for k in METRICS}
    stream.seek(0)
    while True:
        line = stream.readline(16 * 1024 * 1024 + 1)
        if not line:
            break
        if len(line) > 16 * 1024 * 1024:
            # Discard an oversized event without treating a fragment as JSON.
            while line and not line.endswith(b'\n'):
                line = stream.readline(65536)
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        if provider == 'codex' and event.get('type') == 'turn.completed':
            usage = event.get('usage')
            if isinstance(usage, dict):
                for k in METRICS:
                    n = _count(usage.get(k))
                    if n is not None:
                        current[k] = max(current[k] or 0, n)
        elif provider == 'opencode' and event.get('type') == 'step_finish':
            part = event.get('part')
            if not isinstance(part, dict):
                continue
            key = (event.get('sessionID'), part.get('id'))
            if part.get('id') and key in seen:
                continue
            if part.get('id'):
                seen.add(key)
            steps += 1
            usage = part.get('tokens')
            if not isinstance(usage, dict):
                continue
            cache = usage.get('cache') if isinstance(usage.get('cache'), dict) else {}
            values = dict(input_tokens=usage.get('input'), output_tokens=usage.get('output'),
                          reasoning_output_tokens=usage.get('reasoning'),
                          cached_input_tokens=cache.get('read'), cache_write_input_tokens=cache.get('write'))
            for k, v in values.items():
                n = _count(v)
                if n is not None:
                    current[k] = (current[k] or 0) + n
                    counts[k] += 1
    partial = [k for k in METRICS if 0 < counts[k] < steps]
    if partial:
        current['_partial_metrics'] = partial
    return current


@contextmanager
def capture(stream, provider, model, effort, system, payload, image_count=0):
    with attempt(provider, model, effort, system, payload, image_count) as meter:
        try:
            yield meter
        finally:
            try:
                meter.report(read_events(stream, provider))
            except (OSError, ValueError):
                # Telemetry must never fail or replay an actual task.
                pass


def claude_usage(reply):
    raw = reply.get('usage')
    if not isinstance(raw, dict):
        return {}
    return dict(input_tokens=raw.get('input_tokens'), output_tokens=raw.get('output_tokens'),
                cached_input_tokens=raw.get('cache_read_input_tokens'),
                cache_write_input_tokens=raw.get('cache_creation_input_tokens'))


def summary(project_id=None, mission_id=None):
    where = ["event='model_usage'"]
    args = []
    if mission_id is not None:
        where.append('mission_id=?');args.append(mission_id)
    groups = {}
    with db._conn() as con:
        rows = con.execute('SELECT details_json FROM mission_events WHERE '+' AND '.join(where), args)
        for row in rows:
            try:
                d = json.loads(row['details_json'])
            except (ValueError, TypeError):
                continue
            if project_id is not None and d.get('project_id') != project_id:
                continue
            stage = d.get('phase')
            if stage not in PHASES:
                continue
            key = (stage, d.get('provider', 'unknown'))
            g = groups.setdefault(key, dict(phase=stage, provider=key[1], attempts=0,
                failed_attempts=0, measured_attempts=0, duration_ms=0, payload_bytes=0,
                compaction_saved_bytes=0, metric_coverage={k: 0 for k in METRICS},
                **{k: None for k in METRICS}))
            g['attempts'] += 1
            g['failed_attempts'] += d.get('status') != 'ok'
            g['measured_attempts'] += d.get('reported') is True
            for k in ('duration_ms', 'payload_bytes', 'compaction_saved_bytes'):
                g[k] += _count(d.get(k)) or 0
            for k in METRICS:
                n = _count(d.get(k))
                if n is not None:
                    g[k] = (g[k] or 0) + n
                    g['metric_coverage'][k] += k not in d.get('partial_metrics', [])
    return {'groups': list(groups.values()), 'semantics': 'provider_reported',
            'note': 'Entrada nativa por proveedor; caché y razonamiento se muestran separados. No sumar razonamiento a salida. null significa sin dato. Solo llamadas registradas desde la actualización.'}
