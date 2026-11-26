/* NO FRAME CAT 창 화면. 처리 엔진과는 window.pywebview.api 로만 주고받는다. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let api = null;
  let st = { videos: [], seams: null, busy: null, progress: 0, message: "", result: null, max: 4 };
  let toastTimer = null;

  const X_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3 3l10 10M13 3L3 13"/></svg>';
  const UP_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10l5-5 5 5"/></svg>';
  const DOWN_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6l5 5 5-5"/></svg>';

  /* ------------------------------------------------------------ 연결 */
  function connect() {
    if (window.pywebview && window.pywebview.api) { api = window.pywebview.api; boot(); return; }
    if (new URLSearchParams(location.search).has("dev")) { api = devBridge(); boot(); return; }
    window.addEventListener("pywebviewready", () => { api = window.pywebview.api; boot(); }, { once: true });
  }

  // 화면 시험용: 같은 엔진을 HTTP 로 연결 (프로그램에서는 쓰지 않음)
  function devBridge() {
    const call = (name) => (...args) => fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) }).then((r) => r.json());
    const names = ["state", "pick_files", "add_paths", "remove", "move", "analyze", "choose", "set_option", "preview",
      "render", "stop", "save_last_frame", "save_tail", "reveal", "open_logs", "info"];
    const b = {};
    names.forEach((n) => (b[n] = call(n)));
    const es = new EventSource("/events");
    es.onmessage = (m) => window.nfc.onEvent(JSON.parse(m.data));
    return b;
  }

  async function boot() { st = await api.state(); render(); }

  /* ------------------------------------------------------------ 알림 */
  window.nfc = {
    onEvent(e) {
      const prevSeams = st.seams;
      if (e.state) st = e.state;
      switch (e.type) {
        case "notice": showToast(e.message, !!e.error); break;
        case "saved": showToast(e.message, false, e.path); break;
        case "analyze_done": if (st.seams) loadPreview(0, st.seams[0].chosen); break;
        case "render_done": pv.rewind(); break;
      }
      if (e.type === "progress") { renderBusy(); return; }
      if (!st.seams && prevSeams) hidePreview();
      render();
      if (e.type === "busy" && st.busy === "render") $("result").scrollIntoView({ behavior: "smooth", block: "nearest" });
    },
  };

  /* ------------------------------------------------------------ 그리기 */
  const fmtDur = (s) => { s = s || 0; const m = Math.floor(s / 60), r = s - m * 60; return m + ":" + r.toFixed(1).padStart(4, "0"); };
  const fmtSize = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + "GB" : (b / 1e6).toFixed(1) + "MB");
  const fmtFps = (f) => (Math.abs(f - Math.round(f)) < 0.01 ? Math.round(f) : f.toFixed(2)) + "fps";
  const baseName = (p) => (p || "").split(/[\\/]/).pop();
  const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function rowHtml(v, i, n) {
    const busy = !!st.busy;
    let sub = "";
    if (v.status === "loading") sub = "영상 정보 읽는 중…";
    else if (v.status === "ready") sub = `${fmtDur(v.duration)} · ${v.w}×${v.h} · ${fmtFps(v.fps)} · ${fmtSize(v.size)}`;
    const errLine = v.status === "error" ? `<div class="err-line">${esc(v.message)}</div>` : "";
    const ready = v.status === "ready";
    const saving = v.busy === "lastframe" ? "마지막 프레임 저장 중…" : v.busy === "tail" ? "끝부분 저장 중…" : "";
    if (saving) sub = saving;
    const acts =
      `<button class="mv" data-act="up" ${i === 0 || busy ? "disabled" : ""} aria-label="위로" title="위로">${UP_ICON}</button>` +
      `<button class="mv" data-act="down" ${i === n - 1 || busy ? "disabled" : ""} aria-label="아래로" title="아래로">${DOWN_ICON}</button>` +
      `<button class="btn-sm" data-act="last" ${ready && !v.busy ? "" : "disabled"} title="실제 맨 마지막 프레임을 PNG 로 저장 (원본이름_lastframe.png)">마지막 프레임</button>` +
      `<button class="btn-sm" data-act="tail" ${ready && !v.busy ? "" : "disabled"} title="마지막 2초를 영상으로 저장 (원본이름_tail.mp4)">끝부분 2초</button>` +
      `<button class="x" data-act="remove" ${busy ? "disabled" : ""} aria-label="목록에서 빼기" title="목록에서 빼기">${X_ICON}</button>`;
    return `<span class="ord">${i + 1}</span><div class="meta"><div class="name" title="${esc(v.path)}">${esc(v.name)}</div>` +
      `<div class="sub">${esc(sub)}</div></div><div class="acts">${acts}</div>${errLine}`;
  }

  function renderList() {
    const ol = $("list"), n = st.videos.length;
    ol.innerHTML = "";
    st.videos.forEach((v, i) => {
      const li = document.createElement("li");
      li.className = "row " + v.status;
      li.dataset.id = v.id;
      li.innerHTML = rowHtml(v, i, n);
      ol.appendChild(li);
    });
    $("panel").classList.toggle("has-items", n > 0);
    const ready = st.videos.filter((v) => v.status === "ready").length;
    $("count").textContent = n + "개" + (n ? ` / 최대 ${st.max}개` : "");
    let hint = "";
    if (n === 1) hint = "영상을 하나 더 올리면 이어 붙일 수 있어요.";
    else if (n >= 2 && !st.seams && !st.busy && ready === n) hint = "후보 찾기를 누르면 이음매마다 잘 맞는 지점을 찾아요.";
    $("hint").textContent = hint;
  }

  function gradeClass(g) { return g === "잘 맞음" ? "g1" : g === "보통" ? "g2" : "g3"; }

  function candHtml(c, j, on) {
    const name = c.keeps_first_clip ? "앞 영상 끝까지" : `${j + 1}순위`;
    const cut = c.cut_a_sec === 0 ? "앞 영상은 자르지 않음" : `앞 영상 끝 ${c.cut_a_sec}초 잘라냄`;
    return `<button type="button" class="cand${on ? " on" : ""}" data-idx="${j}" aria-pressed="${on}">` +
      `<div class="c1">${name}<span class="grade ${gradeClass(c.grade)}">${esc(c.grade)}</span></div>` +
      `<div class="c2">${cut}<br>뒤 영상 앞 ${c.cut_b_sec}초 잘라냄</div></button>`;
  }

  function renderSeams() {
    const box = $("seams");
    if (!st.seams) { box.innerHTML = ""; return; }
    const lock = st.busy === "render";
    box.innerHTML = st.seams.map((s) =>
      `<div class="seam" data-seam="${s.index}"><div class="seam-head"><h3>이음매 ${s.index + 1}</h3>` +
      `<span class="from">${esc(s.from)} → ${esc(s.to)}</span></div>` +
      `<div class="cands">${s.cands.map((c, j) => candHtml(c, j, j === s.chosen)).join("")}</div>` +
      `<div class="opts">` +
      `<label class="chk" title="뒤 영상 전체의 색감을 앞 영상에 맞춰요 (밝기·대비·색 기울기·색별 차이)"><input type="checkbox" data-opt="color" ${s.color ? "checked" : ""} ${lock ? "disabled" : ""}><span class="box" aria-hidden="true"></span><span>색감 맞춤</span></label>` +
      `<label class="chk" title="뒤 영상의 화면을 살짝 밀고 확대해서 앞 영상 위치에 맞춰요 (최대 5% 확대)"><input type="checkbox" data-opt="align" ${s.align ? "checked" : ""} ${lock ? "disabled" : ""}><span class="box" aria-hidden="true"></span><span>위치 맞춤</span></label>` +
      `<label class="chk" title="이음매 앞뒤 몇 프레임을 중간 모습으로 만들어 부드럽게 넘겨요"><input type="checkbox" data-opt="morph" ${s.morph ? "checked" : ""} ${lock ? "disabled" : ""}><span class="box" aria-hidden="true"></span><span>보간</span></label>` +
      `</div></div>`).join("");
  }

  // 후보 찾기 진행은 영상 목록 아래 칸, 이어 붙이기 진행은 결과 띠 자리(끝나면 같은 자리에서 결과로 바뀜)
  function renderBusy() {
    const b = st.busy;
    const pct = Math.round((st.progress || 0) * 100);
    $("busy").hidden = b !== "analyze";
    if (b === "analyze") {
      $("busyMsg").textContent = st.message || "후보 찾는 중";
      $("busyFill").style.width = pct + "%";
      $("busyPct").textContent = pct + "%";
    }
    if (b === "render") {
      const r = $("result");
      if (r.dataset.mode !== "progress") {
        r.dataset.mode = "progress";
        r.hidden = false;
        r.innerHTML = `<span class="msg" id="resMsg"></span><div class="res-track"><div class="res-fill" id="resFill"></div></div><span class="res-pct" id="resPct"></span>`;
      }
      $("resMsg").textContent = st.message || "이어 붙이는 중";
      $("resFill").style.width = pct + "%";
      $("resPct").textContent = pct + "%";
    }
  }

  function renderResult() {
    const r = $("result");
    if (st.busy === "render") { renderBusy(); return; }
    if (st.result && !st.busy) {
      r.dataset.mode = "done";
      r.hidden = false;
      r.innerHTML = `<span class="msg">저장했어요 · ${esc(baseName(st.result))}</span><button type="button" id="btnResultOpen">폴더 열기</button>`;
      $("btnResultOpen").onclick = () => api.reveal(st.result);
    } else { r.dataset.mode = ""; r.hidden = true; }
  }

  function render() {
    renderList();
    $("work").hidden = !(st.busy || st.seams);
    renderBusy();
    renderSeams();
    renderResult();
    const n = st.videos.length;
    const a = $("btnAnalyze"), m = $("btnRender");
    if (st.busy === "analyze") { a.textContent = "중지"; a.disabled = false; a.dataset.mode = "stop"; }
    else { a.textContent = st.seams ? "다시 찾기" : "후보 찾기"; a.disabled = !st.can_analyze; a.dataset.mode = "go"; }
    if (st.busy === "render") { m.textContent = "중지"; m.disabled = false; m.dataset.mode = "stop"; }
    else { m.textContent = "이어 붙이기"; m.disabled = !st.can_render; m.dataset.mode = "go"; }
    if (st.busy === "render") a.disabled = true;
    if (st.busy === "analyze") m.disabled = true;
    $("btnAdd").disabled = !!st.busy || n >= st.max;
    $("btnFolder").disabled = !st.result;
    if (st.busy === "render") pv.pause();
  }

  /* ------------------------------------------------------------ 미리보기 */
  const pv = {
    frames: [], seamAt: 0, fps: 30, speed: 1, i: 0, timer: null, playing: false, key: null, req: 0,
    show() {
      if (!this.frames.length) return;
      $("pvImg").src = "data:image/jpeg;base64," + this.frames[this.i];
      $("pvPos").style.width = (100 * this.i / Math.max(1, this.frames.length - 1)) + "%";
    },
    tick() {
      this.i = (this.i + 1) % this.frames.length;
      // 한 바퀴 돌 때마다 맨 앞에서 잠깐 멈춘다
      const delay = this.i === 0 ? 500 : 1000 / (this.fps * this.speed);
      this.show();
      this.timer = setTimeout(() => this.tick(), delay);
    },
    play() { this.stop(); this.playing = true; $("pvPlay").textContent = "멈춤"; this.timer = setTimeout(() => this.tick(), 1000 / (this.fps * this.speed)); },
    pause() { this.stop(); this.playing = false; $("pvPlay").textContent = "재생"; },
    rewind() { this.pause(); this.i = 0; this.show(); },
    stop() { clearTimeout(this.timer); this.timer = null; },
  };

  function hidePreview() { pv.pause(); pv.frames = []; pv.key = null; $("preview").hidden = true; }

  async function loadPreview(seam, idx) {
    if (!st.seams || st.busy) return;
    const s = st.seams[seam], c = s.cands[idx];
    const req = ++pv.req;
    $("preview").hidden = false;
    $("preview").classList.add("loading");
    $("pvTitle").textContent = `이음매 ${seam + 1} · ${c.keeps_first_clip ? "앞 영상 끝까지" : idx + 1 + "순위"} 미리보기`;
    const on = [s.color && "색감 맞춤", s.align && "위치 맞춤", s.morph && "보간"].filter(Boolean);
    $("pvSub").textContent = `${s.from} → ${s.to}` + (on.length ? ` · ${on.join("·")}` : " · 자르기만");
    pv.pause();
    // 아래쪽 이음매를 고른 경우에도 미리보기가 보이도록 화면을 옮긴다
    const box = $("preview").getBoundingClientRect(), wrap = $("listWrap").getBoundingClientRect();
    if (box.top < wrap.top || box.bottom > wrap.bottom) $("preview").scrollIntoView({ behavior: "smooth", block: "start" });
    const r = await api.preview(seam, idx);
    if (req !== pv.req) return;               // 그사이 다른 후보를 눌렀으면 버린다
    $("preview").classList.remove("loading");
    if (!r) { showToast("미리보기를 만들지 못했어요.", true); return; }
    pv.frames = r.frames; pv.seamAt = r.seam_at; pv.fps = r.fps; pv.i = 0; pv.key = seam + ":" + idx;
    $("pvSeam").style.left = (100 * (r.seam_at - 0.5) / Math.max(1, r.frames.length - 1)) + "%";
    pv.show();
    pv.play();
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
  $("drop").onclick = () => { if (!st.busy) api.pick_files(); };
  $("drop").addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && !st.busy) { e.preventDefault(); api.pick_files(); } });
  $("btnAnalyze").onclick = () => { if ($("btnAnalyze").dataset.mode === "stop") api.stop(); else { hidePreview(); api.analyze(); } };
  $("btnRender").onclick = () => ($("btnRender").dataset.mode === "stop" ? api.stop() : api.render());
  $("btnFolder").onclick = () => st.result && api.reveal(st.result);
  $("btnInfo").onclick = openInfo;
  $("btnInfoClose").onclick = () => ($("infoModal").hidden = true);
  $("btnLogs").onclick = () => api.open_logs();
  $("infoModal").addEventListener("click", (e) => { if (e.target.id === "infoModal") $("infoModal").hidden = true; });
  $("pvPlay").onclick = () => (pv.playing ? pv.pause() : pv.play());
  $("pvSpeed").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-speed]"); if (!b) return;
    pv.speed = Number(b.dataset.speed);
    $("pvSpeed").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    if (pv.playing) pv.play();
  });
  $("pvTrack").addEventListener("click", (e) => {
    if (!pv.frames.length) return;
    const r = $("pvTrack").getBoundingClientRect();
    pv.i = Math.max(0, Math.min(pv.frames.length - 1, Math.round((e.clientX - r.left) / r.width * (pv.frames.length - 1))));
    pv.pause(); pv.show();
  });

  $("list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const id = Number(btn.closest(".row").dataset.id);
    const act = btn.dataset.act;
    if (act === "remove") api.remove(id);
    else if (act === "up") api.move(id, -1);
    else if (act === "down") api.move(id, 1);
    else if (act === "last") api.save_last_frame(id);
    else if (act === "tail") api.save_tail(id);
  });

  $("seams").addEventListener("click", async (e) => {
    const c = e.target.closest(".cand"); if (!c || st.busy === "render") return;
    const seam = Number(c.closest(".seam").dataset.seam), idx = Number(c.dataset.idx);
    await api.choose(seam, idx);
    loadPreview(seam, idx);
  });
  $("seams").addEventListener("change", async (e) => {
    const inp = e.target.closest("input[data-opt]"); if (!inp) return;
    const seam = Number(inp.closest(".seam").dataset.seam);
    await api.set_option(seam, inp.dataset.opt, inp.checked);
    if (pv.key && pv.key.startsWith(seam + ":")) loadPreview(seam, st.seams[seam].chosen);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") $("infoModal").hidden = true;
    if (e.key === " " && pv.frames.length && !e.target.closest("button, input")) { e.preventDefault(); pv.playing ? pv.pause() : pv.play(); }
  });

  // 끌어다 놓기: 표시만 여기서 하고, 실제 파일 경로는 프로그램 쪽에서 받는다
  let dragDepth = 0;
  const hasFiles = (e) => e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
  document.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth++; $("panel").classList.add("dragging"); });
  document.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
  document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("panel").classList.remove("dragging"); } });
  document.addEventListener("drop", (e) => { e.preventDefault(); dragDepth = 0; $("panel").classList.remove("dragging"); });

  connect();
})();
