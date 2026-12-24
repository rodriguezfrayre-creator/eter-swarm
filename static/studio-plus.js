"use strict";
window.createStudioPlus = function ({
  state,
  api,
  escapeHtml: esc,
  showToast,
  studioAttachmentSession,
  switchView,
  closeStudioDrawer,
  addChatAttachments,
  threadKey,
  sendStudioChat,
  renderFlowControls,
  setMode,
  pendingChatSend,chatData,changeScope,
}) {
  const $ = (id) => document.getElementById(id);
  const panel = $("plusPanel"),
    body = panel.querySelector(".plus-content"),
    note = $("plusStatus");
  const actions = $("chatOptions"),
    actionFilter = $("actionFilter"),
    box = $("pictureBox");
  const project = () => state.data?.active_project?.id;
  let scope = "",
    generation = 0,
    catalog,
    tab = "local",
    listing = [],
    detail,
    last,
    pictures = [],
    pos = 0;
  const normalize = (s) =>
    s
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  const glyph = (id) =>
    '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><use href="#wi-' +
    id +
    '"/></svg>';
  function status(message = "") {
    note.hidden = !message;
    note.textContent = message;
  }
  function fault(err) {
    if (panel.open) status(err.message);
    else showToast(err.message);
  }
  function sync() {
    const flow = chatData()?.orchestration,
      guides = state.data?.active_skills || [];
    if ((panel.open || box.open) && scope !== threadKey()) {
      panel.close();
      box.close();
    }
    $("inspectGuide").hidden = !(
      flow?.skill_install && flow.state === "WAITING_APPROVAL"
    );
    if (!$("inspectGuide").hidden) $("roundStatus").textContent = "Skill";
    document.querySelectorAll('[data-tool="skills"]').forEach((b) => {
      b.dataset.count = guides.length || "";
      b.title = guides.length
        ? "Skills activas · " + guides.map((g) => g.name).join(", ")
        : "Skills";
    });
    if (flow?.state === "WAITING_APPROVAL" && flow.skill_install) {
      $("chatAdminChk").disabled =
        $("chatNetworkChk").disabled =
        $("chatAllowWriteChk").disabled =
          true;
    }
  }
  const endpoint = "/api/chat/studio/skills";
  async function mutate(data, control) {
    const id = project();
    const prepare = async () => {
      await studioAttachmentSession();
      if (id !== project()) throw Error("El proyecto cambió. Vuelve a abrir la guía.");
    };
    return api(endpoint, {method:"POST", prepare, key:["skills",id,data.action,data.source,data.path],
      body:JSON.stringify({project_id:id,...data})}, () => project() === id && control);
  }
  async function open(kind, review = null) {
    if (!project()) return showToast("Espera a que se conecte el Swarm.");
    closeStudioDrawer(false);
    actions.close();
    scope = threadKey();
    const current = ++generation;
    $("plusTitle").textContent = kind === "skills" ? "Skills" : "Referencias";
    body.innerHTML =
      '<div class="plus-loading" role="status">Cargando biblioteca…</div>';
    status();
    if (!panel.open) panel.showModal();
    try {
      catalog = await api(
        endpoint + "?" + new URLSearchParams({project_id:project(), gallery:!state.general&&kind==="images"}),
        {key:["catalog",project(),kind]}, review ? "#inspectGuide" : `[data-tool="${kind}"]`,
      );
      if (current !== generation || !panel.open) return;
      state.data.active_skills = catalog.installed.filter((g) => g.active);
      sync();
      if (kind === "images") return visualSearch();
      if (review) {
        await preview(review.source, review.digest, !!review.digest);
        return;
      }
      tab = catalog.installed.length ? "installed" : "local";
      skills();
    } catch (err) {
      if (panel.open) {
        if (review && current + 1 === generation) skills();
        else if (current === generation) body.textContent = "";
        else return;
        fault(err);
      }
    }
  }
  function skills() {
    detail = null;
    $("plusTitle").textContent = "Skills";
    const tabs = [
      ["installed", "Instaladas", catalog.installed],
      ["local", "Tu PC", catalog.local],
      ["official", "OpenAI", catalog.official],
      ["import", "GitHub"],
    ];
    body.innerHTML =
      '<div class="plus-tabs" role="group" aria-label="Origen">' +
      tabs
        .map(
          ([k, label, items]) =>
            '<button type="button" data-tab="' +
            k +
            '" aria-pressed="' +
            (k === tab) +
            '">' +
            label +
            (items ? " <small>" + items.length + "</small>" : "") +
            "</button>",
        )
        .join("") +
      "</div>";
    status();
    if (tab === "import") {
      body.insertAdjacentHTML(
        "beforeend",
        '<form id="skillImport"><label for="skillUrl">Carpeta pública de GitHub</label><input type="url" id="skillUrl" placeholder="https://github.com/org/repo/tree/main/skill" required maxlength="500"><p>Revisa la guía y elige si quieres incluir scripts, recursos y dependencias.</p><button class="plus-primary" type="submit">Revisar contenido</button></form>',
      );
      return;
    }
    body.insertAdjacentHTML(
      "beforeend",
      '<label class="plus-search">' +
        glyph("find") +
        '<input id="skillQuery" type="search" aria-label="Buscar skills" placeholder="Buscar skills" autocomplete="off"></label><p class="plus-caption">' +
        (tab === "installed"
          ? "Activa las skills que necesites. El contexto se reparte entre todas las activas."
          : "Revisa la guía antes de solicitar la instalación. Solo se agrega al proyecto actual.") +
        '</p><div id="skillRows"></div>',
    );
    listing =
      tab === "installed"
        ? catalog.installed
        : catalog[tab].map((name) => ({
            name,
            source: tab === "local" ? "local:" + name : name,
          }));
    renderRows();
    $("skillQuery").oninput = renderRows;
  }
  function renderRows() {
    const q = normalize($("skillQuery").value);
    const rows = listing
      .map((row, i) => {
        if (!normalize(row.name + " " + row.source).includes(q)) return "";
        const known = catalog.installed.find((s) => s.source === row.source);
        const sub = known
          ? known.active
            ? (known.full ? "Completa activa · " : "Activa · ") +
              known.digest.slice(0, 8)
            : (known.full ? "Completa · " : "Instalada · ") +
              known.digest.slice(0, 8)
          : tab === "local"
            ? "Disponible en tu PC"
            : "openai/skills";
        return (
          '<div class="skill-row"><button type="button" data-skill="' +
          i +
          '"><span class="plus-emblem">' +
          glyph("skill") +
          "</span><span><strong>" +
          esc(row.name) +
          "</strong><small>" +
          esc(sub) +
          "</small></span></button>" +
          (known
            ? '<button type="button" role="switch" title="Activar o desactivar" aria-label="Usar ' +
              esc(row.name) +
              '" aria-checked="' +
              !!known.active +
              '" data-toggle="' +
              i +
              '"><span></span></button>'
            : '<button type="button" data-skill="' + i + '">Revisar</button>') +
          "</div>"
        );
      })
      .join("");
    $("skillRows").innerHTML =
      rows ||
      '<p class="plus-empty">' +
        (tab === "installed" && !listing.length
          ? 'Aún no hay skills instaladas. <button data-tab="local">Ver las de tu PC</button>'
          : "Ninguna guía coincide con tu búsqueda.") +
        "</p>";
  }
  async function preview(source, digest = "", review = false, complete = false, control = "#inspectGuide") {
    const current = ++generation;
    status(
      complete
        ? "Preparando archivos y verificando dependencias…"
        : "Leyendo la guía…",
    );
    const info = await mutate({
      source,
      digest,
      action: complete ? "package" : "preview",
    }, control);
    if (current !== generation || !panel.open) return;
    status();
    detail = info;
    const known = catalog.installed.find((i) => i.source === source);
    const pkg = info.package;
    const packageList = pkg
      ? `<div class="pack-review">
      <strong>Paquete completo</strong>
      <p>${pkg.files.length} archivos · ${pkg.scripts.length} scripts · ${pkg.dependencies.length} dependencias</p>
      <p>${pkg.network ? "Descarga de dependencias con red en un entorno separado." : "Instalación sin red."} Los scripts solo se usarán en tareas aprobadas.</p>
      ${pkg.dependencies.length ? `<details><summary>Dependencias y versiones</summary><pre>${esc(pkg.dependencies.join("\n"))}</pre></details>` : ""}
      <details><summary>Revisar archivos y scripts</summary>
      <select id="packFile" aria-label="Archivo del paquete"><option value="">Elige un archivo</option>
      ${[...new Set([...pkg.scripts, ...pkg.files])].map((name) => `<option value="${esc(name)}">${esc(name)}</option>`).join("")}</select>
      <pre class="plus-guide" id="packText" hidden></pre></details></div>`
      : "";
    $("plusTitle").textContent = review ? "Versión pendiente" : "Revisar skill";
    body.innerHTML =
      '<button data-return type="button" class="plus-return">‹ Biblioteca</button><h3>' +
      esc(info.name) +
      "</h3>" +
      '<p class="plus-origin">' +
      (info.url
        ? '<a target="_blank" rel="noopener noreferrer" href="' +
          esc(info.url) +
          '">' +
          esc(
            info.source.startsWith("https:")
              ? info.source
              : "openai/skills · " + source,
          ) +
          "</a>"
        : "Local · " + esc(info.name)) +
      "</p>" +
      (pkg
        ? packageList
        : !review
          ? '<div class="pack-review"><button data-package type="button" class="plus-primary">Revisar paquete completo</button><p>Incluye scripts y recursos. Consulta GitHub, PyPI o npm según el origen. Nada se instala hasta aprobar el plan.</p></div>'
          : "<p>Solo instrucciones. Sin scripts ni dependencias.</p>") +
      "<details><summary>Versión · " +
      info.digest.slice(0, 12) +
      "</summary><code>" +
      info.digest +
      "</code></details>" +
      '<details class="pack-guide" ' +
      (pkg ? "" : "open") +
      '><summary>SKILL.md</summary><pre class="plus-guide">' +
      esc(info.body) +
      "</pre></details>" +
      (review
        ? '<button class="plus-primary" data-dismiss>Volver al plan</button>'
        : known && known.digest === info.digest
          ? '<div class="plus-foot"><button data-remove>Quitar del proyecto</button><button data-refresh>Buscar actualización</button></div>'
          : !pkg && known?.full
            ? "<p>Ya está instalado el paquete completo. Revisa el paquete para actualizarlo.</p>"
            : '<button type="button" class="' +
              (pkg ? "plus-primary" : "only-guide") +
              '" data-propose>' +
              (pkg
                ? known
                  ? "Proponer actualización completa"
                  : "Proponer instalación completa"
                : "Proponer solo la guía") +
              "</button>");
    if (pkg) {
      $("packFile").onchange = async (e) => {
        const path = e.target.value,
          area = $("packText");
        area.hidden = !path;
        if (!path) return;
        area.textContent = "Cargando…";
        try {
          const result = await mutate({
            action: "file",
            source: info.source,
            digest: info.digest,
            path,
          }, "#packFile");
          if (e.target.value === path) area.textContent = result.text;
        } catch (err) {
          if (e.target.value === path) area.textContent = err.message;
        }
      };
    }
    if(state.general){
      const label=document.createElement("p");
      label.textContent="La instalación se propondrá en "+state.data.active_project.name+".";
      body.prepend(label);
    }
    body.scrollTop = 0;
  }
  async function change(source, action, control) {
    const row = catalog.installed.find((i) => i.source === source);
    if (!row) return;
    const current = ++generation;
    const query = $("skillQuery")?.value || "",
      offset = body.scrollTop;
    await mutate({ action, source, digest: row.digest }, control);
    if (current !== generation || !panel.open) return;
    if (action === "remove")
      catalog.installed = catalog.installed.filter((i) => i !== row);
    else row.active = Number(action === "enable");
    state.data.active_skills = catalog.installed.filter((i) => i.active);
    skills();
    sync();
    if ($("skillQuery")) {
      $("skillQuery").value = query;
      renderRows();
    }
    body.scrollTop = offset;
    status(
      action === "remove"
        ? "Se quitó del proyecto. El original se conserva."
        : action === "enable"
          ? "Activa para los siguientes mensajes."
          : "Skill desactivada.",
    );
  }
  function send(command, agent = false) {
    const f = chatData()?.orchestration;
    if (
      scope !== threadKey() ||
      state.chatSending ||
      !f ||
      f.busy ||
      f.state === "WAITING_APPROVAL" ||
      pendingChatSend(threadKey())
    )
      throw Error("Termina la operación pendiente antes de enviar otra.");
    if ($("chatInput").value.trim() || state.chatAttachments.length)
      throw Error("Conservé tu borrador. Envíalo o vacíalo primero.");
    panel.close();
    if(agent&&state.general){
      changeScope(false);
      scope=threadKey();
      return send(command,true);
    }
    switchView("chat");
    setMode(state.data.general_chat?!!state.general:!agent);
    $("chatInput").value = command;
    $("chatInput").dispatchEvent(new Event("input", { bubbles: true }));
    renderFlowControls();
    return sendStudioChat();
  }
  function visualSearch() {
    body.innerHTML =
      '<form id="visualQuery"><label for="visualText">Buscar imágenes</label><div class="plus-find"><input id="visualText" required maxlength="140" type="search" placeholder="Ej. arquitectura japonesa"><button type="submit" class="plus-primary">Buscar</button></div><p>Se envía solo la búsqueda a Openverse. Recibirás hasta cuatro imágenes con sus fuentes en el chat.</p></form>' +
      '<h3>Referencias de interfaz</h3><p>Toca una imagen para ampliarla. Marca hasta cuatro para comparar en el chat.</p><div class="reference-picks">' +
      catalog.images
        .map(({ code, title }) => {
          const url = "/api/chat/studio/references/" + encodeURIComponent(code);
          const [app, subject] = title.split(" · ");
          return `<article class="ref-card"><a class="picture-launch" href="${url}" aria-label="Ampliar ${esc(title)}">
        <img loading="lazy" decoding="async" alt="${esc(title)}" src="${url}?small=true"></a>
        <button type="button" aria-pressed="false" data-pick-ref="${esc(code)}">
        <b>${esc(code)}</b><span>${esc(subject || title)}<small>${esc(app)}</small></span></button></article>`;
        })
        .join("") +
      '</div><h3>Imágenes del proyecto</h3><div id="recentPics">Cargando…</div><div class="visual-send" hidden><button type="button" data-send-refs class="plus-primary" disabled>Ver en el chat</button></div>';
    body.querySelectorAll(".ref-card img").forEach((img) =>
      img.addEventListener(
        "error",
        () => {
          img.hidden = true;
          img.before("Sin vista previa");
        },
        { once: true },
      ),
    );
    const recent = Array.from(
      document.querySelectorAll("#chatFeed .chat-preview-link"),
    )
      .reverse()
      .slice(0, 24)
      .map((a) => ({
        url: a.href,
        thumb: a.querySelector("img").src,
        title: a.querySelector("img").alt,
      }));
    for (const item of state.general?[]:catalog.gallery || []) {
      const url =
        "/api/odyssey/image/" +
        encodeURIComponent(item.id) +
        "?project_id=" +
        encodeURIComponent(project());
      recent.push({ url, thumb: url, title: item.title });
    }
    $("recentPics").innerHTML =
      recent
        .map(
          (pic) =>
            '<a class="picture-launch" href="' +
            esc(pic.url) +
            '"><img loading="lazy" alt="' +
            esc(pic.title) +
            '" src="' +
            esc(pic.thumb) +
            '"></a>',
        )
        .join("") ||
      "<p>Aquí aparecerán las imágenes del chat y las capturas del proyecto.</p>";
  }
  body.onsubmit = (e) => {
    e.preventDefault();
    try {
      if (e.target.id === "visualQuery")
        send("/referencias " + $("visualText").value.trim());
      if (e.target.id === "skillImport")
        preview($("skillUrl").value.trim(), "", false, false, "#skillImport [type=submit]").catch(fault);
    } catch (err) {
      fault(err);
    }
  };
  body.onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b || b.disabled) return;
    const d = b.dataset;
    try {
      if (d.tab) {
        generation++;
        tab = d.tab;
        skills();
      }
      if (d.return !== undefined) {
        generation++;
        skills();
      }
      if (d.skill !== undefined) {
        const s = listing[+d.skill];
        await preview(s.source, s.digest, false, false, () => listing[+d.skill]?.source === s.source && `[data-skill="${d.skill}"]`);
      }
      if (d.toggle !== undefined) {
        const row = catalog.installed.find(
          (x) => x.source === listing[+d.toggle].source,
        );
        await change(row.source, row.active ? "disable" : "enable", () => listing[+d.toggle]?.source === row.source && `[data-toggle="${d.toggle}"]`);
      }
      if (d.package !== undefined) {
        await preview(detail.source, detail.digest, false, true, "#plusPanel [data-package]");
      }
      if (d.propose !== undefined)
        await send(
          "/instalar " +
            detail.source +
            " " +
            detail.digest +
            (detail.package?.network ? " con-red" : ""),
          true,
        );
      if (d.refresh !== undefined) {
        const full = detail.package;
        await preview(detail.source, "", false, false, "#plusPanel [data-refresh]");
        if (full && panel.open && detail && !detail.package)
          await preview(detail.source, detail.digest, false, true, "#plusPanel [data-refresh]");
      }
      if (d.remove !== undefined) {
        if (!d.confirm) {
          b.dataset.confirm = "1";
          b.textContent = "Confirmar retirada";
          return;
        }
        await change(detail.source, "remove", "#plusPanel [data-remove]");
      }
      if (d.pickRef) {
        const count = body.querySelectorAll(
          "[data-pick-ref][aria-pressed=true]",
        ).length;
        if (count >= 4 && !b.matches("[aria-pressed=true]"))
          return status("Puedes elegir cuatro imágenes por búsqueda.");
        b.setAttribute(
          "aria-pressed",
          b.getAttribute("aria-pressed") !== "true",
        );
        status();
        const chosen = body.querySelectorAll(
          "[data-pick-ref][aria-pressed=true]",
        ).length;
        const sendButton = body.querySelector("[data-send-refs]");
        sendButton.parentElement.hidden = !chosen;
        sendButton.disabled = !chosen;
        sendButton.textContent = "Ver en el chat · " + chosen + "/4";
      }
      if (d.sendRefs !== undefined)
        await send(
          "/referencias " +
            Array.from(
              body.querySelectorAll("[data-pick-ref][aria-pressed=true]"),
              (x) => x.dataset.pickRef,
            ).join(" "),
        );
    } catch (err) {
      fault(err);
    }
  };
  panel.addEventListener("close", () => {
    if (panel.open) return;
    ++generation;
    body.replaceChildren();
    detail = null;
  });
  $("inspectGuide").onclick = () =>
    open("skills", chatData().orchestration.skill_install);
  function filter() {
    const term = normalize(actionFilter.value);
    let count = 0;
    actions.querySelectorAll("button").forEach((b) => {
      b.hidden = (b.id === "resumeMission" && (state.general || !chatData().orchestration.can_resume)) || (b.id === "rollbackMission" && (state.general || !chatData().orchestration.can_rollback)) || !normalize(b.textContent).includes(term);
      if (!b.hidden) count++;
    });
    actions
      .querySelectorAll(".action-group")
      .forEach((h) => (h.hidden = !!term));
    $("actionEmpty").hidden = count !== 0;
  }
  actionFilter.oninput = filter;
  actions.addEventListener("close", () => {
    if (actions.open) return;
    actionFilter.value = "";
    filter();
  });
  function commandMenu() {
    closeStudioDrawer(false);
    switchView("chat");
    document.querySelector('.chat-toolbar [data-panel="chatOptions"]').click();
    actionFilter.focus();
  }
  document.addEventListener("keydown", (event) => {
    if (
      (event.metaKey || event.ctrlKey) &&
      event.key.toLowerCase() === "k" &&
      !document.querySelector("dialog[open]")
    ) {
      event.preventDefault();
      commandMenu();
    }
  });
  actionFilter.onkeydown = (e) => {
    if (e.key !== "Enter" || e.isComposing) return;
    e.preventDefault();
    e.stopPropagation();
    actions.querySelector("button:not([hidden]):not(:disabled)")?.click();
  };
  function picture(i) {
    pos = (i + pictures.length) % pictures.length;
    const a = pictures[pos],
      name = a.querySelector("img").alt || "Imagen";
    $("pictureStage").scrollTo(0, 0);
    $("picture").alt = name;
    $("picture").src = a.href;
    $("picture").classList.remove("zoomed");
    $("pictureTitle").textContent =
      pos + 1 + " / " + pictures.length + " · " + name;
    $("pictureSave").href = a.href;
    $("pictureSave").download = a.closest(".ref-card") ? name + ".jpg" : name;
    $("pictureUse").textContent = a.closest(".ref-card")
      ? a.nextElementSibling.getAttribute("aria-pressed") === "true"
        ? "Quitar"
        : "Seleccionar"
      : "Usar en chat";
    $("picturePrev").hidden = $("pictureNext").hidden = pictures.length < 2;
  }
  document.addEventListener("click", (e) => {
    const suggestion = e.target.closest("[data-suggest-skill]");
    if (suggestion)
      return open("skills", { source: suggestion.dataset.suggestSkill });
    const tool = e.target.closest("[data-tool]")?.dataset.tool;
    if (tool === "actions") return commandMenu();
    if (tool) return open(tool);
    const a = e.target.closest(".chat-bubble-images a,.picture-launch");
    if (
      !a ||
      a.origin !== location.origin ||
      !a.pathname.startsWith("/api/") ||
      e.metaKey ||
      e.ctrlKey
    )
      return;
    e.preventDefault();
    scope = threadKey();
    pictures = Array.from(
      a
        .closest(".chat-bubble,#recentPics,.reference-picks")
        .querySelectorAll(".chat-bubble-images a,.picture-launch"),
    );
    picture(pictures.indexOf(a));
    box.showModal();
  });
  $("pictureClose").onclick = () => box.close();
  $("picturePrev").onclick = () => picture(pos - 1);
  $("pictureNext").onclick = () => picture(pos + 1);
  $("picture").onclick = () => $("picture").classList.toggle("zoomed");
  box.onkeydown = (e) => {
    if (e.key === "ArrowLeft") picture(pos - 1);
    if (e.key === "ArrowRight") picture(pos + 1);
  };
  let touch;
  box.ontouchstart = (e) => {
    touch = e.touches[0].clientX;
  };
  box.ontouchend = (e) => {
    const diff = e.changedTouches[0].clientX - touch;
    if (Math.abs(diff) > 65 && !$("picture").classList.contains("zoomed"))
      picture(pos + (diff < 0 ? 1 : -1));
  };
  $("pictureUse").onclick = async () => {
    const choice = pictures[pos]
      .closest(".ref-card")
      ?.querySelector("[data-pick-ref]");
    if (choice) {
      box.close();
      choice.click();
      choice.scrollIntoView({ block: "nearest" });
      return;
    }
    const key = threadKey();
    const href = pictures[pos].href;
    try {
      if ($("chatAttachBtn").disabled)
        throw Error("Espera a que el compositor esté disponible.");
      const blob = await api(href, {blob:true,label:"leer la imagen"}, "#pictureUse");
      if (pictures[pos]?.href !== href || !box.open) return;
      const ext = {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
        "image/gif": "gif",
      }[blob.type];
      if (!ext || key !== threadKey())
        throw Error("Revisa la imagen y el proyecto.");
      box.close();
      panel.close();
      switchView("chat");
      await addChatAttachments([
        new File([blob], "referencia-" + (pos + 1) + "." + ext, {
          type: blob.type,
        }),
      ]);
      $("chatInput").focus();
    } catch (err) {
      box.close();
      fault(err);
    }
  };
  return { sync };
};
