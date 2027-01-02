/* 그래픽 화면 (중간본 62): '그래픽' 탭, 가운데 화면에서 고치기, 오른쪽 속성 칸, 막대 위의 도착지 표시, 그림 만들기.
   그리기는 전부 gfx.js(NFCGfx)가 한다. app.js가 필요한 것을 N으로 넘겨준다. */
"use strict";
window.NFCGfxUI = N => {
const G = window.NFCGfx, { S, api, $, esc } = N, RED = "#ff4b3e", YEL = "#ffd666";
const clone = o => JSON.parse(JSON.stringify(o)), clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const gOf = c => S.gx && S.gx.cid === c.id ? S.gx.g : (c.data || {}).gfx;
const isG = c => !!(c && c.media === "gfx" && c.data && c.data.gfx);
const TYPE = { text: "텍스트", bubble: "말풍선", arrow: "화살표", shape: "도형", route: "이동 경로" };
const scale = () => Math.min(...N.canvasSize()) / 1080;
let drag = null, edit = null, tap = { id: "", at: 0 }, fonts = null, mine = [], focusKey = null, later = false;

// ── 처음 모양들 (효과는 없이 바로 보이게 — 효과는 '효과' 탭에서 끌어다 넣는다. 1080 기준. 가운데를 0,0으로 적고 놓을 때 옮긴다) ─────────
const BASE = { text: { type: "text", font: "NFC Sans", b: 1, align: "c", lh: 1.25, ls: 0, color: "#ffffff" } };
const SHAPE = { type: "shape", text: "", font: "NFC Sans", b: 1, size: 54, align: "c", color: "#ffffff", bw: 7, bc: YEL, pad: 20 };
const PRE = [
  ["텍스트", [["title", "제목", { ...BASE.text, text: "제목", size: 120, sh: 45 }], ["sub", "자막", { ...BASE.text, text: "자막을 적습니다", size: 52, ow: 4, oc: "#000000", b: 1, wrap: 1500 }, "bottom"],
    ["plain", "일반", { ...BASE.text, text: "텍스트", size: 64, b: 0 }]]],
  ["말풍선", [["bub1", "말풍선", { ...SHAPE, type: "bubble", shape: "round", r: 26, text: "말풍선", color: "#14171c", bg: "#ffffff", bgA: 100, bw: 0, bc: "#14171c", box: [-230, -130, 460, 170], tail: [-120, 130] }],
    ["bub2", "둥근 말풍선", { ...SHAPE, type: "bubble", shape: "ellipse", text: "말풍선", color: "#14171c", bg: "#ffffff", bgA: 100, bw: 0, bc: "#14171c", box: [-240, -150, 480, 210], tail: [150, 140] }]]],
  ["화살표", [["ar1", "화살표", { type: "arrow", pts: [[-200, 90], [200, -90]], head: "end", w: 14, hs: 24, color: RED, ow: 3, oc: "#000000", sh: 30 }],
    ["ar2", "굽은 화살표", { type: "arrow", pts: [[-200, 100], [-30, -90], [210, -40]], head: "end", w: 14, hs: 24, color: RED, ow: 3, oc: "#000000", sh: 30 }],
    ["ar3", "양쪽 화살표", { type: "arrow", pts: [[-210, 0], [210, 0]], head: "both", w: 12, hs: 22, color: RED, ow: 3, oc: "#000000", sh: 30 }],
    ["ar4", "선", { type: "arrow", pts: [[-210, 0], [210, 0]], head: "none", w: 10, color: RED, ow: 3, oc: "#000000", sh: 0 }]]],
  ["도형", [["sh1", "네모", { ...SHAPE, shape: "rect", box: [-210, -130, 420, 260] }], ["sh2", "둥근 네모", { ...SHAPE, shape: "round", r: 34, box: [-210, -130, 420, 260] }],
    ["sh3", "동그라미", { ...SHAPE, shape: "ellipse", box: [-170, -170, 340, 340] }], ["sh4", "세모", { ...SHAPE, shape: "tri", box: [-180, -160, 360, 320] }]]],
  ["이동 경로", [["route", "이동 경로", { type: "route", pts: [{ x: -230, y: -130 }, { x: -20, y: 10, stop: 1 }, { x: 230, y: 130, stop: 1 }], color: RED, w: 8, ow: 3, oc: "#000000", dr: 13, dc: "#ffffff", hold: .5, head: "dot", pop: "pop", font: "NFC Sans", ns: 34, nc: "#ffffff", sh: 25 }]]],
];
const FX = { fade: "페이드", type: "타자기", reveal: "드러나기", slide: "미끄러지기", grow: "커지기", drift: "떠다니기" };
const FXTIP = { fade: "서서히 나타나고 사라집니다", type: "글자가 하나씩 찍히고, 사라질 때는 하나씩 지워집니다", reveal: "한쪽에서부터 걷히듯 드러납니다 (화살표는 그려집니다)", slide: "옆에서 미끄러져 들어오고 나갑니다", grow: "작은 크기에서 커지며 나타납니다", drift: "떠 있는 동안 조금씩 움직입니다" };
const FXNOTE = "<b>넣을 수 있는 것</b> 텍스트 · 말풍선 · 도형 · 화살표 · 이동 경로 · 이미지<br>타자기는 텍스트가 있는 것에만 들어갑니다. 길이와 방향은 클립을 고른 뒤 오른쪽 칸의 '효과'에서 바꾸고, '없음'으로 두면 빠집니다.<br>영상 클립은 '전환' 탭을 쓰세요.";
const DIRS = { l: "왼쪽", r: "오른쪽", u: "위", d: "아래" };
function place(p, cx, cy, where) {                          // 처음 모양 → 캔버스의 (cx, cy)에 놓은 모양
  const k = scale(), [W, H] = N.canvasSize(), g = clone(p), px = v => Math.round(v * k);
  for (const q of ["size", "w", "ow", "bw", "pad", "r", "hs", "dr", "ns", "wrap"]) if (g[q]) g[q] = Math.max(1, px(g[q]));
  for (const q of ["in", "out"]) if (g.fx && g.fx[q] && g.fx[q].dist) g.fx[q].dist = px(g.fx[q].dist);
  const xy = a => Array.isArray(a) ? { x: px(a[0]) + cx, y: px(a[1]) + cy } : { ...a, x: px(a.x) + cx, y: px(a.y) + cy };
  if (g.pts) g.pts = g.pts.map(xy);
  if (Array.isArray(g.box)) g.box = { x: px(g.box[0]) + cx, y: px(g.box[1]) + cy, w: px(g.box[2]), h: px(g.box[3]) };
  if (g.tail) g.tail = xy(g.tail);
  if (g.type === "text") {
    g.box = { x: 0, y: 0, w: 1, h: 1 }; const b = G.fit(g);
    g.box = where === "bottom" ? { ...b, x: (W - b.w) / 2, y: H * .93 - b.h } : { ...b, x: cx - b.w / 2, y: cy - b.h / 2 };
  }
  return round(g);
}
function round(g) {
  const r = Math.round; if (g.box) g.box = { x: r(g.box.x), y: r(g.box.y), w: r(g.box.w), h: r(g.box.h) };
  if (g.tail) g.tail = { x: r(g.tail.x), y: r(g.tail.y) };
  if (g.pts) for (const p of g.pts) { p.x = r(p.x); p.y = r(p.y); } return g;
}
function names(g) {                                         // 도착지 이름이 화면 밖으로 나가면 그 이름만 반대쪽으로
  if (g.type !== "route") return g; const [W, H] = N.canvasSize(), side = g.side || "r";
  for (const p of g.pts) {
    delete p.side; if (!p.name) continue; const over = s => { const a = G.nameLay(g, { ...p, side: s }).area; return Math.max(0, 6 - a.x) + Math.max(0, a.x + a.w - W + 6) + Math.max(0, 6 - a.y) + Math.max(0, a.y + a.h - H + 6); };
    if (over(side) > 0) { const s = [side, { r: "l", l: "r", u: "d", d: "u" }[side], "u", "d", "l", "r"].sort((x, y) => over(x) - over(y))[0]; if (s !== side) p.side = s; }
  }
  return g;
}
function shift(g, dx, dy) {
  const q = clone(g); if (q.box) { q.box.x += dx; q.box.y += dy; } if (q.tail) { q.tail.x += dx; q.tail.y += dy; }
  for (const p of q.pts || []) { p.x += dx; p.y += dy; } return q;
}
const findPre = id => { for (const [, l] of PRE) for (const x of l) if (x[0] === id) return x; const m = mine.find(x => "my:" + x.id === id); return m && [id, m.name, m.g, "mine"]; };

// ── 넣기 ────────────────────────────────────────────────
function add(id, at, tid, cx, cy) {
  const p = findPre(id); if (!p) return;
  const [W, H] = N.canvasSize(), free = cx === undefined; let g;
  if (p[3] === "mine") { const b = G.fit(p[2]); g = round(free ? clone(p[2]) : shift(p[2], cx - b.x - b.w / 2, cy - b.y - b.h / 2)); }
  else g = place(p[2], free ? W / 2 : cx, free ? H / 2 : cy, free ? p[3] : null);
  return G.ready(g).then(() => { g = round(G.refit(g)); return api.add_gfx(g, N.hasClips() ? Math.round(at) : 0, tid, G.fit(g)); }).then(r => {
    N.apply(r); if (!r.ok) return r;
    const [tr, c] = N.findClip(r.made); S.sel = new Set([r.made]); S.range = null; S.focus = "timeline"; S.stageFor = null; S.gxPt = null;
    if (!(c.start <= S.pos && S.pos < c.start + c.dur)) N.seek(c.start, true);
    N.renderTimeline(); N.renderInspector(); N.updateStage(); N.showLane(tr.id);
    N.status(g.type === "route" ? "이동 경로를 넣었습니다. 점을 끌어 옮기고, 선 위를 누르면 점이 더해집니다. 막대 끝을 끌면 그려지는 시간이 바뀝니다"
      : g.type === "arrow" ? "끝점을 끌어 가리킬 곳을 정합니다" : typed(g) ? "바로 글을 쓰세요. 바깥을 누르거나 Esc를 누르면 끝납니다. 점을 끌면 크기가 바뀝니다" : "끌어서 옮기고, 점을 끌어 크기를 바꿉니다. 두 번 누르면 안에 글을 씁니다");
    if (typed(g)) startEdit(c); return r;
  });
}
const typed = g => g.type === "text" || g.type === "bubble";          // 글이 주인공인 것: 넣자마자, 그리고 고른 뒤 한 번 더 누르면 바로 쓴다
const boxOf = g => { const b = G.fit(g); return { x: b.x, y: b.y, w: Math.max(1, b.w), h: Math.max(1, b.h) }; };
function commit(c, g) {                                     // 고친 모양을 저장 (되돌리기 한 번)
  g = names(round(G.refit(clone(g)))); S.gx = { cid: c.id, g };
  const mark = S.gx;
  return api.do("set_gfx", { clip_id: c.id, gfx_data: g, xf: boxOf(g) }).then(r => { if (S.gx === mark) S.gx = null; N.apply(r); if (!r.ok) { N.renderStageNow(); N.renderInspector(); } return r; });
}
function live(c, g) { S.gx = { cid: c.id, g }; if (S.stage) N.renderStageNow(); const b = document.querySelector(`.lane > .clip[data-cid="${c.id}"]`); if (b && g.type === "route") b.querySelectorAll(".gst").forEach((e, i) => { const t = G.routeTimes(g, c.src_in, c.dur)[i]; if (t !== undefined) e.style.left = N.t2x(t) + "px"; }); }

// ── 왼쪽 '그래픽' 탭 ─────────────────────────────────────
function thumb(cv, g, clip, t) {
  const b = G.box(g), x = cv.getContext("2d"), dpr = Math.min(2, devicePixelRatio || 1), w = cv.clientWidth || 90, h = cv.clientHeight || 50;
  if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  const k = Math.min(cv.width / b.w, cv.height / b.h) * .92;
  x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, cv.width, cv.height); x.setTransform(k, 0, 0, k, cv.width / 2 - (b.x + b.w / 2) * k, cv.height / 2 - (b.y + b.h / 2) * k);
  G.draw(x, g, G.state(g, clip, t));
}
const SHOW = { start: 0, src_in: 0, dur: 3 * G.TPS }, MID = 1.9 * G.TPS, END = 2.45 * G.TPS;
function fxDemo(k) { const g = place(k === "type" ? { ...BASE.text, text: "텍스트", size: 130, sh: 0 } : { ...SHAPE, shape: "round", r: 30, text: "효과", size: 110, bw: 0, bg: "#4d8dd8", box: [-190, -110, 380, 220] }, 300, 170); g.fx = effect({}, k, g); return g; }
const still = (id, g) => FX[id] && id !== "drift" ? .22 * G.TPS : g.type === "route" ? END : MID;        // 효과는 나타나는 도중의 모습으로
function thumbG(id) { if (FX[id]) return fxDemo(id); const p = findPre(id), g = p[3] === "mine" ? clone(p[2]) : place(p[2], 960, 540); if (g.type === "text" && g.wrap) g.wrap = 0; return G.refit(g); }
function renderPane(fx) {                                   // fx: '효과' 탭, 아니면 '그래픽' 탭
  const box = $(fx ? "fxList" : "gfxList"), tile = (id, n, tip, cls = "") => `<div class="gtile ${cls}" draggable="true" data-gid="${esc(id)}" title="${esc(tip)}"><canvas></canvas><div class="nm">${esc(n)}</div>${id.startsWith("my:") ? `<button class="x" data-gdel="${esc(id)}" title="내 모양에서 지우기">✕</button>` : ""}</div>`;
  box.innerHTML = fx ? `<h4 class="trh">효과 <span>타임라인의 클립이나 가운데 화면의 그림에 끌어다 놓기</span></h4>` + Object.entries(FX).map(([k, n]) => tile(k, n, `${n}: ${FXTIP[k]}`, "fx")).join("")
    + `<div class="fxNote">${FXNOTE}</div>` : PRE.map(([h, l]) => `<h4 class="trh">${h}</h4>` + l.map(([id, n]) => tile(id, n, `${n}: 가운데 화면이나 타임라인으로 끌어다 놓으세요 (두 번 누르기: 재생 위치에 넣기)`, id === "route" ? "wide" : "")).join("")).join("")
    + (mine.length ? `<h4 class="trh">내 모양</h4>` + mine.map(m => tile("my:" + m.id, m.name, `${m.name}: 저장해 둔 모양`)).join("") : "");
  for (const t of box.querySelectorAll(".gtile")) { const g = thumbG(t.dataset.gid); thumb(t.querySelector("canvas"), g, SHOW, still(t.dataset.gid, g)); }
}
let hov = null;
function hover(t) {                                         // 올려 두면 움직여 보인다
  if (hov && hov.t === t) return; if (hov) { cancelAnimationFrame(hov.raf); thumb(hov.cv, hov.g, SHOW, still(hov.t.dataset.gid, hov.g)); hov = null; }
  if (!t) return; const cv = t.querySelector("canvas"), g = thumbG(t.dataset.gid), t0 = performance.now(); hov = { t, cv, g, raf: 0 };
  const go = now => { if (!hov || hov.t !== t) return; thumb(cv, g, SHOW, ((now - t0) / 1000 % 3.4) * G.TPS); hov.raf = requestAnimationFrame(go); }; hov.raf = requestAnimationFrame(go);
}
for (const L of ["gfxList", "fxList"].map($)) {
  L.addEventListener("pointermove", e => hover(e.target.closest(".gtile"))); L.addEventListener("pointerleave", () => hover(null));
  L.addEventListener("dragstart", e => {
    const t = e.target.closest(".gtile"); if (!t) return; const id = t.dataset.gid; hover(null);
    e.dataTransfer.setData(FX[id] ? "text/nfc-gfe" : "text/nfc-gfx", id); e.dataTransfer.effectAllowed = "copy"; S.gxDrag = id;
    if (N.hasClips()) { if (S.playing) api.play(false).then(r => { if (r && r.ok) { S.playing = r.playing; N.renderPlayhead(); } }); S.playing = false; if (!FX[id] || N.visibleImages(S.pos).length) S.dropView = true; N.updateStage(); }
  });
  L.addEventListener("dragend", () => { S.gxDrag = null; dropMark(null); N.dropLine(null); N.hideSnap(); N.endDropView(); });
  L.addEventListener("dblclick", e => { const t = e.target.closest(".gtile"); if (!t || e.target.closest(".x")) return; if (FX[t.dataset.gid]) return addFx(t.dataset.gid, selFx()); add(t.dataset.gid, spot(), null); });
}
$("gfxList").addEventListener("click", e => { const x = e.target.closest("[data-gdel]"); if (x) { mine = mine.filter(m => "my:" + m.id !== x.dataset.gdel); api.gfx_presets(mine).then(() => renderPane()); } });
const spot = () => S.pos >= S.v.end ? Math.max(0, S.v.end - 5 * G.TPS) : S.pos;
const selG = () => { if (S.sel.size !== 1) return null; const [, c] = N.findClip([...S.sel][0]); return isG(c) ? c : null; };
function keep(c) {
  const g = clone(gOf(c)); for (const p of g.pts || []) delete p.at;
  mine = [...mine, { id: Math.random().toString(36).slice(2, 10), name: (g.text || "").replace(/\s+/g, " ").trim().slice(0, 14) || TYPE[g.type], g }];
  api.gfx_presets(mine).then(r => { if (!r.ok) { mine.pop(); return N.toast(r.error, { err: true }); } renderPane(); N.status("'그래픽' 탭의 '내 모양'에 저장했습니다. 다른 프로젝트에서도 쓸 수 있습니다"); });
}

// ── 효과 ────────────────────────────────────────────────
function one(k, g) { return k === "type" ? { k, d: Math.round(clamp(G.chars(g) * .09, .4, 3) * 10) / 10 } : k === "slide" ? { k, d: .5, dir: "l", dist: Math.round(140 * scale()) } : k === "reveal" ? { k, d: .7, dir: "l" } : { k, d: .5 }; }
function effect(fx, k, g) {
  if (k === "drift") return { ...fx, loop: { k, amp: Math.round(10 * scale()), sec: 5 } };
  return { ...fx, in: one(k, g), out: k === "type" ? (fx || {}).out || { k: "fade", d: .5 } : one(k, g) };
}
// 효과는 그래픽이면 모양 안(g.fx)에, 이미지면 클립(data.ani)에 둔다. 계산은 모두 gfx.js의 state (파이썬은 nfcore/gfx.py의 move)
const isImg = c => !isG(c) && N.isImageClip(c);
const fxHost = c => isG(c) ? gOf(c) : { type: "image", fx: S.ani && S.ani.cid === c.id ? S.ani.fx : (c.data || {}).ani || {} };
const selFx = () => { if (S.sel.size !== 1) return null; const [, c] = N.findClip([...S.sel][0]); return c && (isG(c) || isImg(c)) ? c : null; };
const fxOk = (k, g) => !(k === "type" && (g.type === "arrow" || !G.chars(g)));
function setAni(c, fx) { const mark = S.ani = { cid: c.id, fx }; return api.do("set_ani", { clip_id: c.id, fx }).then(r => { if (S.ani === mark) S.ani = null; N.apply(r); if (!r.ok) { N.renderStageNow(); N.renderInspector(); } return r; }); }
function addFx(k, c) {
  if (!c) return N.toast("효과를 넣을 텍스트·도형·이미지·이동 경로를 먼저 고르거나, 그 위로 끌어다 놓아 주세요");
  if (N.findClip(c.id)[0].lock) return N.toast("잠긴 트랙입니다. 자물쇠를 눌러 풀어 주세요");
  const g = clone(fxHost(c)); if (!fxOk(k, g)) return N.toast("타자기는 텍스트가 있는 것에만 넣을 수 있습니다");
  g.fx = effect(g.fx || {}, k, g); S.sel = new Set([c.id]); S.focus = "timeline"; S.range = null; N.renderTimeline();
  (isG(c) ? commit(c, g) : setAni(c, g.fx)).then(r => { if (r.ok) { N.renderInspector(); N.updateStage(); N.status(`'${c.name}'에 ${FX[k]} 효과를 넣었습니다. 오른쪽 칸에서 길이와 방향을 바꿉니다`); } });
}
function under(e) {                                         // 커서 밑의 그래픽·이미지 클립 (타임라인 막대 또는 가운데 화면). 영상이면 false
  let video = false;
  for (const el of document.elementsFromPoint(e.clientX, e.clientY)) {
    const q = el.closest && (el.closest(".lane > .clip") || el.closest("[data-gb]") || el.closest("#stage .simg")); if (!q) continue;
    const c = N.findClip(q.dataset.cid || q.dataset.gb)[1]; if (c && (isG(c) || isImg(c))) return c; if (c) video = true;
  }
  return video ? false : null;
}
function dropMark(c) { document.querySelectorAll(".gfxon").forEach(x => x.classList.remove("gfxon")); if (c) document.querySelectorAll(`.lane > .clip[data-cid="${c.id}"], [data-gb="${c.id}"], #stage .simg[data-cid="${c.id}"]`).forEach(x => x.classList.add("gfxon")); }
const has = (e, k) => [...e.dataTransfer.types].includes(k);
function fxOver(e) { const c = under(e), ok = c && fxOk(S.gxDrag, fxHost(c)); e.preventDefault(); e.dataTransfer.dropEffect = ok ? "copy" : "none"; dropMark(ok ? c : null); $("status").textContent = ok ? `놓으면 '${c.name}'에 ${FX[S.gxDrag] || ""} 효과` : c ? "타자기는 텍스트가 있는 것에만 넣을 수 있습니다" : c === false ? "영상과 소리 클립에는 '전환' 탭의 효과를 쓰세요" : "텍스트·도형·이미지·이동 경로 위에 놓아 주세요"; }
$("scroller").addEventListener("dragover", e => {
  if (has(e, "text/nfc-gfe")) { e.stopImmediatePropagation(); return fxOver(e); }
  if (!has(e, "text/nfc-gfx")) return;
  e.stopImmediatePropagation(); e.preventDefault(); e.dataTransfer.dropEffect = "copy";
  N.dropLine(N.hasClips() ? N.snapTo(N.tAt(e.clientX), N.snapTargets(new Set()), false) : 0); $("status").textContent = "놓으면 이 시간부터 영상 위에 나타납니다";
}, true);
$("scroller").addEventListener("dragleave", e => { if (!$("scroller").contains(e.relatedTarget)) { dropMark(null); N.hideSnap(); } });
$("scroller").addEventListener("drop", e => {
  if (has(e, "text/nfc-gfe")) { e.stopImmediatePropagation(); e.preventDefault(); const c = under(e), k = e.dataTransfer.getData("text/nfc-gfe"); dropMark(null); N.endDropView(); return c === false ? N.toast("영상과 소리 클립에는 '전환' 탭의 효과를 쓰세요. 이 효과는 텍스트·도형·이미지·이동 경로에 넣습니다") : addFx(k, c); }
  if (!has(e, "text/nfc-gfx")) return;
  e.stopImmediatePropagation(); e.preventDefault(); const id = e.dataTransfer.getData("text/nfc-gfx"), at = N.hasClips() ? N.snapTo(N.tAt(e.clientX), N.snapTargets(new Set()), false) : 0;
  const ln = document.elementsFromPoint(e.clientX, e.clientY).map(x => x.closest && x.closest(".lane")).find(Boolean); N.dropLine(null); N.hideSnap(); N.endDropView(); add(id, at, ln ? ln.dataset.tid : null);
}, true);
$("stage").addEventListener("dragover", e => { if (has(e, "text/nfc-gfe")) { e.stopImmediatePropagation(); return fxOver(e); } if (has(e, "text/nfc-gfx")) { e.stopImmediatePropagation(); e.preventDefault(); e.dataTransfer.dropEffect = "copy"; $("status").textContent = "놓은 자리에 나타납니다"; } }, true);
$("stage").addEventListener("drop", e => {
  if (has(e, "text/nfc-gfe")) { e.stopImmediatePropagation(); e.preventDefault(); const c = under(e), k = e.dataTransfer.getData("text/nfc-gfe"); dropMark(null); N.endDropView(); return c === false ? N.toast("영상과 소리 클립에는 '전환' 탭의 효과를 쓰세요. 이 효과는 텍스트·도형·이미지·이동 경로에 넣습니다") : addFx(k, c); }
  if (!has(e, "text/nfc-gfx")) return;
  e.stopImmediatePropagation(); e.preventDefault(); const p = at(e), id = e.dataTransfer.getData("text/nfc-gfx"); N.endDropView(); add(id, spot(), null, Math.round(p.x), Math.round(p.y));
}, true);

// ── 가운데 화면 ─────────────────────────────────────────
function at(e) { const g = N.viewGeom(), r = $("vbox").getBoundingClientRect(); return { x: (e.clientX - r.left - 1 - g.left) / g.k, y: (e.clientY - r.top - 1 - g.top) / g.k, k: g.k }; }
const px = (v, k) => (v * k).toFixed(2) + "px";
function stageHtml(c, k, sel) {                             // 그림은 canvas, 누르는 곳은 그 위의 투명한 것 (선은 선을 따라)
  const g = gOf(c), b = G.sweep(g), f = G.fit(g), cls = sel ? " sel" : "";
  let h = `<canvas class="gxc" data-gc="${c.id}" data-a="${sel ? 1 : c.alpha}" style="left:${px(b.x, k)};top:${px(b.y, k)};width:${px(b.w, k)};height:${px(b.h, k)}"></canvas>`;
  if (g.pts) {
    const L = G.polyline(g).pts, x = b.x, y = b.y, d = L.map((p, i) => `${i ? "L" : "M"}${((p[0] - x) * k).toFixed(1)} ${((p[1] - y) * k).toFixed(1)}`).join("");
    h += `<svg class="gxl" style="left:${px(x, k)};top:${px(y, k)};width:${px(b.w, k)};height:${px(b.h, k)}"><path data-gb="${c.id}" d="${d}" stroke-width="${Math.max(16, (g.w || 8) * k + 10)}"/></svg>`;
    if (sel && g.type === "route") h += `<div class="gxf dim" style="left:${px(f.x, k)};top:${px(f.y, k)};width:${px(f.w, k)};height:${px(f.h, k)}"></div>`;
  } else h += `<div class="gxf${cls}" data-gb="${c.id}" style="left:${px(f.x, k)};top:${px(f.y, k)};width:${px(f.w, k)};height:${px(f.h, k)}"></div>`;
  return h;
}
function handles(c, v) {                                    // v: viewGeom. 화면 밖으로 나가도 잡을 수 있게 안쪽으로 당긴다
  const g = gOf(c), k = v.k, f = G.fit(g), lo = [-v.left + 7, -v.top + 7], hi = [v.bw - v.left - 7, v.bh - v.top - 7], out = [];
  const hd = (id, x, y, cls = "", tip = "") => out.push(`<i class="gh ${cls}" data-gh="${id}" data-cid="${c.id}" title="${tip}" style="left:${clamp(x * k, lo[0], hi[0]).toFixed(1)}px;top:${clamp(y * k, lo[1], hi[1]).toFixed(1)}px"></i>`);
  const X = [f.x, f.x + f.w / 2, f.x + f.w], Y = [f.y, f.y + f.h / 2, f.y + f.h];
  if (g.type !== "arrow") { const o = g.type === "route" ? 22 / k : 0; hd("nw", X[0] - o, Y[0] - o, "nw"); hd("ne", X[2] + o, Y[0] - o, "ne"); hd("sw", X[0] - o, Y[2] + o, "sw"); hd("se", X[2] + o, Y[2] + o, "se"); }
  if (g.type === "text") { hd("w", X[0], Y[1], "ew", "끌어서 상자 너비 정하기 (글이 그 안에서 줄을 바꿉니다)"); hd("e", X[2], Y[1], "ew", "끌어서 상자 너비 정하기 (글이 그 안에서 줄을 바꿉니다)"); hd("n", X[1], Y[0], "ns", "끌어서 크게·작게"); hd("s", X[1], Y[2], "ns", "끌어서 크게·작게"); }
  if (g.box && g.type !== "text") { hd("w", X[0], Y[1], "ew"); hd("e", X[2], Y[1], "ew"); hd("n", X[1], Y[0], "ns"); hd("s", X[1], Y[2], "ns"); }
  if (g.tail) hd("t", g.tail.x, g.tail.y, "pt", "꼬리를 끌어 말하는 사람 쪽으로");
  if (g.type === "arrow") { g.pts.forEach((p, i) => hd("p" + i, p.x, p.y, "pt")); if (g.pts.length === 2) { const m = G.cutLine(G.polyline(g), 0, G.polyline(g).len / 2).pop(); if (m) hd("bend", m[0], m[1], "mid", "끌면 굽은 화살표가 됩니다"); } }
  if (g.type === "route") {
    g.pts.forEach((p, i) => hd("p" + i, p.x, p.y, (i === 0 || p.stop ? "pt" : "mid") + (S.gxPt === i ? " on" : ""), i === 0 ? "출발점" : p.stop ? "도착지 · 오른쪽 단추: 이름, 꺾는 점으로 바꾸기, 지우기" : "꺾는 점 · 오른쪽 단추: 도착지로 바꾸기, 지우기"));
    const n = g.pts.length, a = g.pts[n - 2], b = g.pts[n - 1], d = Math.hypot(b.x - a.x, b.y - a.y) || 1, e = 34 / k; hd("plus", b.x + (b.x - a.x) / d * e, b.y + (b.y - a.y) / d * e, "plus", "누르거나 끌면 다음 도착지가 이어집니다");
  }
  return out.join("");
}
function paint() {                                          // 그림판마다 지금 시간의 모습을 그린다. 고른 것은 다 나타난 모습도 옅게
  if (!S.stage) return; const v = N.viewGeom(), dpr = v.dpr;
  for (const cv of $("stage").querySelectorAll(".gxc")) {
    const c = N.findClip(cv.dataset.gc)[1]; if (!isG(c)) continue;
    const g = gOf(c), b = G.sweep(g), k = v.k * dpr, w = Math.max(1, Math.min(6000, Math.round(b.w * k))), h = Math.max(1, Math.min(6000, Math.round(b.h * k)));
    if (edit && edit.cid === c.id) Object.assign(cv.style, { left: px(b.x, v.k), top: px(b.y, v.k), width: px(b.w, v.k), height: px(b.h, v.k) });
    cv.width = w; cv.height = h; const x = cv.getContext("2d"), set = () => x.setTransform(w / b.w, 0, 0, h / b.h, -b.x * w / b.w, -b.y * h / b.h), st = G.state(g, c, S.stage.t), sel = c.id === S.stage.clip;
    if (edit && edit.cid === c.id) { set(); G.draw(x, g, { a: 1, dx: 0, dy: 0, k: 1, rv: null, ch: null }); continue; }
    x.globalAlpha = 1;
    if (sel) { set(); const all = { ...st, a: 1, dx: 0, dy: 0, k: 1, rv: null, ch: null, go: -1, dots: (st.dots || []).map(() => 1) }; if (JSON.stringify(all) !== JSON.stringify(st) && !(st.a >= .999 && st.k === 1 && !st.rv && st.ch === null && !(st.go >= 0 && st.dots.some(q => q < 1)))) { G.draw(x, { ...g, op: 30 }, all); } }
    set(); G.draw(x, +cv.dataset.a < 1 ? { ...g, op: (g.op === undefined ? 100 : g.op) * cv.dataset.a } : g, st);
  }
}
function guide(x, y) { for (const q of document.querySelectorAll("#stage .gxg")) q.remove(); const cv = document.querySelector("#stage .canvas"), v = N.viewGeom(); if (!cv) return; if (x !== null) cv.insertAdjacentHTML("beforeend", `<i class="gxg v" style="left:${px(x, v.k)}"></i>`); if (y !== null) cv.insertAdjacentHTML("beforeend", `<i class="gxg h" style="top:${px(y, v.k)}"></i>`); }
function nearOn(g, p) {                                     // 선 위에서 가장 가까운 자리 → 어느 점 뒤에 끼울지
  const L = G.polyline(g); let best = null, bd = 1e9; for (const q of L.pts) { const d = Math.hypot(q[0] - p.x, q[1] - p.y); if (d < bd) { bd = d; best = q; } }
  let i = 1; while (i < g.pts.length - 1 && L.at[i] < best[2]) i++; return { i, x: Math.round(best[0]), y: Math.round(best[1]) };
}
function down(e) {                                          // true면 여기서 처리함
  const el = e.target.closest("[data-gh], [data-gb]"); if (e.target.closest("#gxEdit")) return true;
  const wrote = !!edit; if (edit) endEdit();
  if (!el) { if (S.gxPt != null) S.gxPt = null; return false; }
  e.preventDefault(); const [tr, c] = N.findClip(el.dataset.cid || el.dataset.gb); if (!c) return true;
  if (e.button === 2) return true;
  const again = !wrote && S.sel.size === 1 && S.sel.has(c.id);
  if (!again) { S.sel = new Set([c.id]); S.stageFor = c.id; S.gxPt = null; N.renderTimeline(); N.renderInspector(); N.updateStage(); }
  S.focus = "timeline";
  if (tr.lock) { N.toast("잠긴 트랙입니다. 트랙 머리의 자물쇠를 눌러 풀어 주세요"); return true; }
  const p = at(e); let g0 = clone(gOf(c)), h = el.dataset.gh || "body";
  if (h === "plus") { const b = g0.pts[g0.pts.length - 1], a = g0.pts[g0.pts.length - 2], d = Math.hypot(b.x - a.x, b.y - a.y) || 1, s = 120 * scale(); const last = g0.pts.length - 1; if (!b.stop) b.stop = 1; g0.pts.push({ x: Math.round(b.x + (b.x - a.x) / d * s), y: Math.round(b.y + (b.y - a.y) / d * s), stop: 1 }); h = "p" + (last + 1); drag = { fresh: true }; } else drag = {};
  if (h === "bend") { const L = G.polyline(g0), m = G.cutLine(L, 0, L.len / 2).pop(); g0.pts.splice(1, 0, { x: m[0], y: m[1] }); h = "p1"; }
  if (/^p\d+$/.test(h) && g0.type === "route") S.gxPt = +h.slice(1); else if (h === "body") S.gxPt = null;
  Object.assign(drag, { c, h, g0, g: g0, p, again, x0: e.clientX, y0: e.clientY, moved: false }); if (drag.fresh) live(c, g0); else N.renderStageNow();
  $("stage").setPointerCapture(e.pointerId); return true;
}
function move(e) {
  const d = drag; if (!d) return false; if (Math.abs(e.clientX - d.x0) + Math.abs(e.clientY - d.y0) > 3) d.moved = true; if (!d.moved) return true;
  const q = at(e), dx = q.x - d.p.x, dy = q.y - d.p.y, [W, H] = N.canvasSize(), g0 = d.g0; let g = clone(g0), gx = null, gy = null; const near = 9 / q.k;
  if (d.h === "body") {
    const b = G.fit(g0); let mx = dx, my = dy; if (e.shiftKey) { if (Math.abs(dx) > Math.abs(dy)) my = 0; else mx = 0; }
    if (!e.altKey) {
      for (const [a, t] of [[.5, W / 2], [0, W * .05], [1, W * .95]]) if (gx === null && Math.abs(b.x + b.w * a + mx - t) < near) { mx = t - b.x - b.w * a; gx = t; }
      for (const [a, t] of [[.5, H / 2], [0, H * .05], [1, H * .95]]) if (gy === null && Math.abs(b.y + b.h * a + my - t) < near) { my = t - b.y - b.h * a; gy = t; }
    }
    g = shift(g0, mx, my);
  } else if (/^p\d+$/.test(d.h)) { const i = +d.h.slice(1); g.pts[i].x += dx; g.pts[i].y += dy; if (e.shiftKey && g.pts.length > 1) { const o = g.pts[i ? i - 1 : 1], r = Math.hypot(g.pts[i].x - o.x, g.pts[i].y - o.y), a = Math.round(Math.atan2(g.pts[i].y - o.y, g.pts[i].x - o.x) / (Math.PI / 12)) * (Math.PI / 12); g.pts[i].x = o.x + Math.cos(a) * r; g.pts[i].y = o.y + Math.sin(a) * r; } }
  else if (d.h === "t") { g.tail.x += dx; g.tail.y += dy; }
  else {
    const b = G.fit(g0), L = d.h.includes("w"), R = d.h.includes("e"), T = d.h.includes("n"), B = d.h.includes("s"), corner = d.h.length === 2;
    let w = Math.max(12, b.w + (L ? -dx : R ? dx : 0)), h = Math.max(12, b.h + (T ? -dy : B ? dy : 0));
    if (corner && (!e.shiftKey || g.type === "text")) { const k = Math.max(.04, Math.abs(w / b.w - 1) > Math.abs(h / b.h - 1) ? w / b.w : h / b.h); w = b.w * k; h = b.h * k; }
    const nx = L ? b.x + b.w - w : b.x, ny = T ? b.y + b.h - h : b.y;
    if (g.type === "text") {
      if (corner || T || B) { const k = Math.max(corner ? w / b.w : h / b.h, 8 / g0.size); for (const q of ["size", "pad", "ow", "bw", "r", "wrap", "wide"]) if (g0[q]) g[q] = Math.max(1, Math.round(g0[q] * k * 10) / 10); const f = G.fit(g); g.box = { x: L ? b.x + b.w - f.w : corner ? b.x : b.x + (b.w - f.w) / 2, y: T ? b.y + b.h - f.h : b.y, w: f.w, h: f.h }; }
      else { g.wrap = g.wide = Math.round(Math.max(g0.size, w - 2 * G.padOf(g0))); const f = G.fit(g); g.box = { x: L ? b.x + b.w - f.w : b.x, y: b.y, w: f.w, h: f.h }; }
    } else if (g.pts) { const kx = w / b.w, ky = h / b.h; g.pts = g0.pts.map(p => ({ ...p, x: nx + (p.x - b.x) * (b.w > 1 ? kx : 1), y: ny + (p.y - b.y) * (b.h > 1 ? ky : 1) })); }
    else g.box = { x: nx, y: ny, w, h };
  }
  d.g = g; live(d.c, g); guide(gx, gy);
  const b = G.fit(g); $("status").textContent = d.h === "body" ? `위치 ${Math.round(b.x)}, ${Math.round(b.y)} · Shift: 곧게 · Alt: 붙지 않기` : g.type === "text" ? "ew".includes(d.h) ? `상자 너비 ${Math.round(b.w)} · 글자를 키우려면 모서리나 위아래 점` : `글자 크기 ${Math.round(g.size)}` : `${Math.round(b.w)}×${Math.round(b.h)}`;
  return true;
}
function up() {
  const d = drag; if (!d) return false; drag = null; guide(null, null); const c = N.findClip(d.c.id)[1]; if (!c) return true;
  if (d.moved || d.fresh) { if (d.fresh) S.gxPt = d.g.pts.length - 1; commit(c, d.g); api.ui_log(`그래픽 끌기 끝: ${d.g.type} ${d.h} → ${JSON.stringify(G.fit(d.g))}${d.g.size ? " 글자 " + Math.round(d.g.size) : ""}`); return true; }
  S.gx = null;
  if (d.h === "body" && d.g0.type === "route") { const q = nearOn(d.g0, d.p), g = clone(d.g0); g.pts.splice(q.i, 0, { x: q.x, y: q.y }); S.gxPt = q.i; commit(c, g).then(r => { if (r.ok) N.status("꺾는 점을 더했습니다. 끌어서 모양을 잡고, 오른쪽 단추로 도착지로 바꿀 수 있습니다"); }); return true; }
  // 두 번 누르기: 누를 때마다 화면을 다시 그리므로 브라우저의 dblclick 대신 직접 센다
  if (d.h === "body" && d.again && typed(d.g0)) { startEdit(c, d.x0, d.y0); return true; }      // 골라 둔 텍스트를 한 번 더 누르면 바로 쓴다
  if (d.h === "body" && !d.g0.pts) { const now = performance.now(), two = tap.id === c.id && now - tap.at < 450; tap = { id: two ? "" : c.id, at: now }; if (two) { startEdit(c); return true; } }
  N.renderStageNow(); N.renderInspector(); return true;
}
function ptMenu(c, i, x, y) {
  const g = clone(gOf(c)), p = g.pts[i], last = i === g.pts.length - 1, go = f => () => { f(); commit(c, g); }; S.gxPt = i;
  const it = [[i === 0 ? "출발점 이름 적기…" : "이름 적기…", () => { N.renderInspector(); const q = document.querySelector(`#insBody [data-gk="pts.${i}.name"]`); if (q) q.focus(); }]];
  if (i && !last) it.push(p.stop ? ["꺾는 점으로 바꾸기 (점을 남기지 않음)", go(() => { delete p.stop; delete p.at; delete p.name; })] : ["도착지로 바꾸기 (점이 남음)", go(() => { p.stop = 1; })]);
  if (p.at !== undefined && p.at !== null) it.push(["닿는 시간을 저절로 정하기", go(() => { delete p.at; })]);
  it.push("-", ["이 점 지우기 (Delete)", go(() => g.pts.splice(i, 1)), g.pts.length <= 2]); N.showMenu(x, y, it);
}
function dropPoint() {                                      // Delete: 고른 점이 있으면 점만
  const c = selG(); if (!c || S.gxPt == null || gOf(c).type !== "route") return false; const g = clone(gOf(c)); if (!g.pts[S.gxPt]) { S.gxPt = null; return false; }
  if (g.pts.length <= 2) { N.toast("점은 두 개가 있어야 합니다. 경로 전체를 지우려면 타임라인의 막대를 누르고 Delete를 누르세요"); return true; }
  g.pts.splice(S.gxPt, 1); S.gxPt = null; commit(c, g).then(r => { if (r.ok) N.status("점을 지웠습니다"); }); return true;
}
function menu(c, x, y) {
  const g = gOf(c), [W, H] = N.canvasSize(), to = (fx, fy) => () => { const b = G.fit(g); commit(c, shift(g, fx * (W - b.w) - b.x, fy * (H - b.h) - b.y)); }, it = [];
  if (!g.pts) it.push(["글 고치기 (한 번 더 누르기)", () => startEdit(c)]);
  it.push(["화면 가운데로", to(.5, .5)], ["아래 가운데로", to(.5, .93)], ["오른쪽 위로", to(.95, .06)], "-", ["'내 모양'에 저장", () => keep(c)], ["똑같은 것 하나 더", () => { const q = round(shift(g, 40 * scale(), 40 * scale())); for (const p of q.pts || []) if (p.at != null) delete p.at; api.add_gfx(q, c.start, null, boxOf(q), c.dur).then(r => { N.apply(r); if (r.ok) { S.sel = new Set([r.made]); N.renderTimeline(); N.renderInspector(); N.updateStage(); } }); }], "-", ["지우기", () => { S.sel = new Set([c.id]); S.gxPt = null; S.focus = "timeline"; N.CMD.delete(); }]);
  N.showMenu(x, y, it);
}
$("stage").addEventListener("contextmenu", e => {
  const el = e.target.closest("[data-gh], [data-gb]"); if (!el) return; e.preventDefault(); e.stopImmediatePropagation(); const c = N.findClip(el.dataset.cid || el.dataset.gb)[1]; if (!c) return;
  if (!S.sel.has(c.id)) { S.sel = new Set([c.id]); S.stageFor = c.id; N.renderTimeline(); N.renderInspector(); N.updateStage(); }
  const m = /^p(\d+)$/.exec(el.dataset.gh || ""); if (m && gOf(c).type === "route") return ptMenu(c, +m[1], e.clientX, e.clientY); menu(c, e.clientX, e.clientY);
}, true);

// ── 화면에서 바로 글 고치기: 글자는 그림으로 보이고, 그 위에 글자색이 투명한 입력 칸이 겹친다 ──
function startEdit(c, x, y) {
  if (!S.stage) { S.sel = new Set([c.id]); N.updateStage(); } if (!S.stage) return;
  endEdit(); edit = { cid: c.id, g: clone(gOf(c)), g0: clone(gOf(c)), was: JSON.stringify(gOf(c)) }; S.gx = { cid: c.id, g: edit.g };
  const t = document.createElement("textarea"); t.id = "gxEdit"; t.spellcheck = false; t.value = edit.g.text || ""; document.querySelector("#stage .canvas").appendChild(t); edit.el = t; layEdit(); paint(); t.focus(); api.ui_log("화면에서 글 쓰기 시작");
  if (x === undefined) t.select(); else { const q = document.caretPositionFromPoint && document.caretPositionFromPoint(x, y); t.setSelectionRange(...(q && q.offsetNode === t ? [q.offset, q.offset] : [t.value.length, t.value.length])); }
  t.addEventListener("input", () => { edit.g = G.refit({ ...edit.g0, text: t.value });      // 늘 처음 자리에서 맞춘다 (한 글자마다 반올림이 쌓여 밀리지 않게)
    S.gx = { cid: c.id, g: edit.g }; layEdit(); paint(); const q = document.querySelector('#insBody [data-gk="text"]'); if (q) q.value = t.value; });
  t.addEventListener("keydown", e => { e.stopPropagation(); if (e.key === "Escape") { e.preventDefault(); endEdit(); } });
  t.addEventListener("blur", () => endEdit());
}
function layEdit() {
  const v = N.viewGeom(), g = edit.g, k = v.k, L = G.textLay(g), room = g.type === "text" && !g.wide ? g.size * .6 : 0, side = { l: 0, r: 1 }[g.align] ?? .5, f = G.fit(g), p = g.type === "text" ? G.padOf(g) : g.pad || 20, top = g.type === "text" ? f.y + p : f.y + p + (g.shape === "tri" ? f.h * .45 : 0) + Math.max(0, (f.h * (g.shape === "tri" ? .55 : 1) - 2 * p - L.h) / 2);
  Object.assign(edit.el.style, { whiteSpace: g.type !== "text" || g.wrap ? "pre-wrap" : "pre", left: px(f.x + p - 4 - room * side, k), top: px(top, k), width: px(f.w - 2 * p + 8 + room, k), height: px(L.h + 6, k), font: G.fontOf(g, 1).replace("1px", (L.size * k).toFixed(2) + "px"), lineHeight: px(L.lh, k), letterSpacing: px((g.ls || 0) * L.size / 100, k), textAlign: { l: "left", r: "right" }[g.align] || "center", padding: `0 ${px(4, k)}` });
  const b = document.querySelector(`#stage .gxf[data-gb="${edit.cid}"]`); if (b) Object.assign(b.style, { left: px(f.x, k), top: px(f.y, k), width: px(f.w, k), height: px(f.h, k) });
  const c = N.findClip(edit.cid)[1], cv = edit.el.parentNode; cv.querySelectorAll(".gh").forEach(x => x.remove()); if (c) cv.insertAdjacentHTML("beforeend", handles(c, v));      // 쓰는 동안에도 점을 끌 수 있게
}
function endEdit() {
  if (!edit) return; const q = edit, c = N.findClip(q.cid)[1]; edit = null; q.el.remove(); S.gx = null; if (!c) return;
  if (JSON.stringify(q.g) !== q.was) { if (!(q.g.text || "").trim() && q.g.type === "text") { N.toast("텍스트가 비어 있어 전의 글로 두었습니다. 지우려면 고른 뒤 Delete를 누르세요"); N.renderStageNow(); N.renderInspector(); return; } commit(c, q.g); } else N.renderStageNow();
}

// 효과가 든 이미지: 그 시간의 모습대로 (고른 것은 다 나타난 모습도 옅게)
function imgHtml(c, src, k, sel) {
  const s = G.state(fxHost(c), c, S.stage.t), rest = s.a >= .999 && s.k === 1 && !s.rv && Math.abs(s.dx) + Math.abs(s.dy) < .01, q = s.rv, out = q ? `inset(${q.d === "d" ? (1 - q.p) * 100 : 0}% ${q.d === "l" ? (1 - q.p) * 100 : 0}% ${q.d === "u" ? (1 - q.p) * 100 : 0}% ${q.d === "r" ? (1 - q.p) * 100 : 0}%)` : "none";
  return (sel && !rest ? `<img src="${src}" draggable="false" style="position:absolute;inset:0;opacity:.3">` : "") + `<img src="${src}" draggable="false" style="position:relative;opacity:${s.a};transform:translate(${px(s.dx, k)},${px(s.dy, k)}) scale(${s.k});clip-path:${out}">`;
}

// ── 타임라인 막대 ────────────────────────────────────────
function clipExtra(c, w) {
  const g = fxHost(c); let h = ""; const [a, b] = G.fxLens(g, c.dur), W = N.t2x(G.TPS);
  if (a && g.type !== "route") h += `<span class="gfi" style="width:${a * W}px"></span>`; if (b) h += `<span class="gfo" style="width:${b * W}px"></span>`;
  if (g.type === "route" && w > 24) { const T = G.routeTimes(g, c.src_in, c.dur), ns = G.nodes(g); h += T.map((t, i) => { const p = g.pts[ns[i]], x = N.t2x(t); return x < -1 || x > w + 1 ? `<i class="gst" hidden></i>` : `<i class="gst${p.at != null ? " fix" : ""}${S.gxPt === ns[i] && S.sel.has(c.id) ? " on" : ""}" data-gst="${ns[i]}" data-k="${i}" style="left:${x}px" title="${esc(p.name || (i ? `도착지 ${i}` : "출발점"))} · ${N.tc(c.start + t)}에 ${i ? "닿음" : "출발"}\n끌어서 시간을 바꿉니다 (컷이 바뀌는 자리에 붙습니다)"></i>`; }).join(""); }
  return h;
}
$("scroller").addEventListener("pointerdown", e => {
  const el = e.target.closest(".gst"); if (!el || e.button) return; e.stopPropagation(); e.preventDefault();
  const [tr, c] = N.findClip(el.closest(".clip").dataset.cid); if (!c) return; if (tr.lock) return N.toast("잠긴 트랙입니다"); if (S.playing) api.play(false);
  const i = +el.dataset.gst, k = +el.dataset.k, g0 = clone(gOf(c)), T = G.routeTimes(g0, c.src_in, c.dur), f = N.F(), x0 = e.clientX; let g = null;
  S.sel = new Set([c.id]); S.gxPt = i; S.range = null; S.selSeam = null; N.renderInspector(); document.querySelectorAll(".gst.on").forEach(x => x.classList.remove("on")); el.classList.add("on");
  const go = ev => {
    if (!g && Math.abs(ev.clientX - x0) < 3) return;
    let t = N.snapTo(c.start + T[k] + (ev.clientX - x0) / S.pps * G.TPS, N.snapTargets(new Set()), ev.altKey) - c.start; t = clamp(t, k ? T[k - 1] + f : Math.min(0, T[0]), k < T.length - 1 ? T[k + 1] - f : Math.max(c.dur, T[k]));
    g = clone(g0); G.nodes(g0).forEach((n, j) => { if (j === k) g.pts[n].at = Math.round(t) + c.src_in; }); live(c, g); N.seek(Math.min(c.start + c.dur - f, c.start + t)); $("status").textContent = `${g.pts[i].name || (k ? `도착지 ${k}` : "출발점")} · ${N.tc(c.start + t)}에 ${k ? "닿음" : "출발"} (Alt: 붙지 않기)`;
  };
  const end = () => { removeEventListener("pointermove", go); removeEventListener("pointerup", end); removeEventListener("pointercancel", end); N.hideSnap(); if (g) commit(c, g); else { S.gx = null; N.seek(clamp(c.start + T[k], c.start, c.start + c.dur - f), true); N.renderTimeline(); N.updateStage(); } };
  addEventListener("pointermove", go); addEventListener("pointerup", end); addEventListener("pointercancel", end);
}, true);

// ── 오른쪽 속성 칸 ───────────────────────────────────────
const row = (k, h) => `<label class="grow"><span>${k}</span>${h}</label>`;
const val = (g, p) => p.split(".").reduce((o, k) => o == null ? o : o[k], g);
function setv(g, p, v) { const ks = p.split("."), last = ks.pop(); let o = g; for (const k of ks) o = o[k] = o[k] || {}; if (v === undefined) delete o[last]; else o[last] = v; }
const rngOf = g => (p, d, a, b, st = 1, u = "") => { const v = val(g, p) ?? d; return `<span class="grng"><input type="range" data-gk="${p}" data-n="1" min="${a}" max="${b}" step="${st}" value="${v}"><input type="number" data-gk="${p}" data-n="1" min="${a}" max="${b}" step="${st}" value="${v}"><em>${u}</em></span>`; };
const selOf = g => (p, d, o, extra = "") => `<select data-gk="${p}" ${extra}>${Object.entries(o).map(([v, n]) => `<option value="${v}"${String(val(g, p) ?? d) === v ? " selected" : ""}>${n}</option>`).join("")}</select>`;
function fxHtml(g) {                                        // '효과' 부분 (그래픽과 이미지가 함께 쓴다)
  const T = g.type, k = scale(), R = v => Math.round(v * k), rng = rngOf(g), sel = selOf(g), fx = g.fx || {}, four = ["fade", "type", "reveal", "slide", "grow"];
  const grp = (s, t, ks) => { const x = fx[s]; return row(t, `<select data-gfx="${s}"><option value="">없음</option>${ks.filter(q => fxOk(q, g)).map(q => `<option value="${q}"${x && x.k === q ? " selected" : ""}>${FX[q]}</option>`).join("")}</select>`) + (x && s !== "loop" ? row("　길이", rng(`fx.${s}.d`, .5, .1, 5, .1, "초")) + (x.k === "slide" || x.k === "reveal" ? row("　방향", sel(`fx.${s}.dir`, "l", Object.fromEntries(Object.entries(DIRS).filter(([q]) => T !== "arrow" || x.k === "slide" || "lr".includes(q)).map(([q, n]) => [q, n + (x.k === "slide" && s === "out" ? "으로" : "에서")])))) : "") + (x.k === "slide" ? row("　거리", rng(`fx.${s}.dist`, 120, 10, N.canvasSize()[0])) : "") : x ? row("　세기", rng("fx.loop.amp", 8, 1, R(120))) + row("　한 바퀴", rng("fx.loop.sec", 5, 1, 20, .5, "초")) : ""); };
  return `<h4>효과</h4>` + grp("in", "나타날 때", four) + grp("loop", "떠 있는 동안", ["drift"]) + grp("out", "사라질 때", four);
}
const imgPanel = c => isImg(c) ? `<div id="gxIns" data-cid="${c.id}">${fxHtml(fxHost(c))}<div class="note">'효과' 탭에서 끌어다 놓아도 됩니다.</div></div>` : "";
// 글을 쓰는 동안 오른쪽 칸을 새로 그리면 한글 조합이 끊기고 입력 칸이 사라진다 → 다 쓴 뒤로 미룬다 (중간본 63)
function typing(c) { const q = document.activeElement, box = q && q.closest && q.closest("#gxIns"); return !!box && box.dataset.cid === c.id && q.dataset.gk !== undefined && (q.tagName === "TEXTAREA" || (q.tagName === "INPUT" && q.type === "text")); }
$("insBody").addEventListener("focusout", () => setTimeout(() => { if (later) { later = false; N.renderInspector(); } }, 0));
function inspector(c, tr) {
  if (typing(c)) { later = true; return; } later = false;
  const g = gOf(c), T = g.type, k = scale(), line = T === "arrow" || T === "route";
  const rng = rngOf(g), sel = selOf(g), col = (p, d) => `<input type="color" data-gk="${p}" value="${val(g, p) || d}">`;
  const tog = (p, v, n, tip, on) => `<button class="gtog${on ? " on" : ""}" data-gt="${p}" data-v="${v}" title="${tip}">${n}</button>`, R = v => Math.round(v * k);
  let h = "";
  if (!line) h += `<textarea data-gk="text" rows="3" spellcheck="false" placeholder="${T === "text" ? "글" : "도형 안에 넣을 글 (비워 두어도 됩니다)"}">${esc(g.text || "")}</textarea>`;
  if (T === "route") {
    const ns = G.nodes(g), at = G.routeTimes(g, c.src_in, c.dur);
    h += `<h4>도착지</h4><div class="gst0">${ns.map((i, j) => `<div class="gsr${S.gxPt === i ? " on" : ""}"><b>${j ? j : "출발"}</b><input data-gk="pts.${i}.name" value="${esc(g.pts[i].name || "")}" placeholder="이름 (비우면 점만)" maxlength="40"><span class="mono" title="${j ? "닿는 시간" : "떠나는 시간"}">${(at[j] / G.TPS).toFixed(1)}초</span>${g.pts[i].at != null ? `<button class="mini" data-gauto="${i}" title="닿는 시간을 저절로 정하기">↺</button>` : "<i></i>"}</div>`).join("")}</div>
      <div class="note">막대 위의 동그란 표시를 끌면 닿는 시간이 바뀝니다. 선을 누르면 꺾는 점이 더해지고, 끝의 ＋를 누르면 다음 도착지가 이어집니다.</div>`;
    h += row("머무는 시간", rng("hold", .5, 0, 5, .1, "초")) + row("그려지기", sel("anim", "true", { true: "출발점부터 그려짐", false: "처음부터 다 보임" }, 'data-b="1"'));
  }
  if (!line) {
    const fl = fonts || [], miss = g.font && g.font !== "NFC Sans" && fl.length && !fl.includes(g.font);
    h += `<h4>텍스트</h4>` + row("글꼴", `<select data-gk="font"><option value="NFC Sans"${!g.font || g.font === "NFC Sans" ? " selected" : ""}>기본 (프리텐다드)</option>${miss ? `<option selected value="${esc(g.font)}">${esc(g.font)} (없음)</option>` : ""}${fl.map(f => `<option value="${esc(f)}"${f === g.font ? " selected" : ""}>${esc(f)}</option>`).join("")}</select>`)
      + (miss ? '<div class="note">이 컴퓨터에 없는 글꼴이라 기본 글꼴로 보입니다.</div>' : "") + row("크기", rng("size", 50, R(12), R(400)))
      + row("모양", `<span class="gtg">${tog("b", g.b ? 0 : 1, "<b>가</b>", "굵게", g.b)}${tog("it", g.it ? 0 : 1, "<i>가</i>", "기울임", g.it)}<u></u>${tog("align", "l", "왼", "왼쪽 맞춤", g.align === "l")}${tog("align", "c", "중", "가운데 맞춤", !g.align || g.align === "c")}${tog("align", "r", "오", "오른쪽 맞춤", g.align === "r")}</span>${col("color", "#ffffff")}`)
      + row("줄 간격", rng("lh", 1.25, .8, 2.5, .05)) + row("글자 간격", rng("ls", 0, -10, 60)) + row("외곽선", rng("ow", 0, 0, R(24)) + col("oc", "#000000"));
    h += `<h4>${T === "text" ? "뒤에 까는 상자" : "도형"}</h4>` + (T === "text" ? "" : row("모양", sel("shape", "round", { rect: "네모", round: "둥근 네모", ellipse: "동그라미", tri: "세모" })))
      + row("칠", `<input type="checkbox" data-gbg="1"${g.bg ? " checked" : ""}>${col("bg", "#101318")}${g.bg ? rng("bgA", 100, 0, 100, 1, "%") : ""}`) + row("테두리", rng("bw", 0, 0, R(40)) + col("bc", "#ffffff")) + (T === "text" || g.shape === "round" ? row("둥글기", rng("r", 18, 0, R(200))) : "") + row("안쪽 여백", rng("pad", 20, 0, R(200)));
  } else {
    h += `<h4>선</h4>` + row("색", col("color", RED)) + row("굵기", rng("w", 8, 1, R(60))) + row("선 모양", sel("dash", "", { "": "실선", dash: "끊어진 선", dot: "점선" }))
      + row(T === "arrow" ? "끝 모양" : "그려지는 끝", sel("head", T === "arrow" ? "end" : "dot", T === "arrow" ? { end: "화살촉", both: "양쪽 화살촉", none: "없음" } : { dot: "점이 따라감", arrow: "화살촉이 따라감", none: "없음" })) + (T === "arrow" || g.head === "arrow" ? row("화살촉 크기", rng("hs", 14, 0, R(80))) : "")
      + (g.pts.length > 2 ? row("꺾이는 곳", sel("curve", "true", { true: "부드럽게", false: "곧게" }, 'data-b="1"')) : "") + row("테두리", rng("ow", 0, 0, R(16)) + col("oc", "#000000"));
    if (T === "route") h += `<h4>도착지 점과 이름</h4>` + row("점 크기", rng("dr", 11, 0, R(60))) + row("점 안쪽 색", col("dc", "#ffffff")) + row("점 나타나기", sel("pop", "pop", { pop: "톡 튀어나오기", fade: "서서히", none: "바로" }))
      + row("이름 글꼴", `<select data-gk="font"><option value="NFC Sans">기본 (프리텐다드)</option>${(fonts || []).map(f => `<option value="${esc(f)}"${f === g.font ? " selected" : ""}>${esc(f)}</option>`).join("")}</select>`) + row("이름 크기", rng("ns", 34, R(10), R(160)) + col("nc", "#ffffff")) + row("이름 자리", sel("side", "r", { r: "점 오른쪽", l: "점 왼쪽", u: "점 위", d: "점 아래" }));
  }
  h += row("그림자", rng("sh", 0, 0, 100)) + row("불투명도", rng("op", 100, 0, 100, 1, "%"));
  h += fxHtml(g);
  h += `<h4>클립</h4><div class="prop"><span class="k">위치</span><span class="v mono">${N.tc(c.start)} ~ ${N.tc(c.start + c.dur)}</span><span class="k">길이</span><span class="v">${N.secsText(c.dur)}</span></div>
    <div class="btnCol"><button data-gact="keep">'내 모양'에 저장</button><button data-cmd="split"><kbd>S</kbd>재생 위치에서 나누기</button><button data-gact="del"><kbd>Del</kbd>지우기</button></div>`;
  $("insTitle").textContent = TYPE[T]; $("insBody").innerHTML = `<div id="gxIns" data-cid="${c.id}">${h}</div>`;
  if (focusKey) { const q = document.querySelector(`#gxIns [data-gk="${focusKey.p}"][type="${focusKey.t}"]`); if (q) q.focus({ preventScroll: true }); }
  if (!fonts) { fonts = []; api.fonts().then(r => { fonts = (r && r.fonts) || []; const x = selG(); if (x) N.renderInspector(); }); }
}
function read(t) { let v = t.dataset.n ? +t.value : t.value; if (t.dataset.n && !Number.isFinite(v)) return null; if (t.dataset.n) v = clamp(v, +t.min, +t.max); if (t.dataset.b) v = v === "true"; return v; }
function edited(t, end) {
  const c = selFx(); if (!c || !t.closest("#gxIns")) return; const pic = !isG(c), g = clone(fxHost(c));
  if (t.dataset.gbg) { if (t.checked) g.bg = t.parentNode.querySelector('[data-gk="bg"]').value; else delete g.bg; }
  else if (t.dataset.gfx) { const s = t.dataset.gfx, v = t.value; g.fx = { ...(g.fx || {}) }; if (!v) delete g.fx[s]; else g.fx[s] = v === "drift" ? effect({}, v, g).loop : one(v, g); }
  else if (t.dataset.gk) {
    const v = read(t), p = t.dataset.gk; if (v === null) return; if (p === "text" && end && !String(v).trim() && g.type === "text") { N.toast("글이 비어 있어 전의 글로 두었습니다"); return N.renderInspector(); }
    setv(g, p, p.endsWith(".name") && !String(v).trim() ? undefined : v); if (p === "bg" && !val(gOf(c), "bg") && !end) return;
    if (t.dataset.n) for (const q of document.querySelectorAll(`#gxIns [data-gk="${p}"]`)) if (q !== t) q.value = v;
  } else return;
  if (pic) { if (end) return JSON.stringify(g.fx) === JSON.stringify((c.data || {}).ani || {}) ? (S.ani = null) : setAni(c, g.fx); S.ani = { cid: c.id, fx: g.fx }; if (S.stage) N.renderStageNow(); return; }
  if (end) { S.gx = null; if (JSON.stringify(g) === JSON.stringify((c.data || {}).gfx)) return; (g.font ? G.ready(g) : Promise.resolve()).then(() => commit(c, g)); } else live(c, G.refit(g));
}
$("insBody").addEventListener("input", e => { if (e.target.closest("#gxIns") && e.target.tagName !== "SELECT" && e.target.type !== "checkbox") { clearTimeout(edited.t); if (e.target.type === "color" || e.target.type === "range" || e.target.tagName === "TEXTAREA" || e.target.type === "number" || e.target.type === "text") edited(e.target, false); } });
$("insBody").addEventListener("change", e => { if (e.target.closest("#gxIns")) edited(e.target, true); });
$("insBody").addEventListener("focusin", e => { focusKey = e.target.closest("#gxIns") && e.target.dataset.gk && e.target.tagName === "INPUT" && e.target.type !== "color" ? { p: e.target.dataset.gk, t: e.target.type } : null; const m = /^pts\.(\d+)\./.exec(e.target.dataset.gk || ""); if (m && S.gxPt !== +m[1]) { S.gxPt = +m[1]; if (S.stage) N.renderStageNow(); } });
$("insBody").addEventListener("click", e => {
  const c = selG(); if (!c || !e.target.closest("#gxIns")) return; const t = e.target.closest("[data-gt]"), a = e.target.closest("[data-gact]"), u = e.target.closest("[data-gauto]");
  if (t) { const g = clone(gOf(c)), v = t.dataset.v; setv(g, t.dataset.gt, v === "0" || v === "1" ? +v : v); return commit(c, g); }
  if (u) { const g = clone(gOf(c)); delete g.pts[+u.dataset.gauto].at; return commit(c, g); }
  if (a) { if (a.dataset.gact === "keep") keep(c); else { S.gxPt = null; S.focus = "timeline"; N.CMD.delete(); } }
});

// ── 그림 만들기 (재생과 내보내기에 쓸 것). 파이썬이 부탁한 것을 차례로 그려 보낸다 ──
let running = false, again = false;
async function pump() {
  if (running) { again = true; return; } running = true;
  try {
    do {
      again = false; const r = await api.gfx_jobs(); if (!r || !r.ok || !r.jobs.length) break;
      for (const j of r.jobs) {
        try { await G.raster(j, (f, order = null, box = null, done = true) => api.gfx_put(j.key, f, order, box, null, done)); } catch (err) { await api.gfx_put(j.key, [], null, null, String(err && err.stack || err)); }
        if (again) break;
      }
      again = true;
    } while (again);
  } finally { running = false; }
}
setTimeout(pump, 3000);                                     // 알림을 놓쳤을 때
api.gfx_presets().then(r => { mine = (r && r.items) || []; if (S.ptab === "gfx") renderPane(); }).catch(() => {});
return { isG, gOf, stageHtml, handles, paint, down, move, up, editing: () => !!edit, endEdit, clipExtra, inspector, menu, dropPoint, renderPane, pump, imgPanel, imgHtml, add, addFx, startEdit, place, commit, selG, PRE, FX };
};
