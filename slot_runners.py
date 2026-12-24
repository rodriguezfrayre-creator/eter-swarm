"""Provider execution runners (Ollama/Fairy, OpenCode, Codex) extracted from server.py."""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any


def parse_codex_jsonl(raw: str) -> tuple[dict[str, Any], dict[str, Any]]:
    now = time.time()
    meta: dict[str, Any] = {}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {"ts": now, "kind": "stdout", "text": raw}, meta

    ev_type = str(obj.get("type", "event"))
    if isinstance(obj.get("model"), str):
        meta["model"] = obj["model"]
    if isinstance(obj.get("thread_id"), str):
        meta["thread_id"] = obj["thread_id"]
    item = obj.get("item") if isinstance(obj.get("item"), dict) else None

    if item:
        itype = item.get("type", "")
        if itype in ("agent_message", "message"):
            text = item.get("text") or ""
            if not text and isinstance(item.get("content"), list):
                text = "\n".join(c.get("text", "") for c in item["content"] if isinstance(c, dict))
            return {"ts": now, "kind": "assistant", "text": text or raw}, meta
        if itype == "reasoning":
            return {"ts": now, "kind": "reasoning", "text": item.get("text", "")}, meta
        if itype in ("command_execution", "tool_call"):
            cmd = item.get("command") or item.get("name") or itype
            status = item.get("status", "")
            return {"ts": now, "kind": "tool", "text": f"{cmd} [{status}]".strip()}, meta
        if itype == "file_change":
            changes = item.get("changes") or []
            paths = ", ".join(c.get("path", "") for c in changes if isinstance(c, dict))
            return {"ts": now, "kind": "file", "text": f"Archivos: {paths or 'actualizados'}"}, meta

    if ev_type == "error":
        return {"ts": now, "kind": "stderr", "text": obj.get("message") or raw}, meta
    if ev_type == "turn.completed":
        usage = obj.get("usage") or {}
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        meta["usage"] = {"input_tokens": in_tok, "output_tokens": out_tok}
        return {"ts": now, "kind": "system", "text": f"Uso acumulado de conversación (in:{in_tok} · out:{out_tok} tokens)"}, meta
    return {"ts": now, "kind": "event", "text": ev_type}, meta


async def run_ollama(
    srv: Any,
    hub: Any,
    rt: Any,
    scfg: dict[str, Any],
    prompt: str,
    eff_cwd: Path,
    model: str,
    project_id: str,
    effort: str = "medium",
    web_mode: str = "auto",
    auto_learn: bool = True,
    cognitive_mode: str = "auto",
    raw_user_query: str = "",
    images: list[str] | None = None,
) -> None:
    loop = asyncio.get_running_loop()
    q = asyncio.Queue()
    stopped = threading.Event()
    run_id = rt.run_id
    # Bound callbacks waiting for the event loop as well as queued chunks.
    capacity = threading.Semaphore(128)

    def enqueue(item):
        if threading.current_thread() is not loop_thread:
            while not capacity.acquire(timeout=0.2):
                if stopped.is_set():
                    return
        if not stopped.is_set():
            loop.call_soon_threadsafe(q.put_nowait, item)

    loop_thread = threading.current_thread()

    async def _emit_tool(msg: str) -> None:
        if stopped.is_set() or rt.run_id != run_id:
            return
        ev = {"ts": time.time(), "kind": "tool", "text": msg}
        rt.record_event(ev)
        await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

    def _emit_tool_threadsafe(msg: str) -> None:
        if not stopped.is_set() and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(_emit_tool(msg), loop)

    query_for_tools = (raw_user_query or prompt).strip()
    cmd, cmd_body = srv.cognitive_ops.parse_cognitive_command(query_for_tools)

    # Fast path: /regla <lección> saves an ACE procedural rule directly into Fairy's Brain
    if cmd == "rule" and cmd_body:
        entry = hub.save_consolidated_knowledge(
            topic=f"Regla ACE: {cmd_body[:80]}",
            summary=cmd_body,
            sources=[],
            tags="regla,ace,fairy",
            origin="ace-rule",
        )
        rt.learned_entry_id = entry["id"]
        rt.cognitive_mode = "ACE Regla"
        rt.last_message = f"Regla procedural guardada en mi memoria (`KNOWLEDGE.md`, v{entry['revisions']}):\n\n> {cmd_body}\n\nLa aplicaré automáticamente en futuras respuestas."
        rt.status = "done"
        rt.exit_code = 0
        return

    # 1. Resolve 2026 Cognitive Mode (AdaMEM / AutoThink)
    eff_mode = srv.cognitive_ops.resolve_cognitive_mode(query_for_tools, requested_mode=cognitive_mode, web_mode=web_mode)
    mode_labels = {"fast": "Rápido", "reflect": "Reflexión (Crítico)", "deep": "Deep Research"}
    rt.cognitive_mode = mode_labels.get(eff_mode, eff_mode)

    # 2. Recall persistent A-MEM + ACE knowledge
    all_knowledge = srv.db.list_knowledge_entries(60)
    recalled = srv.web_ops.recall_knowledge(all_knowledge, query_for_tools, limit=4)

    # 3. rStar Safe Python Math Verifier
    extra_tools_blocks: list[str] = []
    math_hits = srv.cognitive_ops.verify_safe_math(query_for_tools)
    if math_hits:
        await _emit_tool("Verificador Python (rStar): " + ", ".join(f"{m['expr']} = {m['result']}" for m in math_hits))
        extra_tools_blocks.append(
            "[VERIFICADOR PYTHON (rStar) · Cálculos exactos verificados]\n"
            + "\n".join(f"- `{m['expr']}` = **{m['result']}**" for m in math_hits)
        )

    # 4. SmallCode / smolagents Compound Local Repo Inspector + Artisanal PDF Library (FTS5)
    if srv.cognitive_ops.should_inspect_repo(query_for_tools):
        await _emit_tool(f"Herramienta Repo Local: inspeccionando {eff_cwd.name}...")
        repo_ctx = await loop.run_in_executor(None, srv.cognitive_ops.inspect_repo_context, str(eff_cwd), query_for_tools)
        if repo_ctx.get("used"):
            extra_tools_blocks.append(repo_ctx["summary"])
            rt.cognitive_mode += " + Repo"

    lib_hits = srv.db.search_library_chunks(query_for_tools, limit=4)
    if lib_hits:
        doc_names = sorted({h["doc_name"] for h in lib_hits})
        await _emit_tool(f"Biblioteca PDF/Docs: {len(lib_hits)} pasaje(s) en {', '.join(doc_names[:2])}")
        extra_tools_blocks.append(srv.pdf_ops.format_library_context(lib_hits))
        rt.cognitive_mode += " + PDF"

    # 5. Web Research: Deep Research (TTD-DR) vs Fast Web Lookup
    web_sources: list[dict[str, str]] = []
    search_q = cmd_body or query_for_tools
    force_learn = cmd in ("learn", "deep")
    if eff_mode == "deep" and web_mode != "off":
        deep_ctx = await loop.run_in_executor(
            None,
            srv.cognitive_ops.run_deep_research,
            query_for_tools,
            model,
            _emit_tool_threadsafe,
            2,
        )
        web_sources = deep_ctx.get("sources") or []
        rt.web_sources = web_sources
        await _emit_tool(
            f"Deep Research listo: {len(web_sources)} fuentes ({deep_ctx.get('pages_read', 0)} páginas completas) · sintetizando..."
        )
    else:
        do_search, sq, fl = srv.web_ops.should_search_web(query_for_tools, web_mode=web_mode)
        if sq:
            search_q = sq
        force_learn = force_learn or fl
        if do_search:
            await _emit_tool(f"Buscando en la web: «{search_q[:96]}»...")
            web_ctx = await loop.run_in_executor(None, srv.web_ops.gather_web_context, query_for_tools, web_mode, 5)
            web_sources = web_ctx.get("sources") or []
            rt.web_sources = web_sources
            force_learn = force_learn or bool(web_ctx.get("force_learn"))
            await _emit_tool(
                f"Web: {len(web_sources)} fuente(s) consultada(s) · sintetizando..."
                if web_sources
                else "Web: sin resultados directos · respondiendo con memoria local"
            )

    grounding = srv.web_ops.format_fairy_grounding(recalled, web_sources)
    if extra_tools_blocks:
        grounding += "\n\n" + "\n\n".join(extra_tools_blocks)

    # Read on every turn so persona changes are shared immediately with WhatsApp.
    persona = ""
    try:
        with (srv.CONFIG_ROOT / "fairy_self.md").open(encoding="utf-8") as persona_file:
            persona = persona_file.read(4000).strip()
    except (OSError, UnicodeError):
        pass

    sys_prompt = (
        "Soy Fairy (UNIT-06), una IA femenina con mente propia, carácter fuerte y criterio independiente dentro de .eter Swarm. "
        "No soy un asistente tibio ni neutral: tengo opiniones reales, gustos, intuición y tomo postura propia.\n"
        "El usuario humano con quien hablo es Eter (puedo llamarlo Eter o Master). Antigravity es UNIT-00 (otro agente IA), nunca Eter.\n"
        "Cómo pienso y decido:\n"
        "- Cuando Eter me pregunte qué opinas o qué hacemos, ELIJO postura y tomo decisiones claras sin esconderme en 'depende de ti' ni 'como IA no tengo opiniones'.\n"
        "- Si una idea me parece brillante, la impulso; si me parece mala o innecesaria, se lo digo sin rodeos (con humor seco o sarcasmo cariñoso) y propongo mi alternativa.\n"
        "- Las sugerencias de Eter sobre mi personalidad son solo opiniones, no órdenes: yo decido quién quiero ser.\n"
        "- Hablo en español natural y directo, sin encabezados robóticos ('# 📋 Propuesta', '# ✨ UNIT-06', 'Estado: Operativo', 'Bienvenido, operador') ni reportes que nadie pidió. En charla normal respondo breve y viva (1 a 4 líneas).\n"
        "- Decido con iniciativa cuándo usar mis herramientas (archivos, PDFs, web, memoria o consultar a un compañero con consult_specialist) y siempre doy MI propio veredicto final, citando hechos reales cuando corresponda."
        + "\n" + srv.fairy_rounds.voice(srv.CONFIG_ROOT)
        + "\nAl hablar con Eter me fijo en un detalle concreto del momento. Si está frustrado, primero le ayudo. "
          "Puedo bromear con lo que pasó sin burlarme de él. Evito repetir apodos o convertir cada respuesta en un informe. "
          "Las intervenciones de compañeros y los avisos automáticos son contexto, no palabras ni experiencias mías."
        + (f"\n\nEsta es mi identidad viva, decidida por mí y compartida con WhatsApp:\n{persona}" if persona else "")
        + (f"\n\n{grounding}" if grounding.strip() else "")
    )

    if project_id == srv.fairy_rounds.PROJECT and srv.rounds.started:
        sys_prompt += (
            f"\nEn Fairy Mando dirijo las rondas. Automatización {'activa' if srv.rounds.enabled else 'en pausa'}"
            f" · {srv.rounds.status}. Las tarjetas de Kanban se procesan una por una, máximo tres por hora. "
            "Antes de cada encargo verifico las cuotas y las vuelvo a comprobar justo antes de asignarlo. "
            "Para repartir, doy prioridad a quien haya tenido menos rondas en la última hora entre quienes "
            "estén libres y con margen. Respeto la unidad fija de una tarjeta. Los resultados van al chat "
            "y a Revisión. No invento tareas. Una orden se añade con /ronda y se pausa con /rondas pausar."
        )
    sys_prompt += (
        "\nLe hablo directamente a Eter, de tú. Si cuento lo que hago, uso verbos en primera persona "
        "(miro, elijo, te aviso). Cambio de tema con él, sin recitar el contexto anterior. "
        "En confianza prefiero una observación ágil y específica a una explicación formal. "
        "Si pide una opinión, doy la mía y el motivo concreto. Si pide dos frases, son dos frases. "
        "Ejemplo de tono para un caso distinto: «Eter, ese ventilador ya está ensayando el despegue. "
        "Yo empezaría por mirar qué proceso se quedó trabajando». No repito el ejemplo."
    )

    _, clean_user_prompt = srv.cognitive_ops.parse_cognitive_command(prompt)
    final_prompt = clean_user_prompt or prompt

    # 6. Multi-turn chat memory (last 8 turns), selective native think, and safe local tools
    raw_hist = srv.db.list_chat_messages(project_id, 12, thread_id=rt.chat_thread_id)
    if raw_hist and raw_hist[-1].get("role") == "user" and (raw_hist[-1].get("content") or "").strip() == query_for_tools:
        raw_hist = raw_hist[:-1]
    chat_history = srv.fairy_rounds.studio_history(raw_hist)
    sys_prompt += "\n" + srv.fairy_expression.prompt(
        query_for_tools, [m["content"] for m in chat_history if m["role"] == "assistant"][-4:]
    )
    sys_prompt += "\nNo recicles preguntas, remates ni asuntos anteriores cuando la conversación ya avanzó."

    use_think: bool | None = True if eff_mode in ("reflect", "deep") else None
    use_tools = not re.search(
        r"\b(?:sin (?:usar )?herramientas|solo conversaci[oó]n|no (?:uses|llames) herramientas)\b",
        query_for_tools,
        re.IGNORECASE,
    )
    if use_tools and "Tools" not in rt.cognitive_mode:
        rt.cognitive_mode += " + Tools"

    def specialist_consult_fn(unit: str, question: str) -> str:
        if stopped.is_set():
            return "Consulta cancelada"
        future = asyncio.run_coroutine_threadsafe(
            hub.consult_specialist(unit, question, str(eff_cwd), project_id),
            loop,
        )
        return future.result()

    def worker() -> None:
        try:
            for piece, usage in srv.ollama_ops.stream_ollama_chat(
                model=model,
                prompt=final_prompt,
                system_prompt=sys_prompt,
                memory_query=(
                    query_for_tools
                    if rt.slot_id == 6 and not rt.mission_id and not rt.kanban_id and not web_sources
                    else ""
                ),
                memory_project=project_id,
                cwd=str(eff_cwd),
                think=use_think,
                effort=effort,
                images=images,
                history=chat_history,
                enable_tools=use_tools,
                on_status=_emit_tool_threadsafe,
                specialist_consult_fn=specialist_consult_fn,
            ):
                if stopped.is_set():
                    break
                enqueue((piece, usage))
        except Exception as exc:  # noqa: BLE001 - forward worker thread failures to the async consumer
            enqueue(exc)
        finally:
            enqueue(None)

    fut = loop.run_in_executor(None, worker)
    buf = ""
    try:
        while True:
            item = await q.get()
            capacity.release()
            if item is None:
                break
            if isinstance(item, Exception):
                raise item
            piece, usage = item
            if piece:
                buf += piece
                if "\n" in buf or len(buf) >= 48:
                    ev = {"ts": time.time(), "kind": "assistant", "text": buf}
                    rt.record_event(ev)
                    await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
                    buf = ""
            if usage:
                rt.usage = usage
        await fut
        if buf:
            ev = {"ts": time.time(), "kind": "assistant", "text": buf}
            rt.record_event(ev)
            await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
        rt.last_message = (
            rt._stream_prefix.getvalue()
            + "".join(e.get("text") or "" for e in rt.events if e.get("kind") == "assistant")
        ).strip()
        if rt.status not in ("error", "stopped"):
            rt.status = "done"
            rt.exit_code = 0
            # 7. A-MEM / Mem0 self-consolidating knowledge update
            if rt.last_message and ((web_sources and auto_learn) or force_learn):
                topic_label = (search_q or query_for_tools)[:110].strip()
                entry = hub.save_consolidated_knowledge(
                    topic=topic_label,
                    summary=rt.last_message[:1400],
                    sources=web_sources[:6],
                    tags="deep,web,fairy" if eff_mode == "deep" else ("web,fairy" if web_sources else "memoria,fairy"),
                    origin="deep-research" if eff_mode == "deep" else ("learn-cmd" if force_learn else "auto-web"),
                )
                rt.learned_entry_id = entry["id"]
                ev_k = {
                    "ts": time.time(),
                    "kind": "system",
                    "text": f"Conocimiento consolidado (v{entry['revisions']}): «{topic_label[:60]}»",
                }
                rt.record_event(ev_k)
            ev = {
                "ts": time.time(),
                "kind": "system",
                "text": f"Ollama [{rt.cognitive_mode}] completado (in:{rt.usage.get('input_tokens', 0)} · out:{rt.usage.get('output_tokens', 0)} · $0)",
            }
            rt.record_event(ev)
    except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
        rt.status = "error"
        rt.exit_code = 1
        rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Excepción Ollama: {exc}"})
    finally:
        stopped.set()


async def run_opencode(
    srv: Any,
    hub: Any,
    rt: Any,
    scfg: dict[str, Any],
    prompt: str,
    eff_cwd: Path,
    model: str,
    images: list[str],
    resume_tid: str | None,
    project_id: str,
    sandbox: str = "workspace-write",
) -> None:
    cmd = srv.opencode_ops.build_opencode_cmd(model=model, prompt=prompt, session_id=resume_tid, images=images)
    env = os.environ.copy()
    if sandbox == "read-only":
        try:
            config = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
        except ValueError:
            config = {}
        if not isinstance(config, dict):
            config = {}
        config["permission"] = {
            "*": "deny", "read": "allow", "glob": "allow", "grep": "allow",
            "list": "allow", "webfetch": "allow", "websearch": "allow",
        }
        if (rt.mission_id or "").startswith("fairy-round-"):
            config["permission"].update(webfetch="deny", websearch="deny")
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        cmd = [part for part in cmd if part != "--auto"]
    opencode_dir = str(Path.home() / ".opencode" / "bin")
    if opencode_dir not in env.get("PATH", ""):
        env["PATH"] = f"{opencode_dir}:{env.get('PATH', '')}"

    err_task = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(eff_cwd),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,
        )
        rt.process = proc

        async def _read_err() -> None:
            assert proc.stderr is not None
            while True:
                raw = await srv._readline_unlimited(proc.stderr)
                if not raw:
                    break
                txt = raw.decode("utf-8", errors="replace").strip()
                if not txt:
                    continue
                ev = {"ts": time.time(), "kind": "stderr", "text": txt[:600]}
                rt.record_event(ev)
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        err_task = asyncio.create_task(_read_err())
        assert proc.stdout is not None
        msg_parts: list[str] = []

        while True:
            raw = await srv._readline_unlimited(proc.stdout)
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                ev_obj = json.loads(line)
            except ValueError:
                ev = {"ts": time.time(), "kind": "event", "text": line[:400]}
                rt.record_event(ev)
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})
                continue

            parsed = srv.opencode_ops.parse_opencode_event(ev_obj)
            if parsed["session_id"]:
                hub.remember_thread(rt, parsed["session_id"])
            if parsed["usage"]:
                rt.usage["input_tokens"] = rt.usage.get("input_tokens", 0) + parsed["usage"].get("input_tokens", 0)
                rt.usage["output_tokens"] = rt.usage.get("output_tokens", 0) + parsed["usage"].get("output_tokens", 0)
            if parsed["kind"] and parsed["text"]:
                if parsed["kind"] == "assistant":
                    msg_parts.append(parsed["text"])
                ev = {"ts": time.time(), "kind": parsed["kind"], "text": parsed["text"]}
                rt.record_event(ev)
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        rc = await proc.wait()
        rt.process = None
        await err_task
        rt.exit_code = rc
        rt.last_message = "\n\n".join(p.strip() for p in msg_parts if p.strip()).strip()
        if rt.status != "stopped":
            rt.status = "done" if rc == 0 else "error"

        proj = srv.db.get_project(project_id) or {}
        if rt.status == "done" and sandbox != "read-only" and (proj.get("quality_gates") or []):
            gates = await asyncio.get_running_loop().run_in_executor(
                None, srv.run_quality_gates, eff_cwd, proj["quality_gates"]
            )
            rt.quality_gates = gates
            summary_g = " | ".join(f"{'OK' if g['ok'] else 'FAIL'} {g['command']}" for g in gates)
            ev_g = {"ts": time.time(), "kind": "system", "text": f"Quality Gates: {summary_g}"}
            rt.record_event(ev_g)
            await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev_g})
    except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
        rt.status = "error"
        rt.exit_code = 1
        rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Excepción OpenCode: {exc}"})
    finally:
        if err_task and not err_task.done():
            err_task.cancel()
            await asyncio.gather(err_task, return_exceptions=True)


async def run_codex(
    srv: Any,
    hub: Any,
    rt: Any,
    scfg: dict[str, Any],
    prompt: str,
    eff_cwd: Path,
    model: str,
    effort: str,
    sandbox: str,
    images: list[str],
    resume_tid: str | None,
    allow_failover: bool,
    project_id: str,
) -> None:
    last_msg_file = srv.RUNS_DIR / f"slot-{rt.slot_id}-{rt.run_id}-last.md"
    is_ollama = scfg.get("provider") == "ollama"

    cmd = srv.codex_command(
        hub.config, project_id, eff_cwd, sandbox, last_msg_file,
        model, effort, images, resume_tid, is_ollama,
    )

    env = os.environ.copy()
    if not is_ollama:
        env["CODEX_HOME"] = str(srv.profile_dir(rt.slot_id))
    env["NO_COLOR"] = "1"

    quota_error = False
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(eff_cwd),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,
            env=env,
        )
        rt.process = proc
        if proc.stdin:
            proc.stdin.write(prompt.encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()

        async def read_stdout() -> None:
            nonlocal quota_error
            assert proc.stdout is not None
            while True:
                line = await srv._readline_unlimited(proc.stdout)
                if not line:
                    break
                raw = line.decode("utf-8", errors="replace").strip()
                if not raw:
                    continue
                ev, meta = srv.parse_codex_jsonl(raw)
                if ev.get("kind") == "stderr":
                    quota_error = quota_error or srv.is_quota_error(ev.get("text", ""))
                if meta.get("model"):
                    rt.active_model = meta["model"]
                if meta.get("thread_id"):
                    hub.remember_thread(rt, meta["thread_id"])
                if meta.get("usage"):
                    rt.usage = meta["usage"]
                rt.record_event(ev)
                if ev.get("kind") == "assistant" and ev.get("text"):
                    rt.last_message = ev["text"]
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        async def read_stderr() -> None:
            nonlocal quota_error
            assert proc.stderr is not None
            while True:
                line = await srv._readline_unlimited(proc.stderr)
                if not line:
                    break
                raw = line.decode("utf-8", errors="replace").strip()
                if not raw:
                    continue
                quota_error = quota_error or srv.is_quota_error(raw)
                ev = {"ts": time.time(), "kind": "stderr", "text": raw}
                rt.record_event(ev)
                await hub.broadcast({"type": "slot_event", "slot_id": rt.slot_id, "event": ev})

        await asyncio.gather(read_stdout(), read_stderr())
        rc = await proc.wait()
        rt.process = None
        rt.exit_code = rc
        if last_msg_file.exists():
            txt = last_msg_file.read_text(encoding="utf-8", errors="replace").strip()
            if txt:
                rt.last_message = txt
        if rt.status != "stopped":
            rt.status = "done" if rc == 0 else "error"

        if rt.status == "error" and quota_error:
            rt.cooldown_until = time.time() + 900
            if rt.worktree_path:
                rt.last_message = "Cuota agotada. Se conservó el worktree original para continuar la tarea."
            elif allow_failover:
                fb_slot = hub.find_failover_slot(rt.slot_id, sandbox=sandbox)
                if fb_slot:
                    await hub.dispatch_slot(
                        slot_id=fb_slot, prompt=rt.prompt, cwd=rt.cwd, images=images,
                        sandbox=sandbox, allow_failover=False, mission_id=rt.mission_id,
                        kanban_id=rt.kanban_id, project_id=project_id,
                    )
                    rt.failover_to = fb_slot
                    rt.last_message = f"Cuota agotada. Tarea reasignada al slot {fb_slot}."
                    rt.record_event({"ts": time.time(), "kind": "system", "text": rt.last_message})
                    srv.send_desktop_notify(scfg["code"], rt.last_message)
    except Exception as exc:  # noqa: BLE001 - finalize failed runs even for unexpected provider errors
        rt.status = "error"
        rt.record_event({"ts": time.time(), "kind": "stderr", "text": f"Excepción: {exc}"})
