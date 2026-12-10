/* NO BGM CAT 영상 목록의 '듣기' 막대: 원본 / 기본값 / 더 강하게 결과를 같은 위치에서 바꿔 가며 듣는다.
   소리는 app.py 의 listen_open 으로 한 번 풀어 두고, listen_audio 로 0.5초씩 받아 끊김 없이 이어 튼다.
   막대 끝의 버튼으로 지금 듣는 결과를 편집 탭에 연다 (영상: 구간 채우기, 소리: 자르고 이어 붙이기). */
(function () {
  "use strict";
  const api = () => window.nbcApi;
  const ui = () => window.nbcUI;
  const CHUNK = 0.5, AHEAD = 1.2;
  const PLAY = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5v11l9-5.5z"/></svg>';
  const PAUSE = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5h3v11H4zM9 2.5h3v11H9z"/></svg>';
  const LABEL = { orig: "원본", default: "기본값", strong: "더 강하게" };

  let cur = null;      // {id, el, info, which, pos, keys}
  const P = { ctx: null, playing: false, token: 0, nodes: [], t0: 0, ctxT0: null, sched: 0, next: 0, endS: 0, raf: 0 };

  const fmt = (t) => { t = Math.max(0, t || 0); const m = Math.floor(t / 60), s = t - m * 60; return m + ":" + s.toFixed(1).padStart(4, "0"); };
  const keysOf = (j) => ["orig"].concat(j.output ? ["default"] : [], j.output_strong ? ["strong"] : []);
  const pathsKey = (j) => [j.play, j.play_strong].join("|");

  function close() {
    stop();
    if (!cur) return;
    const id = cur.id;
    cur.el.remove();
    cur = null;
    ui().refreshRow(id);
  }

  async function toggle(j) {
    if (cur && cur.id === j.id) { close(); return; }
    close();
    const row = document.querySelector(`.row[data-id="${j.id}"]`);
    if (!row) return;
    const el = document.createElement("li");
    el.className = "player-row";
    row.after(el);
    cur = { id: j.id, el, info: null, which: j.output_strong && j.strong ? "strong" : "default", pos: 0, keys: keysOf(j), pk: pathsKey(j) };
    ui().refreshRow(j.id);
    build(j);
    await load(j);
  }

  function build(j) {
    const keys = cur.keys;
    const lab = (k) => (k === "default" && keys.length === 2 ? "결과" : LABEL[k]);
    cur.el.innerHTML = `<button class="pp" type="button" title="재생 · 멈춤" disabled>${PLAY}</button>` +
      `<div class="seg" role="group">${keys.map((k) => `<button type="button" data-w="${k}" class="${k === cur.which ? "on" : ""}">${lab(k)}</button>`).join("")}</div>` +
      `<div class="mini" title="누르면 그 위치로"><canvas></canvas><i></i><span>불러오는 중…</span></div>` +
      `<span class="tm">0:00.0 / 0:00.0</span>` +
      `<button class="btn-sm" type="button" data-toedit title="지금 듣고 있는 결과를 편집 탭에서 열기">${j.is_audio ? "편집 탭에서 열기" : "편집 탭에서 구간 채우기"}</button>`;
    const el = cur.el;
    el.querySelector(".pp").onclick = () => (P.playing ? stop() : play(cur.pos));
    el.querySelector(".seg").onclick = (e) => {
      const b = e.target.closest("button[data-w]"); if (!b || !cur) return;
      const was = P.playing, at = P.playing ? playPos() : cur.pos;
      stop();
      cur.which = b.dataset.w;
      cur.pos = at;
      el.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
      updateEditBtn();
      draw();
      if (was) play(at);
    };
    // 진행 바: 누르거나 끌어서 위치 옮기기 (재생 중이면 놓은 자리부터 이어서)
    const mini = el.querySelector(".mini");
    let drag = null;
    const at = (e) => { const r = mini.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * cur.info.dur; };
    mini.onpointerdown = (e) => {
      if (!cur || !cur.info || e.button !== 0) return;
      e.preventDefault();
      mini.setPointerCapture(e.pointerId);
      drag = { resume: P.playing };
      stop();
      mini.classList.add("drag");
      cur.pos = at(e); draw();
    };
    mini.onpointermove = (e) => { if (!drag || !cur || !cur.info) return; cur.pos = at(e); draw(); };
    const end = () => { if (!drag) return; const d = drag; drag = null; mini.classList.remove("drag"); if (d.resume && cur) play(cur.pos); };
    mini.onpointerup = end;
    mini.onpointercancel = end;
    el.querySelector("[data-toedit]").onclick = toEdit;
    updateEditBtn();
  }

  function updateEditBtn() {
    const b = cur && cur.el.querySelector("[data-toedit]");
    if (!b) return;
    b.disabled = cur.which === "orig";
    b.title = cur.which === "orig" ? "원본이 아니라 결과를 듣는 중일 때 열 수 있어요" : "지금 듣고 있는 결과를 편집 탭에서 열기";
  }

  async function load(j) {
    const id = j.id;
    let info;
    try { info = await api().listen_open(id); } catch (e) { info = { error: "소리를 불러오지 못했어요." }; }
    if (!cur || cur.id !== id) return;
    if (!info || info.error) { cur.el.querySelector(".mini span").textContent = (info && info.error) || "소리를 불러오지 못했어요."; return; }
    cur.info = info;
    if (!info.which[cur.which]) cur.which = "default" in info.which ? "default" : "orig";
    cur.el.querySelector(".mini span").textContent = "";
    cur.el.querySelector(".pp").disabled = false;
    cur.el.querySelectorAll(".seg button").forEach((x) => { x.classList.toggle("on", x.dataset.w === cur.which); x.disabled = !info.which[x.dataset.w]; });
    updateEditBtn();
    draw();
  }

  function draw() {
    if (!cur || !cur.info) return;
    const cv = cur.el.querySelector("canvas"), W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = cur.info.which[cur.which];
    if (!w) return;
    const pk = w.peaks, n = pk.length, mid = H / 2, xph = (cur.pos / cur.info.dur) * W;
    if (cur.info.norm == null) {     // 원본·결과 중 가장 큰 소리에 맞춰 키운다 (서로 비교할 수 있게 같은 비율)
      let m = 0.02; Object.values(cur.info.which).forEach((x) => x.peaks.forEach((v) => { if (v > m) m = v; }));
      cur.info.norm = 1 / m;
    }
    for (let x = 0; x < W; x += 2) {
      const i0 = Math.floor((x / W) * n), i1 = Math.max(i0 + 1, Math.floor(((x + 2) / W) * n));
      let v = 0; for (let i = i0; i < i1 && i < n; i++) v = Math.max(v, pk[i]);
      const a = Math.max(0.5, Math.min(1, v * cur.info.norm) * (mid - 1));
      g.fillStyle = x < xph ? (cur.which === "orig" ? "#7a7a7a" : "#EE2B3F") : (cur.which === "orig" ? "#c9c9c9" : "#f2a7af");
      g.fillRect(x, mid - a, 1.5, 2 * a);
    }
    drawPh(true);
  }
  function drawPh(noRedraw) {
    if (!cur || !cur.info) return;
    const W = cur.el.querySelector(".mini").clientWidth;
    cur.el.querySelector(".mini i").style.left = (cur.pos / Math.max(cur.info.dur, 1e-6)) * W + "px";
    cur.el.querySelector(".tm").textContent = `${fmt(cur.pos)} / ${fmt(cur.info.dur)}`;
    if (!noRedraw && !P.playing) draw();
  }

  /* ------------------------------------------------------------ 재생 */
  async function play(from) {
    stop();
    if (!cur || !cur.info) return;
    const info = cur.info, w = info.which[cur.which];
    if (!w) return;
    if (from >= info.dur - 0.05) from = 0;
    try {
      if (!P.ctx || P.ctx.sampleRate !== info.sr) { if (P.ctx) P.ctx.close(); P.ctx = new AudioContext({ sampleRate: info.sr, latencyHint: "interactive" }); }
      await P.ctx.resume();
    } catch (e) { ui().toast("소리를 재생할 수 없어요.", true); return; }
    const tok = ++P.token;
    Object.assign(P, { playing: true, t0: from, ctxT0: null, next: Math.round(from * info.sr), endS: w.n, id: cur.id, which: cur.which, sr: info.sr, ch: info.ch });
    cur.pos = from;
    cur.el.querySelector(".pp").innerHTML = PAUSE;
    pump(tok);
    P.raf = requestAnimationFrame(tick);
  }
  async function pump(tok) {
    const ctx = P.ctx, sr = P.sr, ch = P.ch;
    while (P.playing && tok === P.token && P.next < P.endS) {
      if (P.ctxT0 != null && P.sched - ctx.currentTime > AHEAD) { await new Promise((r) => setTimeout(r, 120)); continue; }
      const n = Math.min(Math.round(sr * CHUNK), P.endS - P.next);
      let b64;
      try { b64 = await api().listen_audio(P.id, P.which, P.next, n); } catch (e) { stop(); return; }
      if (!P.playing || tok !== P.token) return;
      if (!b64) { stop(); return; }
      const bin = atob(b64), u8 = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
      const i16 = new Int16Array(u8.buffer), len = Math.floor(i16.length / ch);
      if (!len) break;
      const buf = ctx.createBuffer(ch, len, sr);
      for (let c = 0; c < ch; c++) { const d = buf.getChannelData(c); for (let i = 0; i < len; i++) d[i] = i16[i * ch + c] / 32768; }
      const node = ctx.createBufferSource();
      node.buffer = buf; node.connect(ctx.destination);
      const now = ctx.currentTime;
      if (P.ctxT0 == null) { P.ctxT0 = now + 0.05; P.sched = P.ctxT0; }
      else if (P.sched < now + 0.01) { const lag = now + 0.03 - P.sched; P.ctxT0 += lag; P.sched += lag; }
      node.start(P.sched);
      P.sched += len / sr;
      P.nodes.push(node);
      node.onended = () => { const i = P.nodes.indexOf(node); if (i >= 0) P.nodes.splice(i, 1); };
      P.next += len;
    }
  }
  const playPos = () => (P.ctxT0 == null ? P.t0 : P.t0 + Math.max(0, P.ctx.currentTime - P.ctxT0));
  function tick() {
    if (!P.playing || !cur) return;
    const t = playPos(), end = P.endS / P.sr;
    if (t >= end - 1e-3 && P.next >= P.endS) { stop(); cur.pos = 0; draw(); return; }
    cur.pos = Math.min(t, end);
    draw();
    P.raf = requestAnimationFrame(tick);
  }
  function stop() {
    if (!P.playing) return;
    if (cur && P.ctxT0 != null) cur.pos = Math.min(playPos(), P.endS / P.sr);
    P.playing = false; P.token++;
    cancelAnimationFrame(P.raf);
    P.nodes.forEach((n) => { try { n.stop(); } catch (e) { /* 이미 끝남 */ } });
    P.nodes = [];
    if (cur) { cur.el.querySelector(".pp").innerHTML = PLAY; drawPh(); }
  }

  /* ------------------------------------------------------------ 편집 탭으로 */
  function toEdit() {
    if (!cur || cur.which === "orig") return;
    const j = ui().job(cur.id);
    if (!j) return;
    const strong = cur.which === "strong";
    const item = { path: strong ? j.play_strong : j.play, as: strong ? j.output_strong : j.output };
    if (!item.path) return;
    stop();
    if (window.nbcEdit) window.nbcEdit.openItem(item, !j.is_audio);
  }

  /* ------------------------------------------------------------ 목록이 바뀔 때 */
  function update(j) {
    if (!cur || cur.id !== j.id) return;
    if (j.status === "running") { stop(); cur.el.querySelector(".pp").disabled = true; return; }   // '더 강하게' 처리 중: 끝나면 다시 연다
    if (j.status !== "done") { close(); return; }
    if (cur.info) cur.el.querySelector(".pp").disabled = false;
    const keys = keysOf(j);
    if (keys.join() !== cur.keys.join() || (pathsKey(j) !== cur.pk && keys.length !== cur.keys.length)) {
      stop();
      cur.keys = keys; cur.pk = pathsKey(j); cur.info = null;
      if (j.strong && j.output_strong) cur.which = "strong";
      build(j);
      load(j);
    }
  }

  window.addEventListener("resize", () => { if (cur && cur.info) draw(); });
  document.addEventListener("keydown", (e) => {
    if (!cur || !cur.info || e.key !== " " || window.nbcUI.tab() !== "list") return;
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "select" || !document.getElementById("confirmModal").hidden) return;
    e.preventDefault();
    if (P.playing) stop(); else play(cur.pos);
  });
  window.nbcPlayer = { toggle, close, update, stop, openId: () => (cur ? cur.id : null) };
})();
