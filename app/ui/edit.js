/* NO BGM CAT 편집 탭: MP3·WAV 자르고 이어 붙이기.
   편집 내용은 '조각 목록'(clips: 원본 번호와 샘플 구간)으로만 들고 있고, 원본 파일은 건드리지 않는다.
   이음매 겹침 계산(layout)은 editor.py 의 layout() 과 똑같다. 재생·저장 소리는 모두 editor.py 가 만든다. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const api = () => window.nbcApi;
  const ui = () => window.nbcUI;
  const MIN_SPAN = 0.01;          // 가장 크게 확대했을 때 화면 너비 = 0.01초
  const MIN_PIECE = 0.001;        // 이보다 짧게 남는 조각은 버린다
  const CHUNK = 0.5;              // 재생할 때 한 번에 받는 길이(초)
  const AHEAD = 1.2;              // 미리 받아 두는 길이(초)
  const XF_DEFAULT = 0.01;

  const S = {
    sr: 0, ch: 0,
    src: new Map(),               // id -> {id, name, stem, path, n, dur, coarse}
    clips: [],                    // [{src, a, b}] 원본 샘플 위치 (b 는 포함하지 않음)
    xf: XF_DEFAULT,
    view: [0, 1],                 // 확대해서 보는 구간(초)
    sel: null,                    // [시작, 끝] (초, 편집 결과 기준)
    ph: 0,                        // 재생 위치(초)
    cur: -1,                      // 마지막으로 누른 조각
    undo: [], redo: [],
    loading: null, saving: null,
    visible: false,
    video: null,                  // 영상 모드: {name, stem, ext} — 길이는 그대로, 구간 채우기만
    fills: [],                    // [{a, b, kind: "bg"|"mute"}] (초)
    plan: [],                     // editor.py 가 정한 채우기 계획 (배경 소리 위치)
  };
  let LAY = { lens: [], pos: [], ovl: [0, 0], total: 0, xfs: 0 };
  const fine = new Map();         // 확대했을 때 쓰는 자세한 파형: key -> {s0, s1, bucket, mn, mx}
  const finePending = new Map();

  /* ------------------------------------------------------------ 계산 */
  function relayout() {
    const lens = S.clips.map((c) => c.b - c.a), xfs = Math.round(S.xf * S.sr);
    const pos = [], ovl = [0];
    let t = 0;
    lens.forEach((L, k) => {
      if (k) { const d = Math.floor(Math.min(xfs, Math.floor(lens[k - 1] / 2), Math.floor(L / 2))); ovl.push(d); t -= d; }
      pos.push(t); t += L;
    });
    ovl.push(0);
    LAY = { lens, pos, ovl, total: Math.max(0, t), xfs };
  }
  const total = () => (S.sr ? LAY.total / S.sr : 0);
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const pad = (n, w) => String(n).padStart(w, "0");
  function fmtT(t, dec = 3) {
    t = Math.max(0, t || 0);
    const ms = Math.round(t * 1000), h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000), s = (ms % 60000) / 1000;
    const ss = dec ? s.toFixed(dec).padStart(3 + dec, "0") : pad(Math.floor(s), 2);
    return (h ? h + ":" + pad(m, 2) : m) + ":" + ss;
  }
  const fmtLen = (t) => (t < 60 ? t.toFixed(3) + "초" : fmtT(t));
  const fmtZoom = (z) => "×" + (z < 10 ? (Math.round(z * 10) / 10) : z < 1000 ? Math.round(z) : Math.round(z / 100) * 100);

  /* ------------------------------------------------------------ 되돌리기 */
  const snap = () => ({ clips: S.clips.map((c) => ({ ...c })), xf: S.xf, fills: S.fills.map((f) => ({ ...f })) });
  function commit(prev) {
    S.undo.push(prev);
    if (S.undo.length > 300) S.undo.shift();
    S.redo = [];
  }
  function restore(st) {
    S.clips = st.clips.map((c) => ({ ...c }));
    S.xf = st.xf;
    if (S.video) { S.fills = (st.fills || []).map((f) => ({ ...f })); syncFills(); }
    $("edXf").value = String(S.xf);
    relayout();
    S.sel = null; S.cur = -1;
    S.ph = clamp(S.ph, 0, total());
    keepView();
    changed();
  }
  function undo() { if (!S.undo.length) return; stopPlay(); S.redo.push(snap()); restore(S.undo.pop()); }
  function redo() { if (!S.redo.length) return; stopPlay(); S.undo.push(snap()); restore(S.redo.pop()); }

  /* ------------------------------------------------------------ 편집 */
  function cut(keep) {
    if (!S.sel || !S.clips.length) return;
    stopPlay();
    const sr = S.sr, ta = Math.round(S.sel[0] * sr), tb = Math.round(S.sel[1] * sr), minLen = Math.max(1, Math.round(sr * MIN_PIECE));
    if (tb - ta < 1) return;
    const prev = snap(), out = [];
    S.clips.forEach((c, k) => {
      const P = LAY.pos[k], L = LAY.lens[k];
      const ra = clamp(ta - P, 0, L), rb = clamp(tb - P, 0, L);
      if (keep) { if (rb - ra >= minLen) out.push({ src: c.src, a: c.a + ra, b: c.a + rb }); }
      else {
        if (ra >= minLen) out.push({ src: c.src, a: c.a, b: c.a + ra });
        if (L - rb >= minLen) out.push({ src: c.src, a: c.a + rb, b: c.b });
      }
    });
    if (JSON.stringify(out) === JSON.stringify(S.clips)) return;
    commit(prev);
    const t0 = S.sel[0];
    S.clips = out;
    relayout();
    S.sel = null; S.cur = -1;
    if (keep) { S.ph = 0; S.view = [0, total()]; }
    else { S.ph = clamp(t0, 0, total()); keepView(); }
    changed();
  }
  function moveClip(from, to) {
    if (from === to || from < 0 || to < 0 || from >= S.clips.length || to >= S.clips.length) return;
    stopPlay();
    commit(snap());
    const [c] = S.clips.splice(from, 1);
    S.clips.splice(to, 0, c);
    relayout();
    S.sel = null; S.cur = to;
    keepView();
    changed();
  }
  function setXf(v) {
    if (v === S.xf) return;
    stopPlay();
    commit(snap());
    S.xf = v;
    relayout();
    keepView();
    changed();
  }
  function selectClip(k) {
    if (k < 0 || k >= S.clips.length) return;
    const a = LAY.pos[k] / S.sr, b = (LAY.pos[k] + LAY.lens[k]) / S.sr;
    S.sel = [a, b]; S.cur = k;
    const [v0, v1] = S.view, span = v1 - v0;
    if (a < v0 || b > v1) {
      if (b - a < span * 0.9) setView((a + b) / 2 - span / 2, (a + b) / 2 + span / 2);
      else { const m = (b - a) * 0.04; setView(a - m, b + m); }
    }
    if (!P.playing) S.ph = a;
    changed(false);
  }

  /* ------------------------------------------------------------ 영상: 구간 채우기 */
  let warnedNoDonor = false;
  async function syncFills() {
    const sr = S.sr;
    try {
      S.plan = (await api().ed_set_fills(S.fills.map((f) => ({ a: Math.round(f.a * sr), b: Math.round(f.b * sr), kind: f.kind })))) || [];
    } catch (e) { S.plan = []; }
    if (!warnedNoDonor && S.plan.some((p) => p.kind === "bg" && p.donor == null)) {
      warnedNoDonor = true;
      ui().toast("배경 소리로 쓸 만한 곳이 없어 그 구간은 무음으로 채웠어요.", true);
    }
    draw();
  }
  async function addFill(kind) {
    if (!S.video || !S.sel || S.sel[1] - S.sel[0] < 0.005) return;
    stopPlay();
    commit(snap());
    let [a, b] = S.sel;
    const out = [];
    S.fills.forEach((f) => {
      if (f.b <= a || f.a >= b) { out.push(f); return; }
      if (f.kind === kind) { a = Math.min(a, f.a); b = Math.max(b, f.b); return; }   // 같은 채우기끼리는 합친다
      if (f.a < a) out.push({ ...f, b: a });                                           // 다른 채우기는 겹친 부분만 바꾼다
      if (f.b > b) out.push({ ...f, a: b });
    });
    out.push({ a, b, kind });
    S.fills = out.filter((f) => f.b - f.a >= 0.005).sort((x, y) => x.a - y.a);
    S.sel = [a, b];            // 채운 구간을 그대로 선택해 두어 바로 '구간 듣기'로 확인할 수 있게
    if (!P.playing) S.ph = a;
    await syncFills();
    changed();
  }
  async function removeFill(i) {
    if (i < 0 || i >= S.fills.length) return;
    stopPlay();
    commit(snap());
    S.fills.splice(i, 1);
    await syncFills();
    changed();
  }
  function renderFills() {
    const el = $("edFills");
    el.innerHTML = S.fills.length ? S.fills.map((f, i) =>
      `<div class="fchip${f.kind === "mute" ? " mute" : ""}" data-i="${i}" title="누르면 이 구간을 선택해요"><span class="n">${i + 1}</span>${fmtT(f.a)} ~ ${fmtT(f.b)} <em>${f.kind === "mute" ? "무음" : "배경 소리"}</em><button class="rm" type="button" data-rm="${i}" aria-label="채우기 빼기" title="채우기 빼기">×</button></div>`).join("")
      : `<span class="fills-empty">파형에서 구간을 고른 뒤 오른쪽 버튼을 누르세요</span>`;
  }
  $("edFills").addEventListener("click", (e) => {
    const rm = e.target.closest("[data-rm]");
    if (rm) { removeFill(Number(rm.dataset.rm)); return; }
    const c = e.target.closest(".fchip"); if (!c) return;
    const f = S.fills[Number(c.dataset.i)];
    S.sel = [f.a, f.b];
    const [v0, v1] = S.view, span = v1 - v0;
    if (f.a < v0 || f.b > v1) { if (f.b - f.a < span * 0.9) setView((f.a + f.b) / 2 - span / 2, (f.a + f.b) / 2 + span / 2); else setView(f.a - 0.2, f.b + 0.2); }
    if (!P.playing) S.ph = f.a;
    changed(false);
  });
  $("edFillBg").onclick = () => addFill("bg");
  $("edFillMute").onclick = () => addFill("mute");

  /* ------------------------------------------------------------ 보기(확대) */
  function setView(v0, v1) {
    const T = total();
    if (T <= 0) { S.view = [0, 1]; return; }
    let span = clamp(v1 - v0, Math.min(MIN_SPAN, T), T);
    v0 = clamp(v0, 0, T - span);
    S.view = [v0, v0 + span];
  }
  function keepView() { const [a, b] = S.view; setView(a, b); }
  function zoomBy(f, anchor) {
    const [v0, v1] = S.view, span = v1 - v0;
    if (anchor == null) anchor = S.ph >= v0 && S.ph <= v1 ? S.ph : (v0 + v1) / 2;
    const ns = span / f;
    setView(anchor - (anchor - v0) * (ns / span), anchor - (anchor - v0) * (ns / span) + ns);
    draw();
  }

  /* ------------------------------------------------------------ 그리기 */
  let rafDraw = 0;
  function draw() { if (!rafDraw) rafDraw = requestAnimationFrame(() => { rafDraw = 0; render(); }); }

  function prepCanvas(cv) {
    const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    return { g, W, H };
  }

  function minmax(d, s, e) {   // d = {s0, bucket, mn, mx}, 원본 [s, e) 의 최솟값·최댓값
    let i0 = Math.floor((s - d.s0) / d.bucket), i1 = Math.ceil((e - d.s0) / d.bucket);
    i0 = Math.max(0, i0); i1 = Math.min(d.mn.length, Math.max(i0 + 1, i1));
    if (i0 >= d.mn.length) return null;
    let lo = 1, hi = -1;
    for (let i = i0; i < i1; i++) { if (d.mn[i] < lo) lo = d.mn[i]; if (d.mx[i] > hi) hi = d.mx[i]; }
    return [lo, hi];
  }

  function waveData(c, k, spp, s0, s1) {
    const src = S.src.get(c.src), co = src.coarse;
    if (spp >= co.bucket) return co;
    const bucket = Math.max(1, 2 ** Math.floor(Math.log2(Math.max(1, spp))));
    const key = c.src + ":" + c.a + ":" + c.b;
    const f = fine.get(key);
    if (f && f.bucket === bucket && f.s0 <= s0 && f.s1 >= s1) return f;
    requestFine(key, c, s0, s1, bucket);
    return f && f.bucket <= co.bucket ? f : co;
  }
  function requestFine(key, c, s0, s1, bucket) {
    const w = s1 - s0, a = Math.max(c.a, Math.floor(s0 - w)), b = Math.min(c.b, Math.ceil(s1 + w));
    const want = a + ":" + b + ":" + bucket, p = finePending.get(key);
    if (p && p.want === want) return;
    if (p && p.busy) { p.next = { a, b, bucket, want }; return; }
    const job = { want, busy: true };
    finePending.set(key, job);
    const run = (a, b, bucket) => api().ed_peaks(c.src, a, b, bucket).then((r) => {
      if (r && r.mn) {
        fine.set(key, { s0: r.s0, s1: r.s0 + r.mn.length * r.bucket, bucket: r.bucket, mn: Float32Array.from(r.mn), mx: Float32Array.from(r.mx) });
        if (fine.size > 24) fine.delete(fine.keys().next().value);
        draw();
      }
      const j = finePending.get(key);
      if (j && j.next) { const n = j.next; j.next = null; j.want = n.want; run(n.a, n.b, n.bucket); }
      else finePending.delete(key);
    }).catch(() => finePending.delete(key));
    run(a, b, bucket);
  }

  function drawWave(cv, v0, v1, overview) {
    const { g, W, H } = prepCanvas(cv);
    if (!S.sr || v1 <= v0) return;
    const span = v1 - v0, sr = S.sr, spp = (span * sr) / W, mid = H / 2, amp = mid - 2;
    const vis = (k) => {
      const P = LAY.pos[k], L = LAY.lens[k];
      const x0 = ((P / sr - v0) / span) * W, x1 = (((P + L) / sr - v0) / span) * W;
      return x1 < 0 || x0 > W ? null : [Math.max(0, x0), Math.min(W, x1)];
    };
    S.clips.forEach((c, k) => {         // 바탕을 먼저 모두 칠한 뒤 파형을 그린다 (겹침 구간에서 앞 조각 끝이 가려지지 않게)
      const r = vis(k); if (!r) return;
      g.fillStyle = k % 2 ? "#f5f5f5" : "#fff6f7";
      g.fillRect(r[0], 0, r[1] - r[0], H);
    });
    S.clips.forEach((c, k) => {
      const P = LAY.pos[k], L = LAY.lens[k], r = vis(k);
      if (!r) return;
      const [xa, xb] = r;
      g.fillStyle = g.strokeStyle = k % 2 ? "#8f8f8f" : "#EE2B3F";
      // 이 조각에서 화면에 보이는 원본 구간
      const sA = c.a + Math.max(0, Math.floor(v0 * sr - P)), sB = c.a + Math.min(L, Math.ceil(v1 * sr - P));
      const d = overview ? S.src.get(c.src).coarse : waveData(c, k, spp, sA, sB);
      if (d.bucket === 1 && spp < 1.5) {          // 아주 크게 확대: 샘플을 선으로 잇는다
        g.lineWidth = 1.2; g.beginPath();
        let first = true;
        for (let s = sA; s < sB; s++) {
          const i = s - d.s0; if (i < 0 || i >= d.mn.length) continue;
          const x = (((P + s - c.a) / sr - v0) / span) * W, v = (d.mn[i] + d.mx[i]) / 2;
          if (first) { g.moveTo(x, mid - v * amp); first = false; } else g.lineTo(x, mid - v * amp);
          if (d.mx[i] - d.mn[i] > 0.002) g.fillRect(x - 0.5, mid - d.mx[i] * amp, 1, (d.mx[i] - d.mn[i]) * amp);
        }
        g.stroke();
        return;
      }
      for (let px = Math.floor(xa); px < Math.ceil(xb); px++) {
        const s = c.a + (v0 + (px / W) * span) * sr - P;
        if (s + spp <= c.a || s >= c.b) continue;
        const mm = minmax(d, Math.max(c.a, s), Math.min(c.b, s + spp));
        if (!mm) continue;
        const top = mid - clamp(mm[1], -1, 1) * amp, bot = mid - clamp(mm[0], -1, 1) * amp;
        g.fillRect(px, top, 1, Math.max(1, bot - top));
      }
    });
  }

  const STEPS = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200];
  function drawRuler(W) {
    const [v0, v1] = S.view, span = v1 - v0;
    const step = STEPS.find((s) => (s / span) * W >= 80) || 7200;
    const minor = step / (String(step).startsWith("2") ? 4 : 5);
    const dec = step >= 1 ? (step % 1 ? 1 : 0) : Math.max(1, Math.ceil(-Math.log10(step) - 1e-9));
    let h = "";
    for (let t = Math.ceil(v0 / minor - 1e-9) * minor; t <= v1 + 1e-9; t += minor) {
      const x = ((t - v0) / span) * W, major = Math.abs(t / step - Math.round(t / step)) < 1e-6;
      h += `<i style="left:${x.toFixed(1)}px;height:${major ? 7 : 4}px"></i>`;
      if (major) h += `<span class="${x < 22 ? "l" : x > W - 22 ? "r" : ""}" style="left:${(x < 22 ? Math.max(0, x) : x > W - 22 ? Math.min(W, x) : x).toFixed(1)}px">${fmtT(t, dec)}</span>`;
    }
    $("edRuler").innerHTML = h;
  }

  function render() {
    if (!S.visible || !S.src.size) return;
    const wave = $("edWave"), W = wave.clientWidth;
    if (!W) return;
    const T = total(), [v0, v1] = S.view, span = v1 - v0 || 1;
    const X = (t) => ((t - v0) / span) * W;
    drawWave($("edOvCv"), 0, Math.max(T, 1e-6), true);
    drawWave($("edWaveCv"), v0, v1, false);
    drawRuler(W);
    // 작은 띠의 보는 구간 상자
    const vp = $("edVp");
    vp.style.left = T ? (v0 / T) * 100 + "%" : "0"; vp.style.width = T ? (span / T) * 100 + "%" : "100%";
    // 조각 이름 · 이음매 · 선택 구간
    let h = "";
    S.clips.forEach((c, k) => {
      const a = LAY.pos[k] / S.sr, b = (LAY.pos[k] + LAY.lens[k]) / S.sr, xa = X(a), xb = X(b);
      if (xb > 50 && xa < W - 20) h += `<div class="clipname" style="left:${Math.max(4, xa + 4).toFixed(1)}px;max-width:${Math.max(40, Math.min(260, xb - Math.max(4, xa + 4) - 4)).toFixed(0)}px">${k + 1} · ${ui().esc(S.src.get(c.src).name)}</div>`;
      if (k > 0) {
        const d = LAY.ovl[k] / S.sr;
        if (d > 0 && X(a + d) - xa > 3 && xa < W && X(a + d) > 0) h += `<div class="xfz" style="left:${xa.toFixed(1)}px;width:${(X(a + d) - xa).toFixed(1)}px"></div>`;
        if (xa >= 0 && xa <= W) h += `<div class="join" style="left:${xa.toFixed(1)}px"></div>`;
      }
    });
    S.fills.forEach((f, i) => {
      const a = X(f.a), b = X(f.b);
      if (b < -2 || a > W + 2) return;
      h += `<div class="fillz${f.kind === "mute" ? " mute" : ""}" style="left:${a.toFixed(1)}px;width:${Math.max(2, b - a).toFixed(1)}px">${b - a > 46 ? `<span>${i + 1} · ${f.kind === "mute" ? "무음" : "배경 소리"}</span>` : ""}</div>`;
    });
    if (S.sel) {
      const a = X(S.sel[0]), b = X(S.sel[1]);
      if (b >= -10 && a <= W + 10) h += `<div class="sel" style="left:${a.toFixed(1)}px;width:${Math.max(0, b - a).toFixed(1)}px"><b class="l"></b><b class="r"></b></div>`;
    }
    $("edWaveOv").innerHTML = h;
    $("edWaveEmpty").hidden = S.clips.length > 0;
    drawPh();
  }

  function drawPh() {
    const W = $("edWave").clientWidth, [v0, v1] = S.view, T = total();
    const x = ((S.ph - v0) / (v1 - v0)) * W;
    const ph = $("edPh");
    ph.hidden = !S.clips.length || x < -2 || x > W + 2;
    ph.style.left = x.toFixed(1) + "px";
    $("edOvPh").style.left = T ? (S.ph / T) * 100 + "%" : "0";
    $("edPhT").textContent = fmtT(S.ph);
  }

  function renderChips() {
    $("edChips").innerHTML = S.clips.map((c, k) => {
      const s = S.src.get(c.src), d = (c.b - c.a) / S.sr;
      return `<div class="chip${k % 2 ? " alt" : ""}${k === S.cur ? " cur" : ""}" data-k="${k}" title="${ui().esc(s.name)} · ${fmtT(c.a / S.sr)} ~ ${fmtT(c.b / S.sr)}"><span class="n">${k + 1}</span><span class="nm">${ui().esc(s.name)}</span><em>${fmtT(d, 1)}</em></div>`;
    }).join("");
  }

  function renderChrome() {
    const has = S.src.size > 0, n = S.clips.length;
    $("edDrop").hidden = has;
    $("edMain").hidden = !has;
    $("edClear").disabled = !has || !!S.saving;
    $("edSave").disabled = !n || !!S.saving;
    $("edDel").disabled = $("edKeep").disabled = $("edPlaySel").disabled = !S.sel || !n;
    const vid = !!S.video;
    $("edDel").hidden = $("edKeep").hidden = $("edSepCut").hidden = vid;
    $("edChips").hidden = vid; $("edXf").parentElement.hidden = vid;
    $("edFills").hidden = $("edFillBg").hidden = $("edFillMute").hidden = !vid;
    $("edClipsLbl").textContent = vid ? "채울 구간" : "조각 순서";
    $("edFillBg").disabled = $("edFillMute").disabled = !vid || !S.sel || S.sel[1] - S.sel[0] < 0.005 || !!S.saving;
    $("edUndo").disabled = !S.undo.length;
    $("edRedo").disabled = !S.redo.length;
    $("edPlay").disabled = !n;
    $("edPlay").querySelector("span").textContent = P.playing && !P.range ? "멈춤" : "재생";
    $("edPlay").querySelector("svg").innerHTML = P.playing && !P.range ? '<path d="M4 2.5h3v11H4zM9 2.5h3v11H9z"/>' : '<path d="M4 2.5v11l9-5.5z"/>';
    $("edPlaySel").classList.toggle("on", P.playing && P.range);
    $("edPlaySel").textContent = P.playing && P.range ? "멈춤" : "구간 듣기";
    $("edPlaySel").title = fillAtSel() ? "채운 구간을 앞뒤 1초와 함께 듣기" : "선택한 구간만 듣기";
    const first = n ? S.src.get(S.clips[0].src) : null;
    const sfx = vid ? "_fill" : "_edit";
    $("edName").textContent = first ? `${first.stem}${sfx} 으로 저장` : "";
    $("edName").title = first ? `${first.stem}${sfx} 으로 저장 (같은 이름이 있으면 ${sfx}_2 처럼 번호를 붙여요)` : "";
    $("edTotT").textContent = fmtT(total());
    $("edSelT").textContent = S.sel ? `${fmtT(S.sel[0])} ~ ${fmtT(S.sel[1])} (${fmtLen(S.sel[1] - S.sel[0])})` : "없음";
    const [v0, v1] = S.view, T = total();
    $("edZoomLv").textContent = fmtZoom(T && v1 > v0 ? T / (v1 - v0) : 1);
    $("edZoomIn").disabled = !n || v1 - v0 <= Math.min(MIN_SPAN, T) + 1e-9;
    $("edZoomOut").disabled = $("edFit").disabled = !n || v1 - v0 >= T - 1e-9;
    let st = "";
    if (S.saving) st = `저장 중 ${Math.round(S.saving.progress * 100)}%`;
    else if (S.loading) st = `파형을 그리는 중 · ${S.loading.name} ${Math.round(S.loading.progress * 100)}%`;
    $("edStatus").textContent = st;
    $("edStatus").title = st;
    if (!has) {
      $("edDropTitle").textContent = S.loading ? "파형을 그리는 중…" : "편집할 MP3·WAV 파일이나 영상을 여기에 끌어다 놓으세요";
      $("edDropSub").textContent = S.loading ? `${S.loading.name} ${Math.round(S.loading.progress * 100)}%` : "클릭해서 고를 수도 있어요 · 소리는 자르고 이어 붙이고, 영상은 구간을 골라 소리를 채워요";
    }
  }

  function changed(chips = true) {
    if (chips) { renderChips(); if (S.video) renderFills(); }
    else document.querySelectorAll("#edChips .chip").forEach((el) => el.classList.toggle("cur", Number(el.dataset.k) === S.cur));
    renderChrome();
    draw();
  }

  /* ------------------------------------------------------------ 재생 */
  const P = { ctx: null, playing: false, range: false, token: 0, nodes: [], t0: 0, ctxT0: null, sched: 0, next: 0, endS: 0, endT: 0, clips: null, xfs: 0, raf: 0 };
  async function play(fromT, toT, range) {
    stopPlay();
    if (!S.clips.length) return;
    const T = total();
    if (fromT >= T - 1e-4 && !range) fromT = 0;
    try {
      if (!P.ctx || P.ctx.sampleRate !== S.sr) { if (P.ctx) P.ctx.close(); P.ctx = new AudioContext({ sampleRate: S.sr, latencyHint: "interactive" }); }
      await P.ctx.resume();
    } catch (e) { ui().toast("소리를 재생할 수 없어요.", true); return; }
    const tok = ++P.token;
    Object.assign(P, { playing: true, range: !!range, t0: fromT, ctxT0: null, endT: toT == null ? T : toT, clips: S.clips.map((c) => ({ ...c })), xfs: LAY.xfs });
    P.next = Math.round(fromT * S.sr); P.endS = Math.round(P.endT * S.sr);
    S.ph = fromT;
    renderChrome();
    pump(tok);
    P.raf = requestAnimationFrame(tick);
  }
  async function pump(tok) {
    const ctx = P.ctx, sr = S.sr, ch = S.ch;
    while (P.playing && tok === P.token && P.next < P.endS) {
      if (P.ctxT0 != null && P.sched - ctx.currentTime > AHEAD) { await new Promise((r) => setTimeout(r, 120)); continue; }
      const n = Math.min(Math.round(sr * CHUNK), P.endS - P.next);
      let b64;
      try { b64 = await api().ed_audio(P.clips, P.xfs, P.next, n); } catch (e) { stopPlay(); ui().toast("소리를 불러오지 못했어요.", true); return; }
      if (!P.playing || tok !== P.token) return;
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
      else if (P.sched < now + 0.01) { const lag = now + 0.03 - P.sched; P.ctxT0 += lag; P.sched += lag; }   // 늦게 받았으면 그만큼 밀어서 위치를 맞춘다
      node.start(P.sched);
      P.sched += len / sr;
      P.nodes.push(node);
      node.onended = () => { const i = P.nodes.indexOf(node); if (i >= 0) P.nodes.splice(i, 1); };
      P.next += len;
    }
  }
  function playPos() { return P.ctxT0 == null ? P.t0 : P.t0 + Math.max(0, P.ctx.currentTime - P.ctxT0); }
  function tick() {
    if (!P.playing) return;
    const t = playPos();
    if (t >= P.endT - 1e-4 && P.next >= P.endS) {
      const back = P.range ? P.t0 : P.endT;
      stopPlay(); S.ph = back; drawPh(); return;
    }
    S.ph = Math.min(t, P.endT);
    const [v0, v1] = S.view, span = v1 - v0;
    if (S.ph > v1 || S.ph < v0) { setView(S.ph - span * 0.02, S.ph - span * 0.02 + span); render(); }   // 화면 밖으로 나가면 다음 화면으로 넘긴다
    else drawPh();
    P.raf = requestAnimationFrame(tick);
  }
  function stopPlay() {
    if (!P.playing) return;
    if (P.ctx && P.ctxT0 != null) S.ph = Math.min(playPos(), P.endT);
    P.playing = false; P.token++;
    cancelAnimationFrame(P.raf);
    P.nodes.forEach((n) => { try { n.stop(); } catch (e) { /* 이미 끝남 */ } });
    P.nodes = [];
    renderChrome();
    drawPh();
  }
  function togglePlay() { if (P.playing && !P.range) stopPlay(); else play(S.ph); }
  // 선택한 구간이 영상의 '채운 구간'이면 앞뒤 1초를 함께 들려준다 (이어 붙인 곳이 자연스러운지 확인)
  const FILL_CTX = 1.0;
  const fillAtSel = () => S.video && S.sel && S.fills.find((f) => Math.abs(f.a - S.sel[0]) < 1e-4 && Math.abs(f.b - S.sel[1]) < 1e-4);
  function togglePlaySel() {
    if (P.playing && P.range) { stopPlay(); return; }
    if (!S.sel) return;
    if (fillAtSel()) play(Math.max(0, S.sel[0] - FILL_CTX), Math.min(total(), S.sel[1] + FILL_CTX), true);
    else play(S.sel[0], S.sel[1], true);
  }

  /* ------------------------------------------------------------ 마우스 */
  const waveT = (e) => { const r = $("edWave").getBoundingClientRect(), [v0, v1] = S.view; return clamp(v0 + ((e.clientX - r.left) / r.width) * (v1 - v0), 0, total()); };
  function edgeAt(e) {
    if (!S.sel) return null;
    const r = $("edWave").getBoundingClientRect(), [v0, v1] = S.view, W = r.width, x = e.clientX - r.left;
    const xa = ((S.sel[0] - v0) / (v1 - v0)) * W, xb = ((S.sel[1] - v0) / (v1 - v0)) * W;
    if (Math.abs(x - xa) <= 6) return 0;
    if (Math.abs(x - xb) <= 6) return 1;
    return null;
  }
  let drag = null;
  $("edWave").addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !S.clips.length) return;
    e.preventDefault();
    $("edWave").setPointerCapture(e.pointerId);
    const t = waveT(e), edge = edgeAt(e);
    if (e.shiftKey) { S.sel = [Math.min(S.ph, t), Math.max(S.ph, t)]; drag = { mode: "edge", fixed: S.ph <= t ? S.sel[0] : S.sel[1] }; }
    else if (edge != null) drag = { mode: "edge", fixed: S.sel[1 - edge] };
    else drag = { mode: "new", t0: t, x0: e.clientX, moved: false };
    S.cur = -1;
    changed(false);
  });
  $("edWave").addEventListener("pointermove", (e) => {
    if (!drag) { $("edWave").style.cursor = edgeAt(e) != null ? "ew-resize" : ""; return; }
    const t = waveT(e);
    if (drag.mode === "new") {
      if (!drag.moved && Math.abs(e.clientX - drag.x0) < 3) return;
      drag.moved = true;
      S.sel = [Math.min(drag.t0, t), Math.max(drag.t0, t)];
    } else S.sel = [Math.min(drag.fixed, t), Math.max(drag.fixed, t)];
    renderChrome(); draw();
  });
  const endDrag = (e) => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.mode === "new" && !d.moved) {        // 그냥 누르면 선택을 풀고 그 자리로 재생 위치를 옮긴다
      S.sel = null;
      if (P.playing) play(d.t0, null, false); else S.ph = d.t0;
    } else if (S.sel && S.sel[1] - S.sel[0] < 1 / S.sr) S.sel = null;
    else if (S.sel && !P.playing) S.ph = S.sel[0];
    changed(false);
  };
  $("edWave").addEventListener("pointerup", endDrag);

  // 재생 위치 선 맨 위의 삼각형을 잡아 끌어 재생 위치 옮기기 (재생 중이면 놓은 자리부터 이어서)
  let phDrag = null;
  $("edPhGrab").addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !S.clips.length) return;
    e.preventDefault(); e.stopPropagation();
    $("edPhGrab").setPointerCapture(e.pointerId);
    phDrag = { resume: P.playing && !P.range };
    stopPlay();
  });
  $("edPhGrab").addEventListener("pointermove", (e) => {
    if (!phDrag) return;
    const r = $("edWave").getBoundingClientRect(), [v0, v1] = S.view;
    S.ph = clamp(v0 + ((e.clientX - r.left) / r.width) * (v1 - v0), 0, total());
    drawPh();
  });
  const endPh = () => { if (!phDrag) return; const d = phDrag; phDrag = null; if (d.resume) play(S.ph); };
  $("edPhGrab").addEventListener("pointerup", endPh);
  $("edPhGrab").addEventListener("pointercancel", endPh);
  $("edWave").addEventListener("pointercancel", endDrag);

  function onWheel(e, el) {
    if (!S.clips.length) return;
    e.preventDefault();
    const [v0, v1] = S.view, span = v1 - v0;
    if (e.ctrlKey || e.metaKey) {
      const r = el.getBoundingClientRect();
      const anchor = el.id === "edWave" ? v0 + ((e.clientX - r.left) / r.width) * span : (v0 + v1) / 2;
      zoomBy(Math.pow(1.25, -Math.sign(e.deltaY || 0)), anchor);
    } else {
      const d = (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) || 0;
      setView(v0 + (d / el.clientWidth) * span * 1.2, v1 + (d / el.clientWidth) * span * 1.2);
      draw();
    }
    renderChrome();
  }
  $("edWave").addEventListener("wheel", (e) => onWheel(e, $("edWave")), { passive: false });
  $("edOv").addEventListener("wheel", (e) => onWheel(e, $("edOv")), { passive: false });

  let ovDrag = null;
  $("edOv").addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !S.clips.length) return;
    e.preventDefault();
    $("edOv").setPointerCapture(e.pointerId);
    const r = $("edOv").getBoundingClientRect(), T = total(), t = ((e.clientX - r.left) / r.width) * T, [v0, v1] = S.view;
    if (t < v0 || t > v1) setView(t - (v1 - v0) / 2, t + (v1 - v0) / 2);   // 상자 밖을 누르면 그 자리를 가운데로
    ovDrag = { x: e.clientX, v0: S.view[0] };
    draw();
  });
  $("edOv").addEventListener("pointermove", (e) => {
    if (!ovDrag) return;
    const r = $("edOv").getBoundingClientRect(), span = S.view[1] - S.view[0];
    const v0 = ovDrag.v0 + ((e.clientX - ovDrag.x) / r.width) * total();
    setView(v0, v0 + span);
    draw();
  });
  $("edOv").addEventListener("pointerup", () => (ovDrag = null));
  $("edOv").addEventListener("pointercancel", () => (ovDrag = null));

  // 조각 순서: 끌어서 옮기고, 누르면 그 조각 선택
  let chipDrag = null;
  function chipTarget(x) {
    const els = [...$("edChips").querySelectorAll(".chip")];
    let to = els.length - 1;
    for (let i = 0; i < els.length; i++) { const r = els[i].getBoundingClientRect(); if (x < r.left + r.width / 2) { to = i; break; } }
    return to;
  }
  $("edChips").addEventListener("pointerdown", (e) => {
    const el = e.target.closest(".chip"); if (!el || e.button !== 0) return;
    e.preventDefault();
    $("edChips").setPointerCapture(e.pointerId);
    chipDrag = { from: Number(el.dataset.k), x: e.clientX, moving: false, el };
  });
  $("edChips").addEventListener("pointermove", (e) => {
    if (!chipDrag) return;
    if (!chipDrag.moving && Math.abs(e.clientX - chipDrag.x) < 5) return;
    chipDrag.moving = true;
    chipDrag.el.classList.add("drag");
    const els = [...$("edChips").querySelectorAll(".chip")];
    els.forEach((x) => x.classList.remove("ins-l", "ins-r"));
    let to = chipTarget(e.clientX);
    const r = els[els.length - 1].getBoundingClientRect();
    const after = e.clientX >= r.left + r.width / 2;
    if (after) els[els.length - 1].classList.add("ins-r"); else els[to].classList.add("ins-l");
    chipDrag.to = after ? els.length : to;
    // 끝 쪽으로 끌면 목록을 따라 넘긴다
    const box = $("edChips").getBoundingClientRect();
    if (e.clientX > box.right - 24) $("edChips").scrollLeft += 12; else if (e.clientX < box.left + 24) $("edChips").scrollLeft -= 12;
  });
  const endChip = () => {
    if (!chipDrag) return;
    const d = chipDrag; chipDrag = null;
    if (!d.moving) { selectClip(d.from); return; }
    let to = d.to == null ? d.from : d.to;
    if (to > d.from) to -= 1;
    if (to !== d.from) moveClip(d.from, to); else renderChips();
  };
  $("edChips").addEventListener("pointerup", endChip);
  $("edChips").addEventListener("pointercancel", () => { chipDrag = null; renderChips(); });

  /* ------------------------------------------------------------ 저장 */
  function openSaveMenu() {
    const m = $("edSaveMenu"), first = S.src.get(S.clips[0].src);
    if (S.video) {
      const ext = S.video.ext.replace(".", "").toUpperCase();
      m.innerHTML = `<div class="grp"><h5>저장</h5><div class="opts"><button class="btn-sm" data-fmt="video">${ext} (화면 그대로)</button></div></div>` +
        `<div class="hint">${ui().esc(S.video.stem)}_fill${S.video.ext} 로 같은 폴더에 저장돼요. 같은 이름이 있으면 _fill_2 처럼 번호를 붙여요.<br>화면은 다시 압축하지 않고 소리만 고쳐 넣어요.${S.fills.length ? "" : "<br>채운 구간이 없어서 소리는 그대로예요."}</div>`;
    } else
    m.innerHTML = `<div class="grp"><h5>저장 형식</h5><div class="opts"><button class="btn-sm" data-fmt="mp3">MP3</button><button class="btn-sm" data-fmt="wav">WAV</button></div></div>` +
      `<div class="hint">첫 조각 파일과 같은 폴더에 ${ui().esc(first.stem)}_edit 로 저장돼요. 같은 이름이 있으면 _edit_2 처럼 번호를 붙여요.<br>MP3 320kbps · WAV ${S.sr / 1000}kHz (첫 파일과 같은 샘플레이트)</div>`;
    m.hidden = false;
    m.style.width = "270px";
    const r = $("edSave").getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(innerWidth - m.offsetWidth - 8, r.right - m.offsetWidth)) + "px";
    m.style.top = Math.max(8, r.top - m.offsetHeight - 8) + "px";
    m.querySelector("button").focus();
  }
  $("edSave").addEventListener("click", (e) => { e.stopPropagation(); if ($("edSaveMenu").hidden) openSaveMenu(); else $("edSaveMenu").hidden = true; });
  $("edSaveMenu").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-fmt]"); if (!b) return;
    $("edSaveMenu").hidden = true;
    stopPlay();
    S.saving = { progress: 0 };
    renderChrome();
    const ok = b.dataset.fmt === "video" ? await api().ed_save_video() : await api().ed_save(S.clips, LAY.xfs, b.dataset.fmt);
    if (!ok) { S.saving = null; renderChrome(); ui().toast("지금은 저장할 수 없어요. 잠시 뒤 다시 해 주세요.", true); }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#edSaveMenu, #edSave")) $("edSaveMenu").hidden = true; });

  /* ------------------------------------------------------------ 모두 비우기 */
  async function confirmBox(msg, yes = "비우기") {
    return (await ui().ask(msg, [{ k: "no", t: "취소" }, { k: "yes", t: yes, main: true }])) === "yes";
  }
  $("edClear").addEventListener("click", async () => {
    if (!(await confirmBox("편집 중인 소리를 모두 비울까요?\n원본 파일은 그대로 있어요."))) return;
    await clearAll();
  });
  async function clearAll() {
    stopPlay();
    await api().ed_clear();
    S.src.clear(); S.clips = []; S.undo = []; S.redo = []; S.sel = null; S.ph = 0; S.cur = -1; S.loading = null;
    S.sr = S.ch = 0; S.view = [0, 1];
    S.video = null; S.fills = []; S.plan = []; S.xf = XF_DEFAULT; $("edXf").value = String(S.xf); warnedNoDonor = false;
    fine.clear(); finePending.clear();
    relayout();
    changed();
  }

  /* ------------------------------------------------------------ 버튼 · 단축키 */
  const pick = () => api().ed_pick();
  $("edAdd").onclick = pick;
  $("edDrop").onclick = pick;
  $("edDrop").onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
  $("edPlay").onclick = togglePlay;
  $("edPlaySel").onclick = togglePlaySel;
  $("edDel").onclick = () => cut(false);
  $("edKeep").onclick = () => cut(true);
  $("edUndo").onclick = undo;
  $("edRedo").onclick = redo;
  $("edZoomIn").onclick = () => { zoomBy(2); renderChrome(); };
  $("edZoomOut").onclick = () => { zoomBy(0.5); renderChrome(); };
  $("edFit").onclick = () => { setView(0, total()); draw(); renderChrome(); };
  $("edXf").value = String(S.xf);
  $("edXf").onchange = () => setXf(Number($("edXf").value));

  document.addEventListener("keydown", (e) => {
    if (!S.visible || !$("confirmModal").hidden || !$("infoModal").hidden) return;
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "select" || tag === "input") return;
    const k = e.key, ctrl = e.ctrlKey || e.metaKey;
    if (k === " ") { e.preventDefault(); if (S.clips.length) togglePlay(); }
    else if (k === "Delete" || k === "Backspace") { e.preventDefault(); if (!S.video) cut(false); }
    else if (ctrl && (k === "z" || k === "Z")) { e.preventDefault(); if (e.shiftKey) redo(); else undo(); }
    else if (ctrl && (k === "y" || k === "Y")) { e.preventDefault(); redo(); }
    else if (k === "Escape") { $("edSaveMenu").hidden = true; if (S.sel) { S.sel = null; changed(false); } }
  });
  window.addEventListener("resize", draw);
  if (window.ResizeObserver) new ResizeObserver(draw).observe($("edWave"));

  /* ------------------------------------------------------------ 알림 */
  function added(e) {
    const s = e.source;
    s.coarse = { s0: 0, bucket: s.coarse.bucket, mn: Float32Array.from(s.coarse.mn), mx: Float32Array.from(s.coarse.mx) };
    const firstFile = !S.src.size;
    if (firstFile) { S.sr = e.sr; S.ch = e.ch; }
    const wasFull = !S.clips.length || S.view[1] >= total() - 1e-6 && S.view[0] <= 1e-6;
    S.src.set(s.id, s);
    if (e.video) { S.video = e.video; S.fills = []; S.plan = []; S.xf = 0; S.undo = []; S.redo = []; }
    else commit(snap());
    S.clips.push({ src: s.id, a: 0, b: s.n });
    relayout();
    if (wasFull) S.view = [0, total()]; else keepView();
    changed();
  }

  async function openItem(item, isVideo) {
    ui().setTab("edit");
    if (S.src.size || S.loading) {
      const msg = isVideo ? "편집 중인 내용을 비우고 이 영상을 열까요?\n영상은 한 번에 하나만 열려요."
        : S.video ? "편집 중인 영상을 비우고 이 소리를 열까요?" : null;
      if (msg) {
        if (!(await confirmBox(msg, "비우고 열기"))) return;
        await clearAll();
      }
    }
    api().ed_add([item]);
  }

  window.nbcEdit = {
    openItem,
    shown(v) { S.visible = v; if (!v) { stopPlay(); $("edSaveMenu").hidden = true; } else { renderChrome(); draw(); } },
    onEvent(e) {
      switch (e.type) {
        case "ed_loading": S.loading = { name: e.name, progress: e.progress || 0 }; break;
        case "ed_added": S.loading = null; added(e); break;
        case "ed_idle": S.loading = null; break;
        case "ed_error": S.loading = null; ui().toast(e.message, true); break;
        case "ed_save_progress": if (S.saving) S.saving.progress = e.progress; break;
        case "ed_saved": S.saving = null; ui().toast(`${ui().baseName(e.path)} 저장했어요.`, false, e.path); break;
        case "ed_save_error": S.saving = null; ui().toast(e.message, true); break;
      }
      renderChrome();
    },
  };
  relayout();
  renderChrome();
})();
