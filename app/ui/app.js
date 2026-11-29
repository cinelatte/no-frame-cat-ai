/* NO BGM CAT 창 화면. 처리 엔진과는 window.pywebview.api 로만 주고받는다. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const jobs = new Map();          // id -> job
  let summary = { total: 0, done: 0, running: false, waiting: 0 };
  let api = null;
  let lastResult = null;           // { id, which }
  let toastTimer = null;

  const X_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3 3l10 10M13 3L3 13"/></svg>';

  /* ------------------------------------------------------------ 연결 */
  function connect() {
    if (window.pywebview && window.pywebview.api) { api = window.pywebview.api; boot(); return; }
    if (new URLSearchParams(location.search).has("dev")) { api = devBridge(); boot(); return; }
    window.addEventListener("pywebviewready", () => { api = window.pywebview.api; boot(); }, { once: true });
  }

  // 화면 시험용: 같은 엔진을 HTTP 로 연결 (프로그램에서는 쓰지 않음)
  function devBridge() {
    const call = (name) => (...args) => fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) }).then((r) => r.json());
    const names = ["state", "pick_files", "add_paths", "start", "stop", "remove", "strong", "save_audio", "open_result", "reveal", "open_logs", "info", "set_settings",
      "ed_pick", "ed_add", "ed_peaks", "ed_audio", "ed_save", "ed_clear"];
    const b = {};
    names.forEach((n) => (b[n] = call(n)));
    const es = new EventSource("/events");
    es.onmessage = (m) => window.nbc.onEvent(JSON.parse(m.data));
    return b;
  }

  async function boot() {
    window.nbcApi = api;
    const s = await api.state();
    s.jobs.forEach((j) => jobs.set(j.id, j));
    summary = s.summary;
    applySettings(s.settings || {});
    renderAll();
  }

  /* ------------------------------------------------------------ 알림 */
  window.nbc = {
    onEvent(e) {
      if (e.type && e.type.startsWith("ed_")) { if (window.nbcEdit) window.nbcEdit.onEvent(e); return; }
      if (e.type === "dropped") {   // 끌어다 놓은 파일: 지금 보고 있는 탭으로
        if (tab === "edit") api.ed_add(e.paths); else api.add_paths(e.paths);
        return;
      }
      if (e.summary) summary = e.summary;
      const j = e.job;
      switch (e.type) {
        case "removed": jobs.delete(j.id); removeRow(j.id); break;
        case "added": case "updated": case "started": case "progress": jobs.set(j.id, j); upsertRow(j); break;
        case "finished":
          jobs.set(j.id, j); upsertRow(j);
          if (j.status === "done") lastResult = { id: j.id, which: j.strong ? "strong" : "default" };
          if (j.status === "error") showToast(`${j.name}: ${j.message}`, true);
          break;
        case "audio_saved": jobs.set(j.id, j); upsertRow(j); showToast(`${baseName(e.path)} 저장했어요.`, false, e.path); break;
        case "audio_error": case "strong_error": if (j) { jobs.set(j.id, j); upsertRow(j); } showToast(e.message, true); break;
        case "idle": break;
      }
      renderChrome();
    },
  };

  /* ------------------------------------------------------------ 그리기 */
  const fmtDur = (s) => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60; return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(r).padStart(2, "0"); };
  const fmtSize = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + "GB" : (b / 1e6).toFixed(1) + "MB");
  const baseName = (p) => (p || "").split(/[\\/]/).pop();
  const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function rowHtml(j) {
    const info = j.duration ? `${j.is_audio ? "소리 파일 · " : ""}${fmtDur(j.duration)} · ${fmtSize(j.size)}` : "";
    let sub = info, state = "", acts = "";
    switch (j.status) {
      case "waiting":
        state = `<div class="state muted">대기</div>`;
        acts = `<button class="x" data-act="remove" aria-label="목록에서 빼기" title="목록에서 빼기">${X_ICON}</button>`;
        break;
      case "running": {
        const pct = Math.round((j.progress || 0) * 100);
        sub = j.message || "처리 중";
        state = `<div class="state"><div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>${pct}%</div>`;
        break;
      }
      case "done": {
        const res = "기본값" + tagText(j.output_tags) + (j.output_strong ? ", strong" + tagText(j.strong_tags) : "");
        sub = `${info} · 결과: ${res}`;
        state = `<div class="state"><span class="sq"></span>완료</div>`;
        acts = (j.can_strong ? `<button class="btn-sm" data-act="strong">더 강하게 다시 처리</button>` : "") +
          (j.is_audio ? `<button class="btn-sm" data-act="edit" title="결과를 편집 탭에서 열기">편집</button>` : `<button class="btn-sm" data-act="save" ${j.can_save ? "" : "disabled"} title="${j.can_save ? "소리만 MP3·WAV로 저장" : "판단 결과가 없어 저장할 수 없어요. 다시 처리하면 저장할 수 있어요."}">소리 저장</button>`) +
          `<button class="x" data-act="remove" aria-label="목록에서 빼기" title="목록에서 빼기">${X_ICON}</button>`;
        break;
      }
      case "cancelled":
        state = `<div class="state muted">중지됨</div>`;
        acts = `<button class="x" data-act="remove" aria-label="목록에서 빼기" title="목록에서 빼기">${X_ICON}</button>`;
        break;
      case "error":
        state = `<div class="state err">오류</div>`;
        acts = `<button class="x" data-act="remove" aria-label="목록에서 빼기" title="목록에서 빼기">${X_ICON}</button>`;
        break;
    }
    const errLine = j.status === "error" ? `<div class="err-line">${esc(j.message)}</div>` : "";
    return `<div class="meta"><div class="name" title="${esc(j.path)}">${esc(j.name)}</div><div class="sub">${esc(sub)}</div></div>${state}<div class="acts">${acts}</div>${errLine}`;
  }

  function upsertRow(j) {
    let li = document.querySelector(`.row[data-id="${j.id}"]`);
    if (!li) {
      li = document.createElement("li");
      li.className = "row";
      li.dataset.id = j.id;
      $("list").appendChild(li);
    }
    li.className = "row " + j.status;
    // 진행률만 바뀐 경우에는 막대와 글자만 고친다 (깜빡임 방지)
    if (j.status === "running" && li.dataset.status === "running") {
      const pct = Math.round((j.progress || 0) * 100);
      li.querySelector(".bar-fill").style.width = pct + "%";
      li.querySelector(".state").lastChild.textContent = pct + "%";
      li.querySelector(".sub").textContent = j.message || "처리 중";
    } else {
      li.innerHTML = rowHtml(j);
    }
    li.dataset.status = j.status;
  }

  function removeRow(id) { const li = document.querySelector(`.row[data-id="${id}"]`); if (li) li.remove(); }

  function renderAll() { $("list").innerHTML = ""; jobs.forEach(upsertRow); renderChrome(); }

  function renderChrome() {
    const all = [...jobs.values()];
    $("panel").classList.toggle("has-items", all.length > 0);
    const doneN = all.filter((j) => j.status === "done").length;
    $("count").textContent = all.length + "개" + (all.length ? ` · ${doneN}개 완료${summary.running ? " · 처리 중" : ""}` : "");
    const running = summary.running;   // 영상 목록 처리(중지 가능한 작업)만 해당
    const b = $("btnStart");
    if (running) { b.textContent = "중지"; b.disabled = false; b.dataset.mode = "stop"; }
    else { b.textContent = "시작"; b.disabled = !all.some((j) => j.startable); b.dataset.mode = "start"; }
    if (!lastResult || !jobs.has(lastResult.id)) {
      const d = all.filter((j) => j.status === "done" && j.output).pop();
      lastResult = d ? { id: d.id, which: d.output_strong ? "strong" : "default" } : null;
    }
    $("btnFolder").disabled = !lastResult;
  }

  /* ------------------------------------------------------------ 소리 저장 메뉴 */
  function openSaveMenu(j, anchor) {
    const m = $("saveMenu");
    const grp = (which, title) => `<div class="grp"><h5>${title}</h5><div class="opts">` +
      `<button class="btn-sm" data-which="${which}" data-fmt="mp3">MP3</button><button class="btn-sm" data-which="${which}" data-fmt="wav">WAV</button></div></div>`;
    m.innerHTML = grp("default", j.output_strong ? "기본값 결과" : "소리 저장") + (j.output_strong ? grp("strong", "더 강하게 결과") : "") +
      `<div class="hint">원본과 같은 폴더에 저장돼요. MP3 320kbps · WAV 24비트${settings.voice || settings.denoise || settings.loud ? "<br>지금 처리 설정을 적용해서 저장해요 (" + sumText() + ")" : ""}</div>`;
    m.dataset.id = j.id;
    m.hidden = false;
    const r = anchor.getBoundingClientRect(), mw = m.offsetWidth, mh = m.offsetHeight;
    let top = r.bottom + 6; if (top + mh > innerHeight - 8) top = r.top - mh - 6;
    m.style.left = Math.max(8, Math.min(innerWidth - mw - 8, r.right - mw)) + "px";
    m.style.top = Math.max(8, top) + "px";
    m.querySelector("button").focus();
  }
  const closeMenu = () => { $("saveMenu").hidden = true; $("setMenu").hidden = true; };

  /* ------------------------------------------------------------ 편집으로 보내기 (기본값·더 강하게 둘 다 있으면 고르기) */
  function openEditMenu(j, anchor) {
    const m = $("saveMenu");
    m.innerHTML = `<div class="grp"><h5>편집할 결과</h5><div class="opts col">` +
      `<button class="btn-sm" data-edit="default">기본값 결과</button><button class="btn-sm" data-edit="strong">더 강하게 결과</button></div></div>` +
      `<div class="hint">편집 탭에 열려요. 이미 편집 중인 소리가 있으면 그 뒤에 이어 붙어요.</div>`;
    m.dataset.id = j.id;
    m.hidden = false;
    const r = anchor.getBoundingClientRect(), mw = m.offsetWidth, mh = m.offsetHeight;
    let top = r.bottom + 6; if (top + mh > innerHeight - 8) top = r.top - mh - 6;
    m.style.left = Math.max(8, Math.min(innerWidth - mw - 8, r.right - mw)) + "px";
    m.style.top = Math.max(8, top) + "px";
    m.querySelector("button").focus();
  }
  function sendToEdit(path) {
    if (!path) return;
    setTab("edit");
    api.ed_add([path]);
  }

  /* ------------------------------------------------------------ 탭 */
  let tab = "list";
  function setTab(t) {
    if (t === tab) return;
    tab = t;
    closeMenu();
    const ed = t === "edit";
    $("tabList").classList.toggle("on", !ed); $("tabList").setAttribute("aria-selected", String(!ed));
    $("tabEdit").classList.toggle("on", ed); $("tabEdit").setAttribute("aria-selected", String(ed));
    $("listWrap").hidden = ed; $("listBar").hidden = ed;
    $("ed").hidden = !ed; $("edBar").hidden = !ed;
    if (window.nbcEdit) window.nbcEdit.shown(ed);
  }

  /* ------------------------------------------------------------ 처리 설정 */
  let settings = { voice: false, denoise: false, loud: false };
  const TAGS = { voice: "대사만", clean: "잡음 제거", loud: "키움" };
  const tagText = (t) => (t ? "(" + t.split(" ").map((k) => TAGS[k] || k).join("·") + ")" : "");
  const sumText = () => (settings.denoise || settings.loud || settings.voice)
    ? [settings.voice ? "대사만" : "배경음악", settings.denoise ? "잡음 제거" : "", settings.loud ? "음량 키움" : ""].filter(Boolean).join(" · ")
    : "배경음악만";
  function applySettings(s) {
    settings = { voice: !!s.voice, denoise: !!s.denoise, loud: !!s.loud };
    document.querySelector(`#setMenu input[name=mode][value=${settings.voice ? "voice" : "music"}]`).checked = true;
    $("optDenoise").checked = settings.denoise;
    $("optLoud").checked = settings.loud;
    const sum = $("setSum");
    sum.textContent = sumText();
    sum.title = "지금 처리 설정: " + sumText();
    sum.classList.toggle("on", settings.voice || settings.denoise || settings.loud);
  }
  async function changeSettings() {
    const next = { voice: document.querySelector("#setMenu input[name=mode]:checked").value === "voice",
                   denoise: $("optDenoise").checked, loud: $("optLoud").checked };
    applySettings((await api.set_settings(next)) || next);
  }
  function openSetMenu(anchor) {
    const m = $("setMenu");
    $("saveMenu").hidden = true;
    m.hidden = false;
    const r = anchor.getBoundingClientRect(), mw = m.offsetWidth, mh = m.offsetHeight;
    m.style.left = Math.max(8, Math.min(innerWidth - mw - 8, r.right - mw)) + "px";
    m.style.top = Math.max(8, r.top - mh - 6) + "px";
    m.querySelector("input:checked").focus();
  }

  /* ------------------------------------------------------------ 알림 띠 */
  function showToast(msg, isErr, revealPath) {
    const t = $("toast");
    t.className = "toast" + (isErr ? " err" : "");
    t.innerHTML = `<span class="msg">${esc(msg)}</span>` + (revealPath ? `<button type="button">폴더 열기</button>` : "");
    if (revealPath) t.querySelector("button").onclick = () => api.reveal(revealPath);
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (t.hidden = true), isErr ? 7000 : 5000);
  }

  /* ------------------------------------------------------------ 정보 */
  async function openInfo() {
    const i = await api.info();
    $("infoGrid").innerHTML = i.rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
    $("notices").innerHTML = i.notices.map((n) => `<li>${esc(n.name)} — ${esc(n.by)} <span class="lic">(${esc(n.license)})</span></li>`).join("");
    $("infoModal").hidden = false;
    $("btnInfoClose").focus();
  }

  /* ------------------------------------------------------------ 입력 */
  $("btnAdd").onclick = () => api.pick_files();
  // 안내 칸을 클릭(또는 Enter/스페이스)해도 파일 선택 창을 연다
  $("drop").onclick = () => api.pick_files();
  $("drop").onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); api.pick_files(); } };
  $("btnStart").onclick = () => ($("btnStart").dataset.mode === "stop" ? api.stop() : api.start());
  $("btnFolder").onclick = () => lastResult && api.open_result(lastResult.id, lastResult.which);
  $("btnInfo").onclick = openInfo;
  $("btnInfoClose").onclick = () => ($("infoModal").hidden = true);
  $("btnLogs").onclick = () => api.open_logs();
  $("infoModal").addEventListener("click", (e) => { if (e.target.id === "infoModal") $("infoModal").hidden = true; });

  $("list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const id = Number(btn.closest(".row").dataset.id), j = jobs.get(id);
    if (btn.dataset.act === "remove") { if (!(await api.remove(id))) showToast("처리 중인 영상은 뺄 수 없어요. 먼저 중지해 주세요.", true); }
    else if (btn.dataset.act === "strong") api.strong(id);
    else if (btn.dataset.act === "save") { e.stopPropagation(); openSaveMenu(j, btn); }
    else if (btn.dataset.act === "edit") {
      if (j.output_strong) { e.stopPropagation(); openEditMenu(j, btn); } else sendToEdit(j.output);
    }
  });
  $("list").addEventListener("dblclick", (e) => {
    const li = e.target.closest(".row"); if (!li || e.target.closest("button")) return;
    const j = jobs.get(Number(li.dataset.id));
    if (j && j.status === "done") api.open_result(j.id, j.output_strong ? "strong" : "default");
  });
  $("saveMenu").addEventListener("click", async (e) => {
    const eb = e.target.closest("button[data-edit]");
    if (eb) {
      const j = jobs.get(Number($("saveMenu").dataset.id));
      closeMenu();
      if (j) sendToEdit(eb.dataset.edit === "strong" ? j.output_strong : j.output);
      return;
    }
    const b = e.target.closest("button[data-fmt]"); if (!b) return;
    const id = Number($("saveMenu").dataset.id);
    closeMenu();
    if (!(await api.save_audio(id, b.dataset.which, b.dataset.fmt))) showToast("지금은 소리를 저장할 수 없어요. 영상을 다시 처리해 주세요.", true);
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#saveMenu, #setMenu, #btnSettings")) closeMenu(); });
  $("btnSettings").addEventListener("click", (e) => { if ($("setMenu").hidden) openSetMenu(e.currentTarget); else closeMenu(); });
  $("setMenu").addEventListener("change", changeSettings);

  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeMenu(); $("infoModal").hidden = true; } });
  $("tabList").onclick = () => setTab("list");
  $("tabEdit").onclick = () => setTab("edit");
  window.nbcUI = { toast: showToast, esc, baseName, setTab, tab: () => tab };

  // 끌어다 놓기: 표시만 여기서 하고, 실제 파일 경로는 프로그램 쪽에서 받는다
  let dragDepth = 0;
  const hasFiles = (e) => e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
  document.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth++; $("panel").classList.add("dragging"); });
  document.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
  document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("panel").classList.remove("dragging"); } });
  document.addEventListener("drop", (e) => { e.preventDefault(); dragDepth = 0; $("panel").classList.remove("dragging"); });

  connect();
})();
