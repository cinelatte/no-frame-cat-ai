/* NO FRAME CAT 창 화면. 처리 엔진과는 window.pywebview.api 로만 주고받는다. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let api = null;
  let st = { mode: "join", videos: [], seams: null, busy: null, progress: 0, message: "", result: null, max: 4,
    cm: { videos: [], ref: null, strength: {}, info: null, results: [] } };
  let toastTimer = null;

  const X_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3 3l10 10M13 3L3 13"/></svg>';
  const UP_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10l5-5 5 5"/></svg>';
  const SND_ON = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8h3l4-3v10l-4-3H3z" fill="currentColor"/><path d="M13 7.5a3.5 3.5 0 010 5M15.5 5a7 7 0 010 10"/></svg>';
  const SND_OFF = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8h3l4-3v10l-4-3H3z" fill="currentColor"/><path d="M13 8l4 4M17 8l-4 4"/></svg>';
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
      "render", "stop", "save_last_frame", "save_tail", "reveal", "open_logs", "info", "set_trim", "trim_frames",
      "set_mode", "pick_out_dir", "set_out_dir", "cm_remove", "cm_set_ref", "cm_set_strength", "cm_analyze", "cm_preview", "cm_render"];
    const b = {};
    names.forEach((n) => (b[n] = call(n)));
    const es = new EventSource("/events");
    es.onmessage = (m) => window.nfc.onEvent(JSON.parse(m.data));
    return b;
  }

  async function boot() { st = await api.state(); render(); renderSound(); }

  /* ------------------------------------------------------------ 알림 */
  window.nfc = {
    onEvent(e) {
      const prevSeams = st.seams, prevInfo = st.cm && st.cm.info;
      if (e.state) st = e.state;
      switch (e.type) {
        case "notice": showToast(e.message, !!e.error); break;
        case "saved": showToast(e.message, false, e.path); break;
        case "analyze_done": if (st.seams) loadPreview(0, st.seams[0].chosen); break;
        case "render_done": pv.rewind(); break;
        case "cm_analyze_done": { const t = cmTargets(); if (st.cm.info && t.length) { cmSel = t[0].id; loadCmp(); } break; }
      }
      if (e.type === "progress") { renderBusy(); return; }
      if (e.type === "cm") { renderCmValues(); return; }
      if (!st.seams && prevSeams) hidePreview();
      if (!st.cm.info && prevInfo) hideCmp();
      render();
      if (e.type === "busy" && st.busy === "render") $("result").scrollIntoView({ behavior: "smooth", block: "nearest" });
      if (e.type === "busy" && st.busy === "cm_render") $("cmResult").scrollIntoView({ behavior: "smooth", block: "nearest" });
    },
  };

  /* ------------------------------------------------------------ 그리기 */
  const fmtDur = (s) => { s = s || 0; const m = Math.floor(s / 60), r = s - m * 60; return m + ":" + r.toFixed(1).padStart(4, "0"); };
  const fmtSize = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + "GB" : (b / 1e6).toFixed(1) + "MB");
  const fmtFps = (f) => (Math.abs(f - Math.round(f)) < 0.01 ? Math.round(f) : f.toFixed(2)) + "fps";
  const sec = (s) => (s || 0).toFixed(2) + "초";
  const baseName = (p) => (p || "").split(/[\\/]/).pop();
  const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const isColor = () => st.mode === "color";
  const cmBusy = () => st.busy === "cm_analyze" || st.busy === "cm_render";

  // 이어 붙이기는 모두 24fps 로 다룬다: 다른 초당 프레임 수면 "30→24fps" 로 표시
  const fpsText = (v) => (v.cad_type && v.cad_type !== "24" ? `${fmtFps(v.fps).replace("fps", "")}→24fps` : fmtFps(v.fps));
  function videoSub(v) {
    if (v.status === "loading") return v.message || "영상 정보 읽는 중…";
    if (v.status !== "ready") return "";
    return `${fmtDur(v.duration)} · ${v.w}×${v.h} · ${fpsText(v)} · ${fmtSize(v.size)}`;
  }

  function rowHtml(v, i, n) {
    const busy = !!st.busy;
    let sub = esc(videoSub(v));
    if (v.status === "ready" && v.trim) sub = `<span class="trim-tag">자름 · ${v.kept.toFixed(2)}초 남김</span> · 원본 ${esc(fmtDur(v.duration))} · ${v.w}×${v.h} · ${esc(fpsText(v))}`;
    const errLine = v.status === "error" ? `<div class="err-line">${esc(v.message)}</div>` : "";
    const ready = v.status === "ready";
    const saving = v.busy === "lastframe" ? "마지막 프레임 저장 중…" : v.busy === "tail" ? "끝부분 저장 중…" : "";
    if (saving) sub = esc(saving);
    const acts =
      `<button class="mv" data-act="up" ${i === 0 || busy ? "disabled" : ""} aria-label="위로" title="위로">${UP_ICON}</button>` +
      `<button class="mv" data-act="down" ${i === n - 1 || busy ? "disabled" : ""} aria-label="아래로" title="아래로">${DOWN_ICON}</button>` +
      `<button class="btn-sm" data-act="trim" ${ready && !busy ? "" : "disabled"} title="앞·끝과 중간의 필요 없는 부분을 1프레임 단위로 잘라요 (원본은 그대로)">자르기</button>` +
      `<button class="btn-sm" data-act="last" ${ready && !v.busy ? "" : "disabled"} title="원본의 실제 맨 마지막 프레임을 PNG 로 저장 (원본이름_lastframe.png)">마지막 프레임</button>` +
      `<button class="btn-sm" data-act="tail" ${ready && !v.busy ? "" : "disabled"} title="원본의 마지막 2초를 영상으로 저장 (원본이름_tail.mp4)">끝부분 2초</button>` +
      `<button class="x" data-act="remove" ${busy ? "disabled" : ""} aria-label="목록에서 빼기" title="목록에서 빼기">${X_ICON}</button>`;
    return `<span class="ord">${i + 1}</span><div class="meta"><div class="name" title="${esc(v.path)}">${esc(v.name)}</div>` +
      `<div class="sub" title="${esc(videoSub(v) + (v.cad_label ? "\n" + v.cad_label : ""))}">${sub}</div></div><div class="acts">${acts}</div>${errLine}`;
  }

  function fillList(ol, videos, htmlFn) {
    ol.innerHTML = "";
    videos.forEach((v, i) => {
      const li = document.createElement("li");
      li.className = "row " + v.status;
      li.dataset.id = v.id;
      li.innerHTML = htmlFn(v, i, videos.length);
      ol.appendChild(li);
    });
  }

  function renderList() {
    const n = st.videos.length;
    fillList($("list"), st.videos, rowHtml);
    $("listWrap").classList.toggle("has-items", n > 0);
    const ready = st.videos.filter((v) => v.status === "ready").length;
    let hint = "";
    if (n === 1) hint = "영상을 하나 더 올리면 이어 붙일 수 있어요.";
    else if (n >= 2 && !st.seams && !st.busy && ready === n) hint = "후보 찾기를 누르면 이음매마다 잘 맞는 지점을 찾아요. 필요 없는 부분은 먼저 '자르기'로 잘라 두세요.";
    $("hint").textContent = hint;
  }

  function gradeClass(g) { return g === "잘 맞음" ? "g1" : g === "보통" ? "g2" : "g3"; }

  // 보통 후보의 순위 (멈춘 구간·하드컷 후보는 빼고 센다)
  function candName(s, j) {
    const c = s.cands[j];
    if (c.kind === "overlap") return "멈춘 구간 겹치기";
    if (c.kind === "hardcut") return "그대로 잇기";
    if (c.keeps_first_clip) return "앞 영상 끝까지";
    return `${s.cands.slice(0, j + 1).filter((x) => x.kind === "cut" && !x.keeps_first_clip).length}순위`;
  }

  function candHtml(s, c, j, on) {
    const name = candName(s, j);
    let tag = `<span class="grade ${gradeClass(c.grade)}">${esc(c.grade)}</span>`, body;
    if (c.kind === "overlap") {
      tag = `<span class="grade g1">추천</span>`;
      body = `앞뒤 영상을 자르지 않고<br>멈춘 구간끼리 겹쳐 보간 (최대 ${c.lmax_sec}초)`;
    } else if (c.kind === "hardcut") {
      tag = `<span class="grade g1">하드컷</span>`;
      body = c.color_ok === false ? `자르지 않고 바로 붙임<br>같은 물체가 없어 색감은 그대로` : (c.color_info && c.color_info.method === "scene" ? `자르지 않고 바로 붙임<br>장면이 달라 밝기·재질별로 앞 영상 색감에 맞춤` : `자르지 않고 바로 붙임<br>색감만 앞 영상에 맞춤`);
    } else {
      const cut = c.cut_a_sec === 0 ? "앞 영상은 자르지 않음" : `앞 영상 끝 ${c.cut_a_sec}초 잘라냄`;
      body = `${cut}<br>뒤 영상 앞 ${c.cut_b_sec}초 잘라냄`;
    }
    return `<button type="button" class="cand${on ? " on" : ""}${c.kind !== "cut" ? " special" : ""}" data-idx="${j}" aria-pressed="${on}">` +
      `<div class="c1">${name}${tag}</div><div class="c2">${body}</div></button>`;
  }

  function lenHtml(s, c, lock) {
    const lens = [0.25, 0.5, 1];
    const off = lock || c.kind === "hardcut" || (c.kind === "cut" && !s.morph);
    let note = "";
    if (c.kind === "overlap" && s.morph_len > c.lmax_sec + 1e-6) note = `<span class="len-note">→ ${c.lmax_sec}초로 줄임 (멈춘 구간 길이)</span>`;
    return `<div class="lens" title="이음매에서 앞 영상이 뒤 영상으로 넘어가는 시간"><span class="len-label">보간 길이</span>` +
      lens.map((v) => `<button type="button" data-len="${v}" class="${c.kind !== "hardcut" && Math.abs(s.morph_len - v) < 1e-6 ? "on" : ""}" ${off ? "disabled" : ""}>${v}초</button>`).join("") +
      note + `</div>`;
  }

  function renderSeams() {
    const box = $("seams");
    if (!st.seams) { box.innerHTML = ""; return; }
    const lock = st.busy === "render";
    box.innerHTML = st.seams.map((s) => {
      const c = s.cands[s.chosen], k = c.kind;
      // 하드컷: 위치·보간 없음 / 멈춘 구간: 보간이 위치까지 넘겨 주므로 위치 맞춤은 쓰지 않고 보간은 항상 켬
      const alignOff = lock || k !== "cut", morphOff = lock || k !== "cut";
      const alignOn = k === "cut" ? s.align : false, morphOn = k === "cut" ? s.morph : k === "overlap";
      const alignTip = k === "overlap" ? "멈춘 구간 겹치기에서는 보간이 위치까지 서서히 맞춰 줘요" : k === "hardcut" ? "하드컷에서는 위치를 맞추지 않아요" : "뒤 영상의 화면을 살짝 밀고 확대해서 앞 영상 위치에 맞춰요 (최대 5% 확대)";
      const colorTip = k === "hardcut" ? (c.color_ok === false ? "두 숏에서 같은 물체를 찾지 못해 색감은 바꾸지 않아요 (밝기·색 차이가 연출일 수 있어서)" : (c.color_info && c.color_info.method === "scene" ? "두 숏이 서로 다른 장면이라, 같은 밝기의 곳끼리 비교해 뒤 영상 전체의 색감을 앞 영상 쪽으로 맞춰요 (얼굴은 덜 바꿔요)" : "두 숏에서 같은 물체를 찾아 뒤 영상 전체의 색감을 앞 영상에 맞춰요")) : "뒤 영상 전체의 색감을 앞 영상에 맞춰요 (밝기·대비·색 기울기·색별 차이)";
      return `<div class="seam" data-seam="${s.index}"><div class="seam-head"><h3>이음매 ${s.index + 1}</h3>` +
        `<span class="from">${esc(s.from)} → ${esc(s.to)}</span>` +
        (s.hardcut ? `<span class="hc-tag" title="두 영상이 이어지는 장면이 아니라 서로 다른 숏으로 보여요. 다른 후보를 골라 이어 붙일 수도 있어요.">하드컷으로 보여요</span>` : "") + `</div>` +
        `<div class="cands">${s.cands.map((cc, j) => candHtml(s, cc, j, j === s.chosen)).join("")}</div>` +
        `<div class="opts">` +
        `<label class="chk" title="${colorTip}"><input type="checkbox" data-opt="color" ${s.color ? "checked" : ""} ${lock ? "disabled" : ""}><span class="box" aria-hidden="true"></span><span>색감 맞춤</span></label>` +
        `<label class="chk" title="${alignTip}"><input type="checkbox" data-opt="align" ${alignOn ? "checked" : ""} ${alignOff ? "disabled" : ""}><span class="box" aria-hidden="true"></span><span>위치 맞춤</span></label>` +
        `<label class="chk" title="이음매 앞뒤를 중간 모습으로 만들어 부드럽게 넘겨요 (보통 후보는 모핑·디졸브 중 고름)"><input type="checkbox" data-opt="morph" ${morphOn ? "checked" : ""} ${morphOff ? "disabled" : ""}><span class="box" aria-hidden="true"></span><span>보간</span></label>` +
        `<label class="chk" title="${k === "cut" ? "이음매 앞뒤 움직임 속도가 크게 다르면 0.5~1초에 걸쳐 서서히 빨라지거나 느려지게 해요" : "이 후보에서는 속도를 맞추지 않아요"}"><input type="checkbox" data-opt="speed" ${k === "cut" && s.speed ? "checked" : ""} ${lock || k !== "cut" ? "disabled" : ""}><span class="box" aria-hidden="true"></span><span>속도 맞춤</span></label>` +
        `<label class="chk" title="${k === "cut" ? "이음매에서 뒤 영상의 선명도를 앞 영상에 맞추고 2초에 걸쳐 원래대로 돌려요" : k === "overlap" ? "멈춘 구간 겹치기는 긴 보간이 질감까지 넘겨 줘요" : "하드컷에서는 선명도를 맞추지 않아요"}"><input type="checkbox" data-opt="sharp" ${k === "cut" && s.sharp ? "checked" : ""} ${lock || k !== "cut" ? "disabled" : ""}><span class="box" aria-hidden="true"></span><span>선명도 맞춤</span></label>` +
        lenHtml(s, c, lock) + `</div></div>`;
    }).join("");
  }

  // 진행 막대: 분석은 목록 아래 칸, 저장은 결과 띠 자리(끝나면 같은 자리에서 결과로 바뀜)
  function progressBar(r, label) {
    const pct = Math.round((st.progress || 0) * 100);
    if (r.dataset.mode !== "progress") {
      r.dataset.mode = "progress";
      r.hidden = false;
      r.innerHTML = `<span class="msg"></span><div class="res-track"><div class="res-fill"></div></div><span class="res-pct"></span>`;
    }
    r.querySelector(".msg").textContent = st.message || label;
    r.querySelector(".res-fill").style.width = pct + "%";
    r.querySelector(".res-pct").textContent = pct + "%";
  }

  function renderBusy() {
    const b = st.busy;
    const pct = Math.round((st.progress || 0) * 100);
    $("busy").hidden = b !== "analyze";
    $("cmBusy").hidden = b !== "cm_analyze";
    if (b === "analyze") {
      $("busyMsg").textContent = st.message || "후보 찾는 중";
      $("busyFill").style.width = pct + "%";
      $("busyPct").textContent = pct + "%";
    }
    if (b === "cm_analyze") {
      $("cmBusyMsg").textContent = st.message || "색감 분석 중";
      $("cmBusyFill").style.width = pct + "%";
      $("cmBusyPct").textContent = pct + "%";
    }
    if (b === "render") progressBar($("result"), "이어 붙이는 중");
    if (b === "cm_render") progressBar($("cmResult"), "저장 중");
  }

  function renderOutDir() {
    const p = $("odPath");
    if (st.out_dir) { p.textContent = st.out_dir; p.title = st.out_dir; p.classList.remove("def"); }
    else { p.textContent = "첫 영상과 같은 폴더"; p.title = "폴더를 고르지 않으면 첫 번째 영상과 같은 폴더에 저장해요"; p.classList.add("def"); }
    $("outDir").hidden = !st.seams;
    $("btnOutDir").disabled = st.busy === "render";
  }

  function renderResult() {
    const r = $("result");
    if (st.busy === "render") { renderBusy(); return; }
    if (st.result && !st.busy) {
      r.dataset.mode = "done";
      r.hidden = false;
      r.innerHTML = `<span class="msg">저장했어요 · ${esc(baseName(st.result))}</span><button type="button">폴더 열기</button>`;
      r.querySelector("button").onclick = () => api.reveal(st.result);
    } else { r.dataset.mode = ""; r.hidden = true; }
  }

  function render() {
    const color = isColor();
    $("listWrap").hidden = color;
    $("cmWrap").hidden = !color;
    $("tabs").querySelectorAll("button").forEach((b) => {
      const on = b.dataset.mode === st.mode;
      b.classList.toggle("on", on);
      b.setAttribute("aria-selected", on);
      b.disabled = !!st.busy && !on;
    });
    renderList();
    $("work").hidden = !(st.busy === "analyze" || st.busy === "render" || st.seams);
    renderSeams();
    renderDual();
    renderOutDir();
    renderResult();
    renderCm();
    renderBusy();
    const list = color ? st.cm.videos : st.videos;
    const n = list.length;
    $("count").textContent = n + "개" + (n ? ` / 최대 ${st.max}개` : "");
    const a = $("btnAnalyze"), m = $("btnRender");
    if (color) {
      if (st.busy === "cm_analyze") { a.textContent = "중지"; a.disabled = false; a.dataset.mode = "stop"; }
      else { a.textContent = st.cm.info ? "다시 분석" : "색감 분석"; a.disabled = !st.cm.can_analyze; a.dataset.mode = "go"; }
      if (st.busy === "cm_render") { m.textContent = "중지"; m.disabled = false; m.dataset.mode = "stop"; }
      else { m.textContent = "저장"; m.disabled = !st.cm.can_render; m.dataset.mode = "go"; }
      if (st.busy === "cm_render") a.disabled = true;
      if (st.busy === "cm_analyze") m.disabled = true;
      $("btnFolder").disabled = !(st.cm.results && st.cm.results.length);
    } else {
      if (st.busy === "analyze") { a.textContent = "중지"; a.disabled = false; a.dataset.mode = "stop"; }
      else { a.textContent = st.seams ? "다시 찾기" : "후보 찾기"; a.disabled = !st.can_analyze; a.dataset.mode = "go"; }
      if (st.busy === "render") { m.textContent = "중지"; m.disabled = false; m.dataset.mode = "stop"; }
      else { m.textContent = "이어 붙이기"; m.disabled = !st.can_render; m.dataset.mode = "go"; }
      if (st.busy === "render") a.disabled = true;
      if (st.busy === "analyze") m.disabled = true;
      $("btnFolder").disabled = !st.result;
    }
    $("btnAdd").disabled = !!st.busy || n >= st.max;
    if (st.busy === "render") pv.pause();
  }

  /* ------------------------------------------------------------ 미리보기 (이어 붙이기) */
  // 미리보기 재생: 시계 기준으로 프레임을 고르고, 소리를 켜면 1배속에서만 같은 위치의 소리를 함께 재생한다
  const pv = {
    frames: [], frames2: null, seamAt: 0, fps: 30, speed: 1, i: 0, timer: null, playing: false, key: null, req: 0,
    sound: false, hasAudio: false, t0: 0,
    audio: $("pvAudio"),
    show() {
      if (!this.frames.length) return;
      $("pvImg").src = "data:image/jpeg;base64," + this.frames[this.i];
      if (this.frames2) $("pvImg2").src = "data:image/jpeg;base64," + this.frames2[this.i];
      $("pvPos").style.width = (100 * this.i / Math.max(1, this.frames.length - 1)) + "%";
    },
    frameMs() { return 1000 / (this.fps * this.speed); },
    audible() { return this.sound && this.hasAudio && this.speed === 1 && this.playing; },
    syncAudio() {
      const a = this.audio;
      if (!this.audible()) { if (!a.paused) a.pause(); return; }
      const t = this.i / this.fps;
      if (a.paused) { try { a.currentTime = t; } catch (e) {} a.play().catch(() => {}); }
      else if (Math.abs(a.currentTime - t) > 0.12) { try { a.currentTime = t; } catch (e) {} }
    },
    tick() {
      const n = this.frames.length, now = performance.now();
      // 소리가 나는 동안은 소리 위치를 기준으로 프레임을 골라 화면과 소리를 딱 맞춘다
      const byAudio = this.audible() && !this.audio.paused && this.audio.currentTime > 0;
      const next = byAudio ? Math.floor(this.audio.currentTime * this.fps) : Math.floor((now - this.t0) / this.frameMs());
      if (byAudio) this.t0 = now - next * this.frameMs();
      if (next >= n) {
        // 한 바퀴 돌면 맨 앞에서 잠깐 멈춘다 (소리도 함께 멈췄다가 다시 시작)
        this.i = 0; this.show(); this.audio.pause();
        this.timer = setTimeout(() => { this.t0 = performance.now(); this.show(); this.syncAudio(); this.loop(); }, 500);
        return;
      }
      if (next !== this.i) { this.i = next; this.show(); }
      if (!byAudio) this.syncAudio();
      this.loop();
    },
    loop() { this.timer = setTimeout(() => this.tick(), Math.max(4, this.frameMs() / 2)); },
    play() {
      this.stop(); this.playing = true; $("pvPlay").textContent = "멈춤";
      this.t0 = performance.now() - this.i * this.frameMs();
      this.syncAudio(); this.loop();
    },
    pause() { this.stop(); this.playing = false; $("pvPlay").textContent = "재생"; this.audio.pause(); },
    rewind() { this.pause(); this.i = 0; this.show(); },
    stop() { clearTimeout(this.timer); this.timer = null; },
  };

  // 보통 후보: 왼쪽 모핑, 오른쪽 디졸브. 추천과 저장에 쓸 쪽(선택)을 표시한다
  function renderDual() {
    const dual = !!pv.frames2 && pv.key != null;
    $("preview").classList.toggle("dual", dual);
    $("pvScrB").hidden = !dual;
    if (!dual) { $("pvScrA").classList.remove("sel"); return; }
    const seam = Number(pv.key.split(":")[0]), s = st.seams && st.seams[seam];
    const sel = s ? (s.blend === "auto" ? (pv.rec || "morph") : s.blend) : (pv.rec || "morph");
    const tag = (name, b) => `<span>${name}</span>` + (pv.rec === b ? `<span class="rec">추천</span>` : "") + (sel === b ? `<span class="rec">저장에 사용</span>` : "");
    $("pvTagA").innerHTML = tag("모핑", "morph");
    $("pvTagB").innerHTML = tag(`디졸브 ${pv.dfr || ""}프레임`, "dissolve");
    $("pvScrA").classList.toggle("sel", sel === "morph");
    $("pvScrB").classList.toggle("sel", sel === "dissolve");
    $("pvScrA").title = $("pvScrB").title = "눌러서 저장에 쓸 방식 고르기";
  }

  function renderSound() {
    const b = $("pvSound");
    b.disabled = !pv.hasAudio;
    b.setAttribute("aria-pressed", pv.sound && pv.hasAudio ? "true" : "false");
    b.innerHTML = pv.sound && pv.hasAudio ? SND_ON : SND_OFF;
    b.classList.toggle("dim", pv.speed !== 1);
    b.title = !pv.hasAudio ? "이 구간에는 소리가 없어요" : pv.speed !== 1 ? "느린 재생에서는 소리가 나지 않아요" : pv.sound ? "소리 끄기" : "소리 켜기";
  }

  function hidePreview() { pv.pause(); pv.frames = []; pv.frames2 = null; pv.key = null; pv.hasAudio = false; pv.audio.removeAttribute("src"); $("preview").hidden = true; }

  async function loadPreview(seam, idx) {
    if (!st.seams || st.busy) return;
    const s = st.seams[seam], c = s.cands[idx];
    const req = ++pv.req;
    $("preview").hidden = false;
    $("preview").classList.add("loading");
    $("pvTitle").textContent = `이음매 ${seam + 1} · ${candName(s, idx)} 미리보기`;
    const k = c.kind, len = k === "overlap" ? Math.min(s.morph_len, c.lmax_sec) : s.morph_len;
    const on = [s.color && (k === "hardcut" && c.color_ok === false ? "색감 그대로(같은 물체 없음)" : "색감 맞춤"), k === "cut" && s.align && "위치 맞춤",
      k === "cut" && s.sharp && "선명도 맞춤", k === "overlap" && `보간 ${len}초`, k === "cut" && s.morph && `모핑 ${len}초 / 디졸브`].filter(Boolean);
    $("pvSub").textContent = `${s.from} → ${s.to}` + (on.length ? ` · ${on.join("·")}` : k === "hardcut" ? " · 그대로 잇기" : " · 자르기만");
    pv.pause();
    // 아래쪽 이음매를 고른 경우에도 미리보기가 보이도록 화면을 옮긴다
    const box = $("preview").getBoundingClientRect(), wrap = $("listWrap").getBoundingClientRect();
    if (box.top < wrap.top || box.bottom > wrap.bottom) $("preview").scrollIntoView({ behavior: "smooth", block: "start" });
    const r = await api.preview(seam, idx);
    if (req !== pv.req) return;               // 그사이 다른 후보를 눌렀으면 버린다
    $("preview").classList.remove("loading");
    if (!r) { showToast("미리보기를 만들지 못했어요.", true); return; }
    pv.frames = r.frames; pv.frames2 = r.frames2 || null; pv.seamAt = r.seam_at; pv.fps = r.fps; pv.i = 0; pv.key = seam + ":" + idx;
    pv.rec = r.rec; pv.dfr = r.dissolve_frames;
    if (r.ramp) $("pvSub").textContent += ` · 속도 맞춤 ${r.ramp.sec}초(${r.ramp.side === "in" ? "뒤 영상 출발을 서서히" : "앞 영상 끝을 서서히"})`;
    renderDual();
    pv.hasAudio = !!r.audio;
    if (r.audio) pv.audio.src = "data:audio/wav;base64," + r.audio; else pv.audio.removeAttribute("src");
    renderSound();
    $("pvSeam").style.left = (100 * (r.seam_at - 0.5) / Math.max(1, r.frames.length - 1)) + "%";
    pv.show();
    pv.play();
  }

  /* ------------------------------------------------------------ 색감만 맞추기 */
  let cmSel = null, cmKey = "", cmpReq = 0, cmpTimer = null, cmpSplit = 50;
  const cmTargets = () => st.cm.videos.filter((v) => v.id !== st.cm.ref);
  const cmStrength = (id) => { const v = st.cm.strength[String(id)]; return v == null ? 100 : v; };

  function cmRowHtml(v, i) {
    const busy = !!st.busy;
    const ref = v.id === st.cm.ref;
    const refBtn = ref ? `<span class="ref-badge" title="나머지 컷을 이 컷의 색감에 맞춰요">기준 컷</span>` :
      `<button class="btn-sm" data-act="ref" ${busy ? "disabled" : ""} title="이 컷을 기준으로 바꾸기">기준으로</button>`;
    const errLine = v.status === "error" ? `<div class="err-line">${esc(v.message)}</div>` : "";
    return `<span class="ord">${i + 1}</span><div class="meta"><div class="name" title="${esc(v.path)}">${esc(v.name)}</div>` +
      `<div class="sub">${esc(videoSub(v))}</div></div><div class="acts">${refBtn}` +
      `<button class="x" data-act="remove" ${busy ? "disabled" : ""} aria-label="목록에서 빼기" title="목록에서 빼기">${X_ICON}</button></div>${errLine}`;
  }

  function methodText(info) {
    if (!info) return "";
    if (info.method === "pairs") {
      let t = `두 컷에서 같은 물체의 같은 지점 ${info.pairs.toLocaleString()}곳을 찾아 맞췄어요.`;
      if (info.de_before != null) t += ` 그 지점들의 색 차이 ${info.de_before} → ${info.de_after} (ΔE, 2 이하면 거의 구분 안 됨)`;
      return t;
    }
    if (info.method === "linear") return `두 컷에서 같은 물체의 같은 지점 ${info.pairs.toLocaleString()}곳을 찾아, 채널별 밝기·대비를 맞췄어요.`;
    return `두 컷이 서로 다른 장면이라(같은 지점 ${info.pairs}곳), 같은 밝기의 곳끼리 색 기울기를 비교해 맞췄어요. 얼굴은 잿빛이 되지 않게 덜 바꾸고, 어두운 연출은 크게 바꾸지 않아요.`;
  }

  function renderCm() {
    const cm = st.cm, n = cm.videos.length;
    fillList($("cmList"), cm.videos, cmRowHtml);
    $("cmWrap").classList.toggle("has-items", n > 0);
    const ready = cm.videos.filter((v) => v.status === "ready").length;
    let hint = "";
    if (n === 1) hint = "컷을 하나 더 올리면 색감을 맞출 수 있어요.";
    else if (n >= 2 && !cm.info && !st.busy && ready === n) hint = "기준 컷을 확인하고 색감 분석을 누르세요. 컷마다 고르게 장면을 뽑아 전체 평균으로 맞춰요.";
    $("cmHint").textContent = hint;
    $("cmWork").hidden = !(cmBusy() || cm.info);
    // 카드는 구성이 바뀔 때만 다시 만든다 (강도 막대를 끄는 중에 사라지지 않게)
    const key = JSON.stringify([cm.info ? Object.keys(cm.info) : null, cm.ref, st.busy]);
    if (key !== cmKey) {
      cmKey = key;
      if (!cm.info) $("cmCards").innerHTML = "";
      else {
        const lock = st.busy === "cm_render";
        $("cmCards").innerHTML = cmTargets().filter((v) => cm.info[String(v.id)]).map((v) => {
          const s = cmStrength(v.id);
          return `<div class="cm-card" data-id="${v.id}"><div class="seam-head"><h3>${esc(v.name)}</h3>` +
            `<span class="from">→ 기준 컷의 색감으로</span></div>` +
            `<div class="cm-line"><label for="cms${v.id}">강도</label><input type="range" id="cms${v.id}" min="0" max="100" value="${s}" ${lock ? "disabled" : ""}><span class="val">${s}%</span></div>` +
            `<div class="cm-method">${esc(methodText(cm.info[String(v.id)]))}</div></div>`;
        }).join("");
      }
    }
    renderCmValues();
    const r = $("cmResult");
    if (st.busy === "cm_render") renderBusy();
    else if (cm.results && cm.results.length && !st.busy) {
      r.dataset.mode = "done";
      r.hidden = false;
      const names = cm.results.map(baseName);
      r.innerHTML = `<span class="msg" title="${esc(names.join("\n"))}">저장했어요 · ${esc(names[0])}${names.length > 1 ? ` 외 ${names.length - 1}개` : ""}</span><button type="button">폴더 열기</button>`;
      r.querySelector("button").onclick = () => api.reveal(cm.results[0]);
    } else { r.dataset.mode = ""; r.hidden = true; }
  }

  function renderCmValues() {
    $("cmCards").querySelectorAll(".cm-card").forEach((c) => {
      c.classList.toggle("on", Number(c.dataset.id) === cmSel);
      const s = cmStrength(Number(c.dataset.id)), inp = c.querySelector("input");
      if (document.activeElement !== inp) inp.value = s;
      c.querySelector(".val").textContent = inp.value + "%";
    });
  }

  function hideCmp() { cmSel = null; $("cmPreview").hidden = true; }

  function setSplit(p) {
    cmpSplit = Math.max(0, Math.min(100, p));
    $("cmpAfter").style.clipPath = `inset(0 0 0 ${cmpSplit}%)`;
    $("cmpLine").style.left = cmpSplit + "%";
  }

  async function loadCmp(strength) {
    if (!st.cm.info || cmSel == null || st.busy) return;
    const v = st.cm.videos.find((x) => x.id === cmSel);
    if (!v) return;
    const req = ++cmpReq;
    $("cmPreview").hidden = false;
    $("cmPreview").classList.add("loading");
    const s = strength == null ? cmStrength(cmSel) : strength;
    $("cmpTitle").textContent = `${v.name} · 강도 ${s}%`;
    const r = await api.cm_preview(cmSel, Number($("cmpPos").value) / 1000, s);
    if (req !== cmpReq) return;
    $("cmPreview").classList.remove("loading");
    if (!r) { showToast("미리보기를 만들지 못했어요.", true); return; }
    $("cmpBefore").src = "data:image/jpeg;base64," + r.before;
    $("cmpAfter").src = "data:image/jpeg;base64," + r.after;
    $("cmpRef").src = "data:image/jpeg;base64," + r.ref;
    setSplit(cmpSplit);
  }

  function selectCm(id) {
    if (cmSel === id) return;
    cmSel = id;
    renderCmValues();
    loadCmp();
  }

  /* ------------------------------------------------------------ 자르기 창 */
  const tr = {
    id: null, fps: 24, n: 0, frames: [], i: 0, S: 0, E: 0, cuts: [], mark: null, timer: null, playing: false,
    kept(f) { return f >= this.S && f <= this.E && !this.cuts.some(([a, b]) => f >= a && f <= b); },
    keptCount() { let k = 0; for (let f = 0; f < this.n; f++) if (this.kept(f)) k++; return k; },
  };

  async function openTrim(id) {
    const v = st.videos.find((x) => x.id === id);
    if (!v) return;
    tr.id = id; tr.frames = []; tr.n = 0; tr.mark = null;
    $("trTitle").textContent = "자르기 · " + v.name;
    $("trimModal").hidden = false;
    $("trImg").removeAttribute("src");
    document.querySelector(".tr-screen").classList.add("loading");
    $("trLayer").innerHTML = ""; $("trCuts").innerHTML = ""; $("trSum").textContent = "";
    const r = await api.trim_frames(id);
    if (tr.id !== id || $("trimModal").hidden) return;
    document.querySelector(".tr-screen").classList.remove("loading");
    if (!r || !r.n) { showToast("프레임을 읽지 못했어요.", true); closeTrim(); return; }
    tr.fps = r.fps; tr.n = r.n; tr.frames = r.frames; tr.i = 0;
    const t = r.trim;
    tr.S = t ? Math.min(tr.n - 1, Math.round(t.start * tr.fps)) : 0;
    tr.E = t && t.end != null ? Math.max(tr.S, Math.round(t.end * tr.fps) - 1) : tr.n - 1;
    tr.cuts = t ? t.cuts.map(([a, b]) => [Math.round(a * tr.fps), Math.round(b * tr.fps) - 1]).filter(([a, b]) => b >= a) : [];
    $("trDur").textContent = `전체 ${sec(tr.n / tr.fps)} · ${tr.n}프레임 · 1프레임 ${(1 / tr.fps).toFixed(3)}초`;
    tr.i = tr.S;
    trDraw();
  }

  function closeTrim() { trPause(); $("trimModal").hidden = true; tr.id = null; tr.frames = []; }

  function trSeek(i) {
    if (!tr.n) return;
    tr.i = Math.max(0, Math.min(tr.n - 1, i));
    $("trImg").src = "data:image/jpeg;base64," + tr.frames[tr.i];
    $("trNow").textContent = `${sec(tr.i / tr.fps)} · ${tr.i + 1}번째 프레임`;
    $("trFlag").hidden = tr.kept(tr.i);
    $("trHead").style.left = (100 * (tr.i + 0.5) / tr.n) + "%";
  }

  function trDraw() {
    const n = tr.n, pct = (f) => (100 * f / n) + "%";
    const blocks = [];
    const off = (a, b) => { if (b >= a) blocks.push(`<div class="tr-off" style="left:${pct(a)};width:${pct(b - a + 1)}"></div>`); };
    off(0, tr.S - 1); off(tr.E + 1, n - 1);
    tr.cuts.forEach(([a, b]) => off(a, b));
    if (tr.mark != null) blocks.push(`<div class="tr-mark" style="left:${pct(tr.mark)}"></div>`);
    $("trLayer").innerHTML = blocks.join("");
    $("trCuts").innerHTML = tr.cuts.map(([a, b], k) =>
      `<li><span data-go="${a}" title="이 구간으로 가기">잘라낼 구간 ${k + 1} · ${sec(a / tr.fps)} ~ ${sec((b + 1) / tr.fps)} (${b - a + 1}프레임)</span>` +
      `<button class="x" type="button" data-del="${k}" aria-label="이 구간 되살리기" title="이 구간 되살리기">${X_ICON}</button></li>`).join("");
    const kept = tr.keptCount();
    $("trSum").innerHTML = `시작 ${sec(tr.S / tr.fps)} · 끝 ${sec((tr.E + 1) / tr.fps)}<br>중간 잘라낼 구간 ${tr.cuts.length}곳<br>` +
      `남는 길이 <b>${sec(kept / tr.fps)}</b> (${kept}프레임 / 원본 ${sec(tr.n / tr.fps)})`;
    $("trMarkOut").disabled = tr.mark == null;
    $("trMarkIn").textContent = tr.mark == null ? "구간 시작" : "구간 시작 다시";
    $("trTip").classList.toggle("on", tr.mark != null);
    $("trTip").textContent = tr.mark == null ? "잘라낼 구간의 첫 프레임에서 '구간 시작', 마지막 프레임에서 '구간 끝'을 누르세요."
      : `구간 시작 ${sec(tr.mark / tr.fps)} — 잘라낼 마지막 프레임으로 가서 '구간 끝'을 누르세요.`;
    trSeek(tr.i);
  }

  function addCut(a, b) {
    if (a > b) [a, b] = [b, a];
    const all = tr.cuts.concat([[a, b]]).sort((x, y) => x[0] - y[0]);
    const merged = [];
    all.forEach(([x, y]) => { const m = merged[merged.length - 1]; if (m && x <= m[1] + 1) m[1] = Math.max(m[1], y); else merged.push([x, y]); });
    tr.cuts = merged;
  }

  function trStep(s) {
    trPause();
    const d = s === "1s" ? Math.round(tr.fps) : s === "-1s" ? -Math.round(tr.fps) : Number(s);
    trSeek(tr.i + d);
  }

  function trNext(i) {
    if (!$("trSkip").checked) return i + 1 < tr.n ? i + 1 : null;
    for (let f = i + 1; f < tr.n; f++) if (tr.kept(f)) return f;
    return null;
  }

  function trPlay() {
    trPause();
    if ($("trSkip").checked && !tr.kept(tr.i)) { const f = trNext(tr.i); if (f == null) return; trSeek(f); }
    if (trNext(tr.i) == null) trSeek($("trSkip").checked ? tr.S : 0);
    tr.playing = true; $("trPlay").textContent = "멈춤";
    const tick = () => {
      const f = trNext(tr.i);
      if (f == null) { trPause(); return; }
      trSeek(f);
      tr.timer = setTimeout(tick, 1000 / tr.fps);
    };
    tr.timer = setTimeout(tick, 1000 / tr.fps);
  }

  function trPause() { clearTimeout(tr.timer); tr.timer = null; tr.playing = false; $("trPlay").textContent = "재생"; }

  async function applyTrim() {
    const id = tr.id;
    const untouched = tr.S === 0 && tr.E === tr.n - 1 && !tr.cuts.length;
    const t = untouched ? null : {
      start: tr.S / tr.fps,
      end: tr.E === tr.n - 1 ? null : (tr.E + 1) / tr.fps,
      cuts: tr.cuts.map(([a, b]) => [a / tr.fps, (b + 1) / tr.fps]),
    };
    if (t && tr.keptCount() < Math.max(2, Math.round(tr.fps * 0.5))) { showToast("남는 부분이 너무 짧아요. 0.5초 이상 남겨 주세요.", true); return; }
    const ok = await api.set_trim(id, t);
    if (ok) { closeTrim(); hidePreview(); }
  }

  function trTrackSeek(e) {
    const r = $("trTrack").getBoundingClientRect();
    trPause();
    trSeek(Math.floor((e.clientX - r.left) / r.width * tr.n));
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
  const pick = () => { if (!st.busy) api.pick_files(); };
  $("btnAdd").onclick = pick;
  ["drop", "cmDrop"].forEach((id) => {
    $(id).onclick = pick;
    $(id).addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
  });
  $("tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-mode]");
    if (b && b.dataset.mode !== st.mode) { pv.pause(); api.set_mode(b.dataset.mode); }
  });
  $("btnAnalyze").onclick = () => {
    if ($("btnAnalyze").dataset.mode === "stop") { api.stop(); return; }
    if (isColor()) { hideCmp(); api.cm_analyze(); } else { hidePreview(); api.analyze(); }
  };
  $("btnRender").onclick = () => {
    if ($("btnRender").dataset.mode === "stop") { api.stop(); return; }
    if (isColor()) { api.cm_render(); return; }
    // 기억해 둔 저장 폴더가 없어졌으면 폴더를 다시 고르고, 고르면 바로 이어 붙인다
    api.render().then(async (r) => { if (r === "need_dir" && await api.pick_out_dir()) api.render(); });
  };
  $("btnFolder").onclick = () => {
    if (isColor()) { if (st.cm.results && st.cm.results.length) api.reveal(st.cm.results[0]); }
    else if (st.result) api.reveal(st.result);
  };
  $("btnInfo").onclick = openInfo;
  $("btnInfoClose").onclick = () => ($("infoModal").hidden = true);
  $("btnLogs").onclick = () => api.open_logs();
  $("infoModal").addEventListener("click", (e) => { if (e.target.id === "infoModal") $("infoModal").hidden = true; });
  $("pvPlay").onclick = () => (pv.playing ? pv.pause() : pv.play());
  ["pvScrA", "pvScrB"].forEach((id) => $(id).addEventListener("click", async () => {
    if (!pv.frames2 || pv.key == null || st.busy === "render") return;
    const seam = Number(pv.key.split(":")[0]);
    await api.set_option(seam, "blend", $(id).dataset.blend);
    renderDual();
  }));
  $("pvSound").onclick = () => { pv.sound = !pv.sound; renderSound(); pv.syncAudio(); };
  $("btnOutDir").onclick = () => { if (st.busy !== "render") api.pick_out_dir(); };
  $("pvSpeed").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-speed]"); if (!b) return;
    pv.speed = Number(b.dataset.speed);
    $("pvSpeed").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    renderSound();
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
    else if (act === "trim") { pv.pause(); openTrim(id); }
    else if (act === "last") api.save_last_frame(id);
    else if (act === "tail") api.save_tail(id);
  });

  $("seams").addEventListener("click", async (e) => {
    const c = e.target.closest(".cand"); if (!c || st.busy === "render") return;
    const seam = Number(c.closest(".seam").dataset.seam), idx = Number(c.dataset.idx);
    await api.choose(seam, idx);
    loadPreview(seam, idx);
  });
  $("seams").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-len]"); if (!b || b.disabled || st.busy === "render") return;
    const seam = Number(b.closest(".seam").dataset.seam);
    await api.set_option(seam, "morph_len", Number(b.dataset.len));
    if (pv.key && pv.key.startsWith(seam + ":")) loadPreview(seam, st.seams[seam].chosen);
  });
  $("seams").addEventListener("change", async (e) => {
    const inp = e.target.closest("input[data-opt]"); if (!inp) return;
    const seam = Number(inp.closest(".seam").dataset.seam);
    await api.set_option(seam, inp.dataset.opt, inp.checked);
    if (pv.key && pv.key.startsWith(seam + ":")) loadPreview(seam, st.seams[seam].chosen);
  });

  // 색감만 맞추기 입력
  $("cmList").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const id = Number(btn.closest(".row").dataset.id);
    if (btn.dataset.act === "remove") api.cm_remove(id);
    else if (btn.dataset.act === "ref") api.cm_set_ref(id);
  });
  $("cmCards").addEventListener("click", (e) => {
    const c = e.target.closest(".cm-card");
    if (c && !e.target.closest("input")) selectCm(Number(c.dataset.id));
  });
  $("cmCards").addEventListener("input", (e) => {
    const inp = e.target.closest("input[type=range]"); if (!inp) return;
    const id = Number(inp.closest(".cm-card").dataset.id), s = Number(inp.value);
    inp.closest(".cm-card").querySelector(".val").textContent = s + "%";
    if (cmSel !== id) { cmSel = id; renderCmValues(); }
    clearTimeout(cmpTimer);
    cmpTimer = setTimeout(() => loadCmp(s), 60);
  });
  $("cmCards").addEventListener("change", (e) => {
    const inp = e.target.closest("input[type=range]"); if (!inp) return;
    api.cm_set_strength(Number(inp.closest(".cm-card").dataset.id), Number(inp.value));
  });
  $("cmpPos").addEventListener("input", () => { clearTimeout(cmpTimer); cmpTimer = setTimeout(() => loadCmp(), 80); });
  const cmpDrag = (e) => { const r = $("cmpScreen").getBoundingClientRect(); setSplit(100 * (e.clientX - r.left) / r.width); };
  $("cmpScreen").addEventListener("pointerdown", (e) => { $("cmpScreen").setPointerCapture(e.pointerId); cmpDrag(e); });
  $("cmpScreen").addEventListener("pointermove", (e) => { if (e.buttons & 1) cmpDrag(e); });

  // 자르기 창 입력
  $("trimModal").addEventListener("click", (e) => {
    const s = e.target.closest("button[data-step]"); if (s) { trStep(s.dataset.step); return; }
    const d = e.target.closest("button[data-del]"); if (d) { tr.cuts.splice(Number(d.dataset.del), 1); trDraw(); return; }
    const g = e.target.closest("[data-go]"); if (g) { trPause(); trSeek(Number(g.dataset.go)); }
  });
  $("trPlay").onclick = () => (tr.playing ? trPause() : trPlay());
  $("trSetStart").onclick = () => {
    if (tr.i > tr.E) { showToast("시작점은 끝점보다 앞이어야 해요.", true); return; }
    tr.S = tr.i; tr.cuts = tr.cuts.filter(([a, b]) => b >= tr.S).map(([a, b]) => [Math.max(a, tr.S), b]); trDraw();
  };
  $("trSetEnd").onclick = () => {
    if (tr.i < tr.S) { showToast("끝점은 시작점보다 뒤여야 해요.", true); return; }
    tr.E = tr.i; tr.cuts = tr.cuts.filter(([a, b]) => a <= tr.E).map(([a, b]) => [a, Math.min(b, tr.E)]); trDraw();
  };
  $("trMarkIn").onclick = () => { tr.mark = tr.i; trDraw(); };
  $("trMarkOut").onclick = () => {
    if (tr.mark == null) return;
    const a = Math.max(Math.min(tr.mark, tr.i), tr.S), b = Math.min(Math.max(tr.mark, tr.i), tr.E);
    if (b >= a) addCut(a, b);
    tr.mark = null; trDraw();
  };
  $("trReset").onclick = () => { tr.S = 0; tr.E = tr.n - 1; tr.cuts = []; tr.mark = null; trDraw(); };
  $("trCancel").onclick = closeTrim;
  $("trApply").onclick = applyTrim;
  $("trSkip").onchange = () => { if (tr.playing) trPlay(); };
  $("trTrack").addEventListener("pointerdown", (e) => { if (!tr.n) return; $("trTrack").setPointerCapture(e.pointerId); trTrackSeek(e); });
  $("trTrack").addEventListener("pointermove", (e) => { if (tr.n && (e.buttons & 1)) trTrackSeek(e); });

  document.addEventListener("keydown", (e) => {
    if (!$("trimModal").hidden) {
      if (e.key === "Escape") { closeTrim(); return; }
      if (!tr.n) return;
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        const d = e.key === "ArrowLeft" ? -1 : 1;
        trStep(e.shiftKey ? (d > 0 ? "1s" : "-1s") : String(d));
      } else if (e.key === " " && !e.target.closest("input")) { e.preventDefault(); tr.playing ? trPause() : trPlay(); }
      return;
    }
    if (e.key === "Escape") $("infoModal").hidden = true;
    if (e.key === " " && !isColor() && pv.frames.length && !e.target.closest("button, input")) { e.preventDefault(); pv.playing ? pv.pause() : pv.play(); }
  });

  // 끌어다 놓기: 표시만 여기서 하고, 실제 파일 경로는 프로그램 쪽에서 받는다 (지금 화면의 목록으로 들어감)
  let dragDepth = 0;
  const hasFiles = (e) => e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
  document.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth++; $("panel").classList.add("dragging"); });
  document.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
  document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("panel").classList.remove("dragging"); } });
  document.addEventListener("drop", (e) => { e.preventDefault(); dragDepth = 0; $("panel").classList.remove("dragging"); });

  connect();
})();
