/* NO FRAME CAT 편집 화면 (C안).
   파이썬(Api)과 이야기하는 부분, 그리기, 마우스·키보드 조작으로 나뉜다.
   편집은 전부 api.do()로 보내고, 돌아온 상태로 다시 그린다. 끌기 도중에만 화면이 먼저 움직인다. */
(() => {
"use strict";
const $ = id => document.getElementById(id);
const DEV = location.search.includes("dev");

// ── 파이썬 연결 ───────────────────────────────────────────
async function call(name, args) {
  if (DEV) {
    const r = await fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) });
    return r.json();
  }
  return window.pywebview.api[name](...args);
}
const api = new Proxy({}, { get: (_, name) => (...args) => call(name, args) });

// ── 상태 ─────────────────────────────────────────────────
const S = {
  v: null, settings: {}, keys: {}, thumbs: {}, mediaRev: -1, recover: [],
  sel: new Set(), range: null, pos: 0, playing: false,
  pps: 60, snap: true, drag: null, busy: 0, modal: false, scrub: false,
  poolSel: new Set(), poolAt: null, waves: {}, jobsBusy: false, cat: null, focus: "timeline", selSeam: null, trDrag: null, ptab: "media", nfcSel: null, nfcD: null, colorRef: null,
  vz: { p: "fit", px: 0, py: 0 }, compPending: [], stage: null, stageFrame: "", stageFrameT: null, imgs: {}, dropView: false, mediaDrag: null, hdrag: null,
};
const LANE_H = { video: 64, audio: 60, text: 40 };
const SNAP_PX = 8;

const TPS = () => S.v.tps;
const F = () => S.v.frame;
const t2x = t => t / TPS() * S.pps;
const x2t = x => Math.round(x / S.pps * TPS());
const fsnap = t => Math.round(t / F()) * F();
function base() { return Math.round(S.v.fps[0] / S.v.fps[1]); }
function tc(t) {
  const n = Math.max(0, Math.floor(t / F() + 1e-6)), b = base();
  const ff = n % b, s = Math.floor(n / b);
  const p = x => String(x).padStart(2, "0");
  return `${p(Math.floor(s / 3600))}:${p(Math.floor(s / 60) % 60)}:${p(s % 60)}:${p(ff)}`;
}
function secsText(t) { const s = t / TPS(); return s < 60 ? `${s.toFixed(1)}초` : `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초`; }
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function allClips() { const out = []; for (const tr of S.v.tracks) for (const c of tr.clips) out.push([tr, c]); return out; }
function findClip(id) { for (const tr of S.v.tracks) for (const c of tr.clips) if (c.id === id) return [tr, c]; return [null, null]; }
const GFX_MEDIA = { id: "gfx", kind: "image", name: "그래픽", size: null, dur: 4 * 3600 * 705600000 };      // 글자·도형·이동 경로가 함께 쓰는 파일 없는 소재 (중간본 62)
let GX = null;                                          // 그래픽 화면 (gfxui.js). 이 파일 끝에서 만든다
function mediaOf(id) { return id === "gfx" ? GFX_MEDIA : S.v.media.find(m => m.id === id); }
function partners(ids) {
  const links = new Set(); const out = new Set(ids);
  for (const [, c] of allClips()) if (ids.has(c.id) && c.link) links.add(c.link);
  for (const [, c] of allClips()) if (c.link && links.has(c.link)) out.add(c.id);
  return out;
}
function hasClips() { return S.v && S.v.tracks.some(t => t.clips.length); }

// ── 결과 반영 ─────────────────────────────────────────────
function apply(r, opts = {}) {
  if (!r) return r;
  if (!r.ok) { toast(r.error || "할 수 없는 동작입니다", { err: true }); return r; }
  if (r.settings) { S.settings = r.settings; laneHeights(); }
  if (r.keys) S.keys = r.keys;
  if (r.recover) S.recover = r.recover;
  if (r.engine) S.engine = r.engine;
  if (r.view && !(S.v && r.view.seq < S.v.seq)) {
    S.v = r.view;
    const ids = new Set(allClips().map(([, c]) => c.id));
    for (const id of [...S.sel]) if (!ids.has(id)) S.sel.delete(id);
    if (S.range && S.range.t0 >= S.v.end) S.range = null;
    S.pos = Math.min(S.pos, S.v.end);
    if (S.v.media_rev !== S.mediaRev) loadThumbs();
    render();
  }
  if (r.report) toast(r.report, { undo: true });
  else if (r.did && !opts.quiet) status(r.did);
  if (r.errors && r.errors.length) toast(r.errors.join(" · "), { err: true });
  return r;
}
async function busy(fn) {
  S.busy++; setLogo();
  try { return await fn(); } finally { S.busy--; setLogo(); }
}
function setLogo() { if (S.cat) S.cat.setBusy(!!(S.busy || S.jobsBusy)); }
function mountLogo() {
  if (S.cat || !window.NoCatIcon) return;
  S.cat = window.NoCatIcon.mount($("logo"), { theme: "dark", color: S.settings.logo || "red" });
}
async function loadThumbs() {
  const want = S.v.media_rev;
  S.mediaRev = want;
  const r = await api.thumbs();
  if (r && r.ok) { S.thumbs = r.thumbs; renderPool(); renderTimeline(); }
}
const doOp = (op, kw = {}) => api.do(op, kw).then(apply);

// ── 그리기 ───────────────────────────────────────────────
function render() {
  renderTop(); renderPool(); renderTimeline(); renderInspector(); renderWelcome(); renderStatus(); renderCmp(); diagSync(); renderTrim(); sendLayout();
}

function renderTop() {
  const v = S.v;
  $("projName").textContent = v.name || "새 프로젝트";
  $("projName").title = v.path || "아직 저장하지 않았습니다";
  $("dirty").hidden = !v.dirty;
  document.title = (v.dirty ? "● " : "") + (v.name || "새 프로젝트") + ` — NO FRAME CAT 중간본 ${v.build}`;
  $("buildNo").textContent = `중간본 ${v.build}`;
  $("bUndo").disabled = !v.undo; $("bUndo").title = v.undo ? `되돌리기: ${v.undo} (Ctrl+Z)` : "되돌릴 것이 없습니다";
  $("bRedo").disabled = !v.redo; $("bRedo").title = v.redo ? `다시 하기: ${v.redo} (Ctrl+Y)` : "다시 할 것이 없습니다";
  $("tcEnd").textContent = "/ " + tc(v.end);
  const cmp = !!S.settings.compare;
  $("bCompare").setAttribute("aria-pressed", String(cmp)); $("bCompare").innerHTML = ICON("compare") + "비교";
  $("bCompare").title = cmp ? "비교 화면 켜짐 — 누르면 끔" : "원본과 수정 예시를 나란히 보기";
  $("viewers").classList.toggle("cmp", cmp); $("vwR").hidden = !cmp;
  document.documentElement.dataset.theme = "dark";      // 화면은 짙은 흑연색 하나 (밝은 화면은 없앰)
  const pend = v.seam_pending || 0, amb = v.seam_amb || 0;
  $("bSeamTable").hidden = !(v.seam_total || 0);
  $("bSeamTable").innerHTML = ICON("seam") + (pend ? `컷 체크리스트 <b class="cnt">${pend}</b>` : "컷 체크리스트") + (v.cl_open ? '<i class="cldot" title="창이 열려 있습니다"></i>' : "");
  $("bSeamTable").classList.toggle("on", !!v.cl_open);
  $("bSeamTable").title = v.cl_open ? "컷 체크리스트 창 닫기" : "컷 체크리스트 창 열기";
  $("bSeamTable").classList.toggle("warnbtn", !!pend);
  $("seamBanner").hidden = !pend;
  $("sbText").innerHTML = v.seam_wait
    ? `<b>컷 연결 ${pend}곳 판단이 끝났고, 정지 구간을 찾는 중입니다.</b> 끝나면 컷 체크리스트가 열립니다.`
    : v.seam_ready
    ? `<b>컷 연결 ${pend}곳 판단이 끝났습니다</b>${amb ? ` · <span class="ambTxt">❓ 애매한 곳 ${amb}곳</span>` : ""} — 작업 전에 컷 체크리스트에서 확인해 주세요. 확인하기 전에는 아무것도 자르거나 바꾸지 않습니다.`
    : `<b>컷 연결 ${pend}곳을 살펴보는 중…</b> 끝나면 컷 체크리스트가 열립니다.`;
  $("sbOpen").disabled = !v.seam_ready;
  if (S.cat) S.cat.setColor(S.settings.logo || "red");
  renderPlayhead();
}

function renderPool() {
  const list = $("poolList"), media = S.v.media;
  for (const id of S.poolSel) if (!mediaOf(id)) S.poolSel.delete(id);
  $("poolCount").textContent = media.length;
  $("poolEmpty").hidden = media.length > 0 || S.ptab !== "media";
  list.innerHTML = media.map(m => {
    const th = S.thumbs[m.id];
    const img = m.kind === "image";
    const fps = img ? `이미지 ${m.size ? m.size.join("×") : ""}` : m.fps ? `${Math.round(m.fps[0] / m.fps[1] * 100) / 100}fps${m.conform_short ? ` (${m.conform_short})` : ""}` : "소리";
    const big = !img && m.size && m.size[1] >= 2000 ? "4K · " : "";
    return `<div class="mitem${S.poolSel.has(m.id) ? " on" : ""}" draggable="true" data-mid="${m.id}" title="${esc(m.path)}\n${big}${fps}${img ? " · 처음 5초로 들어가고, 끝을 끌어 길이를 바꿉니다" : ` · ${secsText(m.dur)}`}\n${m.kind === "audio" ? "끌어다 놓기: 소리가 나길 원하는 무비 위에 (무비는 밀리지 않고, 겹치면 위로 쌓임) · 두 번 누르기·N: 재생 위치에 얹기" : `누르면 고르기 (Ctrl·Shift·빈 곳 끌기: 여러 개, N: 재생 위치에 갈라 끼우기) · 두 번 누르면 타임라인 끝에 붙이기\n끌어다 놓기: 가까운 경계에 · Ctrl을 누른 채 놓으면 그 자리에서 갈라 끼우기`}">
      <div class="th" style="${th ? `background-image:url('${th}')` : ""}">${m.missing ? '<span class="warn">파일 없음</span>' : ""}<span class="badge">${img ? "이미지" : big + tc(m.dur)}</span>
      <button class="x" data-del="${m.id}" title="미디어 목록에서 지우기 (Delete)">✕</button></div>
      <div class="nm">${esc(m.name)}</div></div>`;
  }).join("");
}

function trackOrder() { return [...S.v.tracks].reverse(); }   // 목록 뒤쪽이 위 (캠타시아처럼 아래에서부터 쌓임)
// 맨 아래에 붙어 있는 기본 영상·소리 트랙 (옮길 수 없음)
function basePair() {
  const v = S.v.tracks.find(t => t.kind === "video"), a = S.v.tracks.find(t => t.kind === "audio");
  return [v, a].filter(Boolean).map(t => t.id);
}
// 트랙 묶음을 타임라인 아래쪽에 붙인다 (위로 쌓여 감)
function alignLanes() {
  const sc = $("scroller"), lanes = $("lanes");
  lanes.style.marginTop = "0px";
  const gap = Math.max(0, sc.clientHeight - 32 - lanes.offsetHeight);
  lanes.style.marginTop = gap + "px";
  $("headList").style.paddingTop = gap + "px";
  $("headList").style.paddingBottom = (sc.offsetHeight - sc.clientHeight) + "px";
  const H = sc.scrollHeight - sc.clientHeight;              // 위로 층이 쌓여도 보던 아래쪽(무비)이 화면에서 밀려나지 않게 (중간본 61-1)
  if (H !== S.tlH) { S.tlH = H; sc.scrollTop = Math.max(0, H - (S.tlBot || 0)); }
  $("headList").scrollTop = sc.scrollTop;
}
new ResizeObserver(() => alignLanes()).observe($("scroller"));

// 자석: 켜면 그 트랙은 늘 빈틈 없이 붙어 있고, 클립을 끌면 순서만 바뀐다
function magnetBtn(tr) {
  const own = tr.kind === "audio" && tr.clips.some(c => c.link && S.v.tracks.some(t => t.kind === "video" && t.clips.some(x => x.link === c.link)));
  const tip = own ? "이 트랙의 소리는 영상과 짝이라 영상 트랙의 자석을 따라갑니다" : tr.magnet ? "자석 켜짐 — 빈틈 없이 붙고, 끌면 순서만 바뀝니다 (누르면 끔)" : "자석 — 켜면 빈틈을 없애고, 끌면 순서만 바뀝니다";
  return `<button data-tact="magnet" class="mag${tr.magnet && !own ? " on" : ""}"${own ? " disabled" : ""} title="${tip}">🧲</button>`;
}
function renderTimeline() {
  if (!S.v) return;
  const order = trackOrder(), sc = $("scroller");
  const width = Math.max(t2x(S.v.end) + Math.max(600, sc.clientWidth * 0.5), sc.clientWidth);
  $("content").style.width = width + "px";
  $("tlEmpty").hidden = hasClips();
  // 트랙 머리
  $("headList").innerHTML = order.map(tr => {
    const eye = tr.kind === "audio" ? (tr.mute ? "🔇" : "🔊") : (tr.hide ? "◌" : "◉");
    const eyeOn = tr.kind === "audio" ? tr.mute : tr.hide;
    const pin = basePair().includes(tr.id);
    return `<div class="thead${pin ? " pin" : ""}" style="height:${LANE_H[tr.kind]}px" data-tid="${tr.id}" title="${pin ? "기본 영상·소리 트랙 (맨 아래에 붙어 있습니다)" : "끌어서 위아래 순서 바꾸기 (위 트랙이 화면에서 앞에 보입니다)"}">
      <span class="tn" title="${esc(tr.name)}">${esc(tr.name)}</span>
      <button data-tact="${tr.kind === "audio" ? "mute" : "hide"}" class="${eyeOn ? "on" : ""}" title="${tr.kind === "audio" ? "소리 끄기" : "화면에서 숨기기"}">${eye}</button>
      ${magnetBtn(tr)}
      <button data-tact="lock" class="${tr.lock ? "on" : ""}" title="잠그기 (잠근 트랙은 편집해도 바뀌지 않습니다)">${tr.lock ? "🔒" : "🔓"}</button>
      <button data-tact="remove" class="del" title="트랙 지우기">✕</button>${tr.kind === "audio" ? '<i class="hz" title="위아래로 끌어 소리 트랙 높이 바꾸기"></i>' : ""}</div>`;
  }).join("");
  // 트랙
  const sel = S.sel, part = partners(sel);
  const segOf = new Set(S.v.seams.filter(x => !TR_NAMES[x.kind]).map(s => s.right));
  $("lanes").innerHTML = order.map(tr => {
    const clips = tr.clips.map(c => clipHtml(tr, c, sel.has(c.id), !sel.has(c.id) && part.has(c.id), segOf.has(c.id))).join("");
    const bands = tr.kind === "video" ? S.v.seams.filter(x => TR_NAMES[x.kind] && trackOfSeam(x) === tr.id).map(bandHtml).join("")
      : tr.kind === "audio" ? S.v.seams.filter(x => x.kind === "xfade" && x.p && x.p.len && trackOfSeam(x) === tr.id).map(xfBandHtml).join("") : "";
    const nfc = tr.id === basePair()[0] ? (S.v.seam_badges || []).map(nfcHtml).join("") : "";
    const gen = tr.kind === "video" ? genRows().filter(r => !r.gone && tr.clips.some(c => c.id === r.clip)).map(r => `<i class="gdM lv${r.severity}${S.gd && S.gd.on === r.id ? " on" : ""}" data-gdgo="${esc(r.id)}" style="left:${t2x(r.t0)}px;width:${Math.max(9, t2x(r.t1 - r.t0))}px" title="생성 결함: ${esc(r.what)}"></i>`).join("") : "";
    return `<div class="lane ${tr.lock ? "locked" : ""}" style="height:${LANE_H[tr.kind]}px" data-tid="${tr.id}" data-kind="${tr.kind}">${clips}${bands}${nfc}${gen}</div>`;
  }).join("");
  renderRuler(); renderRange(); renderPlayhead(); drawWaves(); alignLanes();
  updateStage();
  const d = S.drag; if (d && d.type === "move" && d.float) { markGhost(moving(d)); if (d.pv) showDrop(d); }      // 끄는 동안 뒤 작업이 끝나 다시 그려져도 그대로
  if (S.sndSpot) soundGhost(...S.sndSpot);
}

function colorFxHtml(c) {
  const fx = (c.fx || []).filter(x => x.on);
  const g = fx.find(x => x.kind === "grade"), cm = fx.find(x => x.kind === "color_match");
  let h = g ? `<div class="note">앞 영상에 맞춘 <b>컷 연결 색감 맞춤</b>이 이 클립 전체에 걸려 있습니다. 컷 연결 표시를 눌러 바꿀 수 있습니다.</div>` : "";
  if (cm) {
    setTimeout(() => autoRef(c), 0);
    const inf = cm.p.info || {}, shp = inf.sharp || null;
    const pct = v => Math.round((v ?? 1) * 100);
    const de = inf.de_before != null ? `${inf.de_before} → ${inf.de_after}` : "";
    const sharpTxt = shp ? ((shp.gain || 0) > 0.05
      ? `${shp.by === "얼굴" ? "얼굴" : "인물"}이 기준 컷보다 ${1 + shp.gain < 1.3 ? "조금 더" : 1 + shp.gain < 1.8 ? "꽤" : "많이"} 흐려 기준 컷만큼 또렷하게 (약 ${(1 + shp.gain).toFixed(1)}배)`
      : "선명도 차이 거의 없음") : "";
    h += `<h4>${cm.id === "seammatch" ? "컷 체크리스트 색감·선명도 맞춤" : "색감만 맞추기"}</h4><div class="prop"><span class="k">기준</span><span class="v">${esc(cm.p.ref || "")}</span>
    ${inf.method ? `<span class="k">방식</span><span class="v">${esc(inf.method)}${de ? ` · 색 차이 ${de}` : ""}</span>` : ""}
    <span class="k">색감</span><span class="v"><input type="range" min="0" max="100" step="5" value="${pct(cm.p.strength)}" data-cmstr="${c.id}" style="width:120px"${inf.use === "none" ? " disabled" : ""}> <span id="cmv">${pct(cm.p.strength)}%</span></span>
    ${shp ? `<span class="k">선명도</span><span class="v"><input type="range" min="0" max="100" step="5" value="${pct(cm.p.sharp)}" data-cmshp="${c.id}" style="width:120px"${(shp.gain || 0) > 0.05 ? "" : " disabled"}> <span id="cmsv">${pct(cm.p.sharp)}%</span>
      <div class="dim" style="margin-top:3px">${esc(sharpTxt)}</div></span>` : ""}</div>
    <div class="btnCol"><button data-cmba="1" class="${cmpIs("ba") ? "on" : ""}" title="비교를 켜고 왼쪽 화면에 맞추기 전(처리 전) 모습을, 오른쪽 화면에 지금 편집을 같이 재생합니다">${cmpIs("ba") ? "비교 화면 끄기" : "맞추기 전과 비교 (비교 화면)"}</button>
      <button data-cmoff="${c.id}">색감 맞춤 지우기</button></div>`;
  }
  return h;
}
document.addEventListener("click", e => {
  if (e.target.closest("[data-cmba]")) return cmpToggleBa();
  if (!e.target.closest("[data-sndbp]")) return;
  api.set_bypass(!S.v.bypass).then(r => { apply(r); status(S.v.bypass ? "손질 전 소리입니다 (소리 손질·컷 연결 처리·색감 맞춤 꺼짐)" : "손질한 소리로 돌아왔습니다"); });
});
document.addEventListener("input", e => {
  const el = e.target.closest("[data-cmstr]"); if (el) $("cmv").textContent = el.value + "%";
  const es = e.target.closest("[data-cmshp]"); if (es) $("cmsv").textContent = es.value + "%";
});
document.addEventListener("change", e => {
  const el = e.target.closest("[data-cmstr],[data-cmshp]"); if (!el) return;
  const id = el.dataset.cmstr || el.dataset.cmshp, key = el.dataset.cmstr ? "strength" : "sharp";
  const [, c] = findClip(id); const cm = c && (c.fx || []).find(x => x.kind === "color_match"); if (!cm) return;
  doOp("set_fx", { clip_id: c.id, fx: Object.assign({}, cm, { p: Object.assign({}, cm.p, { [key]: el.value / 100 }) }) });
});

// ── 컷 연결 처리 (서로 다른 영상이 맞닿은 자리) ──────────────
const NFC_ICON = { busy: "…", done: "✓", stale: "!", none: "+", error: "!", off: "–" };
function nfcHtml(b) {
  const on = S.nfcSel && S.nfcSel.left === b.left && S.nfcSel.right === b.right;
  const zone = b.state === "done" && (b.pre || b.post)
    ? `<div class="nfcz" style="left:${t2x(b.t - b.pre)}px;width:${Math.max(2, t2x(b.pre + b.post))}px"></div>` : "";
  const tip = b.state === "done" ? `컷 연결 처리: ${b.label}` : b.state === "stale" ? "가장자리를 손으로 옮겨 컷 연결 처리가 풀렸습니다"
    : b.state === "busy" ? `컷 연결 ${b.label}` : b.state === "error" ? `분석하지 못했습니다: ${b.error || ""}` : b.label;
  const st = b.still && (b.still.a || b.still.b) ? [b.still.a ? `앞 영상 끝 정지 ${b.still.a}초` : "", b.still.b ? `뒤 영상 시작 정지 ${b.still.b}초` : ""].filter(Boolean).join(" · ") : "";
  if (b.pend) return `<div class="nfcb none pend${b.amb ? " amb" : ""}${on ? " sel" : ""}" data-nl="${b.left}" data-nr="${b.right}" data-pend="1"
    style="left:${t2x(b.t)}px" title="확인 전 컷 연결${b.amb ? " (판단이 애매함)" : ""} — 눌러서 컷 체크리스트 열기"><i>${b.amb ? "❓" : "?"}</i><em>확인 전</em></div>`;
  return `${zone}<div class="nfcb ${b.state}${b.ask ? " ask" : ""}${on ? " sel" : ""}${S.v.bypass ? " bypass" : ""}" data-nl="${b.left}" data-nr="${b.right}"
    style="left:${t2x(b.t)}px" title="${esc(tip)}${st ? "\n" + esc(st) + " — 줄일 수 있음" : ""}\n눌러서 방법 보기·바꾸기">${st ? '<b class="stl">⏸</b>' : ""}<i>${b.ask ? "?" : NFC_ICON[b.state] || "?"}</i>${b.state === "done" ? `<em>${b.ask ? "골라 주세요" : esc(b.label)}</em>` : b.state === "busy" ? `<em>${esc(b.label === "분석 중" ? "분석 중" : "준비 중")}</em>` : ""}</div>`;
}
function openNfc(left, right) {
  S.lv = S.gd = null; S.nfcSel = { left, right }; S.nfcD = null; S.sel.clear(); S.range = null; S.selSeam = null; S.focus = "timeline";
  renderTimeline(); renderInspector(); loadNfc();
}
function loadNfc() {
  const k = S.nfcSel; if (!k || k.snd) return;
  api.seam_detail(k.left, k.right).then(r => {
    if (!S.nfcSel || S.nfcSel.left !== k.left || S.nfcSel.right !== k.right) return;
    if (!r.ok) { S.nfcSel = null; renderInspector(); return; }
    S.nfcD = r.seam; renderInspector();
  });
}
const NFC_METHOD = { morph: "모핑", dissolve: "디졸브", cut: "바로 붙이기", overlap: "멈춘 구간 겹치기", hardcut: "하드컷 (색감만)", plain: "그냥 붙이기", shot: "장면이 바뀌는 자리에서 잇기" };
function nfcInspector(body) {
  const d = S.nfcD;
  $("insTitle").textContent = "컷 연결";
  if (!d) { body.innerHTML = `<div class="note">불러오는 중…</div>`; return; }
  const cur = d.current, fr = n => `${n}프레임`;
  let h = `<div class="prop"><span class="k">앞 영상</span><span class="v">${esc(d.names[0])}</span><span class="k">뒤 영상</span><span class="v">${esc(d.names[1])}</span>`;
  if (cur) {
    const cuts = [cur.cut_a ? `앞 끝 ${cur.cut_a > 0 ? fr(cur.cut_a) + " 잘림" : fr(-cur.cut_a) + " 늘림"}` : "", cur.cut_b ? `뒤 앞 ${cur.cut_b > 0 ? fr(cur.cut_b) + " 잘림" : fr(-cur.cut_b) + " 늘림"}` : ""].filter(Boolean).join(" · ") || "자르지 않음";
    const i = cur.info || {};
    const fixes = [cur.fit ? "크기·위치 고정 (" + cur.fit + ")" : "", cur.grade ? "색감" : "", i.align && i.align.applied > 0 ? "위치" : "", i.ramp ? "속도" : "", i.sharp && i.sharp.amount > 0.01 ? "선명도" : ""].filter(Boolean).join(" · ");
    h += `<span class="k">지금</span><span class="v"><b>${esc(NFC_METHOD[cur.method] || cur.method || "")}</b>${cur.live ? "" : ' <span class="warn">(풀림)</span>'}</span>
      <span class="k">자르기</span><span class="v">${cuts}</span>
      ${cur.pre || cur.post ? `<span class="k">처리 구간</span><span class="v">컷 앞 ${secsText(cur.pre)} · 뒤 ${secsText(cur.post)}</span>` : ""}
      <span class="k">맞춘 것</span><span class="v">${fixes || "없음"}</span>
      ${i.ghost_px != null ? `<span class="k">어긋남</span><span class="v">${i.ghost_px}px${i.blend ? ` → ${i.blend === "dissolve" ? "디졸브" : "모핑"}` : ""}</span>` : ""}
      ${i.ramp ? `<span class="k">속도 맞춤</span><span class="v">${i.ramp.side === "in" ? "뒤 영상 앞" : "앞 영상 끝"} ${i.ramp.sec}초</span>` : ""}`;
  }
  h += `</div>`;
  h += `<div class="btnCol"><button data-nfc="trim" title="컷 앞뒤 화면을 나란히 보며 한 프레임씩 다듬습니다 (T)">트림 화면으로 다듬기</button>${cur ? '<button data-nfc="table">컷 체크리스트에서 다시 고르기</button>' : ""}<button data-nfc="order" title="이 사이를 잇는 영상을 새로 만들 때 쓸 첨부 파일과 프롬프트를 준비합니다">연결 컷 생성…</button></div>`;
  h += punchSeamHtml() + sjHtml(d.left || S.nfcSel.left, d.right || S.nfcSel.right);
  if (d.ai) h += `<div class="aisay" data-st="${d.ai.state}">${esc(d.ai.text)}</div>`;
  if (d.ai_can && cur && cur.live && !(d.ai && ["busy", "fix"].includes(d.ai.state))) h += `<div class="btnCol"><button data-nfc="ai" title="지금 이 자리의 처리 화면을 AI가 눈으로 봅니다 (방법은 바꾸지 않음)">AI로 ${d.ai ? "다시 " : ""}검사</button></div>`;
  if (d.fail && !(cur && cur.method && cur.method !== "plain")) h += `<div class="note warn">${esc(d.fail)}</div>`;
  if (cur && !cur.live) h += `<div class="note">클립 가장자리를 손으로 옮겨서 컷 연결 처리 화면을 끄고 그 자리를 그대로 두었습니다 (색감 맞춤은 남아 있습니다).</div>
    <div class="btnCol"><button data-nfc="reanalyze">지금 자리에서 다시 분석해 정리하기</button></div>`;
  if (d.analyzing || d.busy) {
    h += `<div class="note">${d.busy ? "처리 화면을 만드는 중입니다. 다 되면 한 번에 바뀌고, 그때까지는 바꾸기 전 모습으로 재생됩니다."
      : "후보를 찾고 잇는 방법을 시험하는 중입니다… (끝나면 여기에 방법별 순위가 나옵니다)"}</div>`;
    body.innerHTML = h; return;
  }
  if (cur && cur.live) {
    const lb = d.label;
    h += `<h4>컷 연결 느낌 기록</h4><div class="nfcLabel">
      <button class="mini${lb === "good" ? " on" : ""}" data-nfc="label" data-a="good">자연스러움</button>
      <button class="mini${lb === "bad" ? " on" : ""}" data-nfc="label" data-a="bad">어색함</button>
      <span class="mute">${lb ? "기록했습니다" : "재생해 보고 눌러 주세요 — 점수 기준을 맞추는 데 씁니다 (내 PC에만 저장)"}</span></div>`;
  }
  h += stillHtml(d);
  if (d.manual) {
    h += `<div class="note">컷 체크리스트에서 고른 대로 자르지 않고 붙였습니다${cur && cur.method === "hardcut" ? " (색감만 맞춤)" : ""}. 잇는 방법 시험은 하지 않았습니다.</div>
      <div class="btnCol"><button data-nfc="try">잇는 방법 시험해 보기</button></div>`;
    body.innerHTML = h; return;
  }
  const ms = d.methods || [];
  const skipped = d.skipped || [];
  if (d.show) h += `<div class="btnCol"><button data-nfc="pick" class="${d.ask ? "primary" : ""}">${d.ask ? "이어 보고 고르기 (애매한 자리)" : "후보를 영상으로 이어 보기"}</button></div>`;
  h += `<h4>잇는 방법 (${skipped.length ? "시험한 것 중" : "모두 시험해"} 매끄러운 순)</h4><div class="nfcList">` + ms.map((m, i) => {
    const on = cur && (cur.vi != null ? cur.vi === m.vi : cur.method === m.key && (m.pick == null || cur.pick === m.pick));
    return `<button class="nfcm${on ? " on" : ""}" data-nfc="method" data-m="${m.key}" data-pick="${m.pick == null ? "" : m.pick}" data-vi="${m.vi ?? ""}">
      <span class="t">${i === 0 ? '<span class="rec">추천</span>' : `${i + 1}.`} ${esc(m.label || NFC_METHOD[m.key] || m.key)}${on ? " · 지금" : ""}<span class="sc">${m.pinned ? "서로 다른 숏" : m.score != null ? "점수 " + m.score.toFixed(2) : ""}</span></span>
      <span class="w">${esc(m.why)}</span></button>`;
  }).join("") + `</div><div class="note">점수는 컷 연결 부분이 그 영상의 평소 모습보다 얼마나 어색한지입니다 (낮을수록 매끄러움). 화면이 갑자기 바뀜·모양이 흐물흐물 일그러짐·움직임이 멈칫하거나 빨라짐·두 화면이 겹쳐 흐려 보임·밝기가 갑자기 바뀜·카메라가 저절로 움직임을 재고, 정도는 조금·눈에 띔·심함으로 보여 줍니다. 점수가 비슷하면 화면을 덜 건드리는 바로 붙이기를 먼저 둡니다.</div>`;
  if (skipped.length) h += `<div class="note">${d.skip_why === "override"
      ? `앱은 다른 숏으로 봤는데 컷 체크리스트에서 '이어짐'으로 고른 자리라, 섞는 방법(${esc(skipped.join(", "))})은 자동으로 쓰지 않았습니다.`
      : d.skip_why === "follow_ok"
      ? `카메라 따라가기 겹치기가 검사를 통과하고 매끄러워 다른 방법(${esc(skipped.join(", "))})은 시험하지 않았습니다.`
      : d.skip_why === "shot_ok"
      ? `영상 안에서 화면이 바뀌는 자리에서 섞지 않고 이을 수 있어 섞는 방법(${esc(skipped.join(", "))})은 시험하지 않았습니다.`
      : `바로 붙이기가 검사를 통과해 섞는 방법(${esc(skipped.join(", "))})은 시험하지 않았습니다 — 깔끔하게 자를 수 있으면 섞지 않습니다.`}</div>
    <div class="btnCol"><button data-nfc="more">다른 방법도 시험해 보기</button></div>`;
  const o = (cur && cur.opts) || {};
  if (cur && ["morph", "dissolve", "cut", "overlap"].includes(cur.method)) {
    const ck = (k, label, dflt = true) => `<label><input type="checkbox" data-o="${k}" ${o[k] ?? dflt ? "checked" : ""}> ${label}</label>`;
    const ml = o.morph_len || (cur.method === "overlap" ? 1 : 0.25);
    h += `<h4>맞추기 옵션</h4><div class="nfcOpts">${ck("color", "색감")}${ck("align", "위치")}${ck("speed", "속도")}${ck("sharp", "선명도")}
      ${cur.method === "morph" ? `<label>모핑 길이 <select data-o="morph_len">${[0.25, 0.5, 1].map(x => `<option value="${x}" ${x == ml ? "selected" : ""}>${x}초</option>`).join("")}</select></label>` : ""}
      </div><div class="btnCol"><button data-nfc="opts">옵션 적용</button></div>`;
  }
  const cs = (d.cands || []).filter(c => c.kind === "cut");
  if (cs.length) {
    h += `<h4>자를 지점 후보</h4><div class="nfcList">` + cs.map(c => {
      const on = cur && cur.pick === c.i && ["morph", "dissolve"].includes(cur.method);
      return `<button class="nfcc${on ? " on" : ""}" data-nfc="cand" data-pick="${c.i}">앞 끝 −${c.cut_a_sec}초 · 뒤 앞 −${c.cut_b_sec}초 <span class="mute">${esc(c.grade || "")}</span></button>`;
    }).join("") + `</div>`;
  }
  h += `<div class="btnCol"><button data-nfc="bypass" class="${cmpIs("ba") ? "on" : ""}" title="비교를 켜고 왼쪽 화면에 처리 전 모습을, 오른쪽 화면에 지금 편집을 같이 재생합니다">${cmpIs("ba") ? "비교 화면 끄기" : "처리 전과 비교 (비교 화면)"}</button></div>
    <div class="note">모핑 방식: ${d.rife ? "RIFE" : "OpenCV (설치된 NO FRAME CAT에서 RIFE를 찾지 못함)"} · 바꾼 것은 되돌리기(Ctrl+Z) 한 번에 풀립니다.</div>`;
  body.innerHTML = h;
}
function stillHtml(d) {
  const st = d.still; if (!st) return "";
  const keep = `${st.keep}프레임(약 ${(st.keep / 24).toFixed(2)}초)`;
  const row = (side, label) => {
    const f = (st.found || {})[side], done = (st.done || {})[side];
    let v;
    if (done) v = `${(done.cut / 24).toFixed(1)}초 줄임 <button class="mini" data-nfc="still" data-side="${side}" data-act="undo">되돌리기</button>`;
    else if (!f) v = st.checking ? "확인 중…" : "없음";
    else {
      const snd = f.sound === "partial" ? ` <span class="mute">(소리가 끝난 뒤부터 ${(f.cut / 24).toFixed(1)}초만)</span>`
        : f.sound === "full" ? ` <span class="warn">(정지 구간 내내 소리가 이어짐)</span>` : "";
      const what = f.level === "hold" ? "머무는 동작" : "정지";
      const who = side === "a" ? "앞 영상" : "뒤 영상";
      v = `${what} ${(f.still / 24).toFixed(1)}초${f.level === "hold" ? ' <span class="mute">(정지인지 확인해 주세요)</span>' : ""}${snd}${f.kept ? ' <span class="mute">· 그대로 두기로 함</span>' : ""}
        <button class="mini" data-nfc="still" data-side="${side}" data-act="${f.sound === "full" ? "force" : "cut"}">${f.sound === "full" ? "그래도 " + who + " 줄이기" : who + " 줄이기"}</button>`;
    }
    return `<span class="k">${label}</span><span class="v">${v}</span>`;
  };
  return `<h4>정지 구간</h4><div class="prop">${row("a", "앞 영상 끝")}${row("b", "뒤 영상 시작")}</div>
    <div class="note">끊어 잇는 자리에서 멈춘 화면과 머무는 동작(자세는 그대로, 눈·얼굴만 조금 움직임)을 찾습니다. 줄여도 정지 화면 ${keep}은 남기고, 뒤쪽 클립은 모두 당겨집니다.</div>`;
}
function stillAct(left, right, side, act) {
  return api.seam_still(left, right, side, act).then(r => {
    apply(r);
    if (r.ok && r.pending) status("처리 화면을 만드는 중입니다. 다 되면 한 번에 바뀝니다 (그때까지는 바꾸기 전 모습)");
    if (r.ok) for (const el of document.querySelectorAll(`.toast[data-still="${left}|${right}|${side}"]`)) el.remove();
    if (S.nfcSel) loadNfc();
    return r;
  });
}
function stillToast(e) {
  const where = e.side === "a" ? "끝" : "시작", who = e.side === "a" ? "앞 영상" : "뒤 영상";
  const snd = e.sound === "partial" ? ` 소리가 끝난 뒤부터 ${e.cut.toFixed(1)}초만 줄입니다.`
    : e.sound === "full" ? " 정지 구간 내내 소리가 이어져, 줄이면 소리도 함께 잘립니다." : "";
  const sec = e.sec.toFixed(1);
  const text = e.level === "hold"
    ? `${who} ‘${e.name}’ ${where} ${sec}초가 머무는 동작으로 보입니다. 정지로 보고 ${who} ${where}을 줄일까요?${snd}`
    : e.mode === "ask"
    ? `${who} ‘${e.name}’ ${where}에 정지 화면 ${sec}초가 있습니다. ${who} ${where}을 줄일까요?${snd}`
    : `${who} ‘${e.name}’ ${where}에 정지 화면 ${sec}초가 있습니다. 줄이면 바로 다음 컷으로 넘어갑니다.${snd}`;
  const act = e.sound === "full" ? "force" : "cut";
  const btns = [{ label: (e.sound === "full" ? "그래도 " : "") + who + " 줄이기", fn: () => stillAct(e.left, e.right, e.side, act) }];
  if (e.mode === "ask") btns.push({ label: "그대로 두기", fn: () => stillAct(e.left, e.right, e.side, "keep") });
  else btns.push({ label: "컷 연결 보기", fn: () => openNfc(e.left, e.right) });
  toast(text, { buttons: btns, sticky: e.mode === "ask", tag: `${e.left}|${e.right}|${e.side}` });
}
function nfcClick(b) {
  const k = S.nfcSel, d = S.nfcD; if (!k || !d) return;
  const act = b.dataset.nfc;
  const done = r => { apply(r); if (r.ok && r.pending) status("처리 화면을 만드는 중입니다. 다 되면 한 번에 바뀝니다 (그때까지는 바꾸기 전 모습)"); loadNfc(); };
  if (act === "method") {
    const pick = b.dataset.pick === "" ? null : +b.dataset.pick;
    const vi = b.dataset.vi === "" || b.dataset.vi == null ? null : +b.dataset.vi;
    return api.seam_choose(k.left, k.right, b.dataset.m, pick, null, vi).then(done);
  }
  if (act === "cand") {
    const m = d.current && ["morph", "dissolve"].includes(d.current.method) ? d.current.method : "morph";
    return api.seam_choose(k.left, k.right, m, +b.dataset.pick, (d.current && d.current.opts) || null).then(done);
  }
  if (act === "opts") {
    const o = Object.assign({}, d.current.opts || {});
    for (const el of document.querySelectorAll("#insBody [data-o]"))
      o[el.dataset.o] = el.type === "checkbox" ? el.checked : +el.value;
    return api.seam_choose(k.left, k.right, d.current.method, d.current.pick, o).then(done);
  }
  if (act === "reanalyze") return api.seam_reanalyze(k.left, k.right).then(done);
  if (act === "ai") return api.seam_ai(k.left, k.right).then(r => { if (!r.ok) toast(r.error, { err: true }); loadNfc(); });
  if (act === "pick") return openPick([[k.left, k.right]]);
  if (act === "try") return api.seam_detail(k.left, k.right, true).then(() => loadNfc());
  if (act === "more") return api.seam_more(k.left, k.right).then(done);
  if (act === "trim") return openTrim([k.left, k.right]);
  if (act === "table") return openChecklist({ focus: [k.left, k.right] });
  if (act === "order") return openOrder("link", [k.left, k.right]);
  if (act === "still") return stillAct(k.left, k.right, b.dataset.side, b.dataset.act);
  if (act === "label") return api.seam_label(k.left, k.right, b.dataset.a).then(r => {
    if (!r.ok) return toast(r.error, { err: true });
    status(b.dataset.a === "good" ? "자연스러움으로 기록했습니다" : "어색함으로 기록했습니다");
    loadNfc();
  });
  if (act === "bypass") return cmpToggleBa();
  if (act === "punch") return punchSeam(k, d);
  if (act === "punchoff") return punchDel([k.right]).then(() => renderInspector());
}
// 비슷한 구도의 두 컷이 튀어 보일 때: 뒤 컷을 확대해 다른 숏처럼 보이게 한다
function punchSeamHtml() {
  const c = S.nfcSel && findClip(S.nfcSel.right)[1]; if (!c || !isVideoClip(c)) return "";
  const f = fxOf(c, "punch_in");
  return `<div class="btnCol">${f ? `<button data-nfc="punchoff">뒤 컷 확대 지우기 (지금 ${piSay(f.p)})</button>`
    : '<button data-nfc="punch" title="비슷한 구도의 두 컷이 이어져 튀어 보일 때, 뒤 컷을 120%로 확대해 다른 숏처럼 보이게 합니다">뒤 컷을 확대해서 감추기 (펀치 인)</button>'}</div>`;
}
function punchSeam(k) {                      // 배율은 컷에서 딱 바뀐다 (모핑·디졸브로 이은 자리에서도)
  return punchAdd([k.right], "hold", 1.2, "first").then(r => { if (r && r.ok) loadNfc(); });
}
function rangeMuted(t0, t1, onlyIds, kind = "mute", tid = null) {
  let any = false;
  for (const tr of S.v.tracks) {
    if (tr.kind !== "audio" || tr.lock || (tid && tr.id !== tid)) continue;
    for (const c of tr.clips) {
      if (onlyIds && !onlyIds.has(c.id)) continue;
      const a = Math.max(t0, c.start), b = Math.min(t1, c.start + c.dur);
      if (a >= b) continue;
      any = true;
      const s0 = a - c.start + c.src_in, s1 = b - c.start + c.src_in;
      const fx = (c.fx || []).find(x => x.kind === kind);
      const rs = fx ? fx.p.ranges || [] : [];
      if (!rs.some(([r0, r1]) => r0 <= s0 && s1 <= r1)) return false;
    }
  }
  return any;
}

// ── 전환 ─────────────────────────────────────────────────
const TR_NAMES = { tr_dissolve: "디졸브", tr_black: "페이드 (검은 화면)", tr_white: "페이드 (흰 화면)" };
const TR_SHORT = { tr_dissolve: "디졸브", tr_black: "검은 화면", tr_white: "흰 화면" };
function trackOfSeam(x) { const [tr] = findClip(x.left || x.right); return tr ? tr.id : null; }
function seamZone(x) {
  const [, l] = x.left ? findClip(x.left) : [null, null], [, r] = x.right ? findClip(x.right) : [null, null];
  const cut = l ? l.start + l.dur : r.start;
  return { l, r, cut, z0: cut - x.pre, z1: cut + x.post };
}
function bandHtml(x) {
  const z = seamZone(x), w = Math.max(6, t2x(z.z1 - z.z0));
  const name = !x.left || !x.right ? (x.left ? "페이드 아웃" : "페이드 인") + (x.kind === "tr_white" ? " (흰)" : "") : TR_SHORT[x.kind];
  return `<div class="trband${S.selSeam === x.id ? " sel" : ""}" data-sid="${x.id}" style="left:${t2x(z.z0)}px;width:${w}px"
    title="${TR_NAMES[x.kind]} · ${secsText(z.z1 - z.z0)}\n양 끝을 끌어 타이밍 조절 · 눌러서 고른 뒤 Delete로 지우기">
    ${x.left && x.right ? `<div class="cut" style="left:${t2x(x.pre)}px"></div>` : ""}
    <div class="tl">${w > 60 ? esc(name) : ""}</div>
    ${x.left ? '<div class="bh l"></div>' : ""}${x.right ? '<div class="bh r"></div>' : ""}</div>`;
}
function renderTrPane() {
  const wave = `<svg viewBox="0 0 96 40" preserveAspectRatio="none">${[...Array(32)].map((_, i) => { const h = 5 + 15 * Math.abs(Math.sin(i * 1.7) * Math.cos(i * .53)) + (i % 3) * 2; return `<rect x="${i * 3 + .5}" y="${20 - h / 2}" width="2" height="${h}"/>`; }).join("")}</svg>`;
  const snd = (k, n, tip, cls) => `<div class="tritem snd" draggable="true" data-kind="${k}" title="${tip}"><div class="tv sndx ${cls}">${wave}</div><div class="nm">${n}</div></div>`;
  $("trList").innerHTML = `<h4 class="trh">영상</h4>` + Object.entries(TR_NAMES).map(([k, n]) =>
    `<div class="tritem" draggable="true" data-kind="${k}" title="${n}: 두 클립 사이에 끌어다 놓으세요">
      <div class="tv"><i class="pa"></i><i class="pc"></i><i class="pb"></i></div><div class="nm">${n}</div></div>`).join("")
    + `<h4 class="trh snd">소리</h4>`
    + snd("a_fin", "페이드 인", "소리 클립에 끌어다 놓으면 맨 앞에서 소리가 서서히 커집니다 (처음 1초, 노란 점을 끌어 길이 조절)", "fi")
    + snd("a_fout", "페이드 아웃", "소리 클립에 끌어다 놓으면 맨 뒤에서 소리가 서서히 작아집니다 (처음 1초, 노란 점을 끌어 길이 조절)", "fo")
    + `<div class="tritem snd" draggable="true" data-kind="xfade" title="소리 겹쳐 잇기: 맞닿은 두 소리 클립 사이에 끌어다 놓으세요 (처음 0.5초, 띠 양 끝을 끌어 길이 조절)">
      <div class="tv sndx xa">${wave}${wave}</div><div class="nm">소리 겹쳐 잇기</div></div>`;
}
// 끄는 동안 놓을 수 있는 트랙만 밝게
function trLanes(kind) {
  for (const el of document.querySelectorAll(".lane")) {
    const ok = kind && (kind === "xfade" || SND_FADE[kind] ? "audio" : "video") === el.dataset.kind && !el.classList.contains("locked");
    el.classList.toggle("trno", !!kind && !ok);
  }
}
const SND_FADE = { a_fin: "fin", a_fout: "fout" };
function fadeTarget(clientX, clientY) {                 // 커서 밑의 소리 클립 (클립 어디에 놓아도 됨)
  for (const el of document.elementsFromPoint(clientX, clientY)) {
    const ce = el.closest && el.closest(".lane > .clip.a"); if (!ce) continue;
    const [tr, c] = findClip(ce.dataset.cid);
    if (c && c.media && !tr.lock) return c;
  }
  return null;
}
function fadeIds(c) {                                   // 고른 것들 가운데 하나에 놓으면 고른 소리 모두에
  const ids = [...S.sel].filter(id => { const [tr, x] = findClip(id); return tr && tr.kind === "audio" && !tr.lock && x.media; });
  return ids.includes(c.id) ? ids : [c.id];
}
function fadeLen(c, side) { const [fi, fo] = fadeOf(c), h = TPS() / 100; return Math.max(h, Math.min(TPS(), Math.floor(Math.max(c.dur - (side === "fin" ? fo : fi), 0) / h) * h)); }
function fadeGhost(c, kind) {
  document.querySelectorAll(".fghost").forEach(x => x.remove());
  if (!c) return;
  for (const id of fadeIds(c)) {
    const ce = document.querySelector(`.lane > .clip[data-cid="${id}"]`), x = findClip(id)[1]; if (!ce) continue;
    const el = document.createElement("div"); el.className = "fghost " + SND_FADE[kind]; el.style.width = Math.max(6, t2x(fadeLen(x, SND_FADE[kind]))) + "px"; ce.appendChild(el);
  }
}
function addFade(c, side) {
  const ids = fadeIds(c), go = ids.filter(id => !fadeOf(findClip(id)[1])[side === "fin" ? 0 : 1]), ko = side === "fin" ? "페이드 인" : "페이드 아웃";
  if (!go.length) return status(`이미 ${ko}이 있습니다. 노란 점을 좌우로 끌어 길이를 바꿉니다`);
  return api.batch(go.map(id => ["set_audio", { clip_id: id, [side]: fadeLen(findClip(id)[1], side) }]), ko).then(r => {
    apply(r); if (r.ok) status(`${ko} ${(fadeLen(c, side) / TPS()).toFixed(1)}초를 넣었습니다. 노란 점을 좌우로 끌어 길이를 바꿉니다`); else toast(r.error, { err: true });
  });
}
function fadeItems(c) {
  const [fi, fo] = fadeOf(c), ids = fadeIds(c), out = [];
  if (!fi) out.push(["페이드 인", () => addFade(c, "fin")]);
  if (!fo) out.push(["페이드 아웃", () => addFade(c, "fout")]);
  if (fi) out.push(["페이드 인 빼기", () => api.batch(ids.map(id => ["set_audio", { clip_id: id, fin: 0 }]), "페이드 인 빼기").then(apply)]);
  if (fo) out.push(["페이드 아웃 빼기", () => api.batch(ids.map(id => ["set_audio", { clip_id: id, fout: 0 }]), "페이드 아웃 빼기").then(apply)]);
  return [...out, "-"];
}
function setPtab(k) {
  S.ptab = k;
  for (const b of document.querySelectorAll(".ptab")) b.classList.toggle("on", b.dataset.ptab === k);
  $("poolList").hidden = k !== "media";
  $("poolEmpty").hidden = k !== "media" || S.v.media.length > 0;
  $("trPane").hidden = k !== "tr";
  $("gfxPane").hidden = k !== "gfx"; $("fxPane").hidden = k !== "fx"; if (k === "gfx" || k === "fx") GX.renderPane(k === "fx");
  $("diagPane").hidden = k !== "diag";
  if (k === "diag") loadDiag(); else if (S.diagSel) { S.diagSel = null; renderInspector(); }
}
// 끌어 놓을 자리: 포인터 아래(없으면 맨 위) 영상 트랙에서 가장 가까운 클립 경계
function trTarget(clientX, clientY) {
  // 포인터 아래 영상·이미지 트랙 (없으면 맨 아래 영상 트랙). 이미지에 놓으면 이미지만 나타나고 사라진다.
  const vids = S.v.tracks.filter(t => t.kind === "video" && t.clips.length && !t.lock);
  if (!vids.length) return null;
  let tr = null;
  for (const el of document.querySelectorAll('.lane[data-kind="video"]')) {
    const r = el.getBoundingClientRect();
    if (clientY >= r.top && clientY < r.bottom) tr = vids.find(t => t.id === el.dataset.tid) || null;
  }
  tr = tr || vids[0];
  const t = tAt(clientX);
  let best = null;
  tr.clips.forEach((c, i) => {
    const prev = tr.clips[i - 1], next = tr.clips[i + 1];
    const s = c.start, e = c.start + c.dur;
    if (!(prev && prev.start + prev.dur === s)) cand(s, "", c.id);
    if (next && next.start === e) cand(e, c.id, next.id); else cand(e, c.id, "");
  });
  function cand(at, left, right) { const d = Math.abs(at - t); if (!best || d < best.d) best = { d, at, left, right, tid: tr.id }; }
  return best;
}
function trGhost(tg, kind) {
  document.querySelectorAll(".trband.ghost").forEach(x => x.remove());
  if (!tg) return;
  const lane = document.querySelector(`.lane[data-tid="${tg.tid}"]`); if (!lane) return;
  const ex = S.v.seams.find(x => TR_NAMES[x.kind] && x.left === tg.left && x.right === tg.right);
  const [, l] = tg.left ? findClip(tg.left) : [null, null], [, r] = tg.right ? findClip(tg.right) : [null, null];
  const one = Math.round(TPS() / F()) * F(), half = Math.floor(one / 2 / F()) * F();
  let pre, post;
  if (ex) { pre = ex.pre; post = ex.post; }
  else if (l && r) { pre = Math.min(half, l.dur); post = Math.min(one - half, r.dur); }
  else if (l) { pre = Math.min(one, l.dur); post = 0; } else { pre = 0; post = Math.min(one, r.dur); }
  const el = document.createElement("div");
  el.className = "trband ghost";
  el.style.left = t2x(tg.at - pre) + "px"; el.style.width = Math.max(6, t2x(pre + post)) + "px";
  el.innerHTML = `<div class="tl">${esc(TR_SHORT[kind])}</div>`;
  lane.appendChild(el);
}
function dropTransition(kind, tg) {
  if (!tg) return toast("전환을 놓을 클립이 없습니다");
  S.selSeam = null;
  S.focus = "timeline";               // 놓은 뒤 바로 Delete로 지울 수 있게
  doOp("set_transition", { left: tg.left, right: tg.right, kind }).then(r => {
    if (r.ok) {
      const x = S.v.seams.find(y => y.left === tg.left && y.right === tg.right && TR_NAMES[y.kind]);
      if (x) { S.selSeam = x.id; renderTimeline(); }
      status(!tg.left ? "페이드 인을 넣었습니다. 노란 영역 끝을 끌어 길이를 바꿉니다"
        : !tg.right ? "페이드 아웃을 넣었습니다. 노란 영역 끝을 끌어 길이를 바꿉니다"
        : "전환을 넣었습니다. 노란 영역 끝을 끌어 길이를 바꾸고, Delete로 지웁니다");
    }
  });
}
function dragBand(e, d) {
  // 캠타시아처럼 한쪽 끝을 끌면 양쪽이 같이 늘고 준다 (클립 맨 앞·뒤 페이드는 한쪽만)
  const x = d.seam, z = seamZone(x);
  const t = tAt(e.clientX);
  let delta = fsnap(d.edge === "l" ? (z.z0 - t) : (t - z.z1));
  const both = !!(z.l && z.r);
  const room = Math.min(z.l ? z.l.dur - x.pre : Infinity, z.r ? z.r.dur - x.post : Infinity);
  const shrink = both ? Math.min(x.pre, x.post) : (z.l ? x.pre : x.post);
  delta = Math.max(-shrink, Math.min(room, delta));
  let pre = z.l ? x.pre + delta : 0, post = z.r ? x.post + delta : 0;
  if (pre + post < F()) { if (z.l) pre = F() - post; else post = F() - pre; }
  d.pre = pre; d.post = post;
  const el = document.querySelector(`.trband[data-sid="${x.id}"]`);
  if (el) {
    el.style.left = t2x(z.cut - pre) + "px"; el.style.width = Math.max(6, t2x(pre + post)) + "px";
    const c = el.querySelector(".cut"); if (c) c.style.left = t2x(pre) + "px";
  }
  seek(d.edge === "l" ? z.cut - pre : Math.max(z.cut - pre, z.cut + post - F()));
  $("status").textContent = `전환 ${secsText(pre + post)} (${Math.round((pre + post) / F())}프레임)`;
}

// ── 오른쪽 클릭 메뉴 ──────────────────────────────────────
function showMenu(x, y, items) {
  hideMenu();
  const m = document.createElement("div");
  m.id = "ctxmenu";
  m.innerHTML = items.map((it, i) => it === "-" ? '<hr>' : `<button data-i="${i}"${it[2] ? " disabled" : ""}>${esc(it[0])}</button>`).join("");
  document.body.appendChild(m);
  const r = m.getBoundingClientRect();
  m.style.left = Math.min(x, innerWidth - r.width - 4) + "px";
  m.style.top = Math.min(y, innerHeight - r.height - 4) + "px";
  m.addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; hideMenu(); items[+b.dataset.i][1](); });
  if (overVideo(m)) coverPlayer(true);
}
function hideMenu() { const m = $("ctxmenu"); if (m) { m.remove(); if ($("menuPop").hidden) coverPlayer(false); } }
document.addEventListener("pointerdown", e => { if (!e.target.closest("#ctxmenu")) hideMenu(); }, true);

// ── 이미지: 위치·크기 ─────────────────────────────────────
function isImageClip(c) { return c && (mediaOf(c.media) || {}).kind === "image"; }
function canvasSize() { return S.v.size || [1920, 1080]; }
function defaultXf(m, cx, cy) {
  const [W, H] = canvasSize(), [w0, h0] = m.size || [W, H];
  const k = Math.min(1, W / w0, H / h0), w = Math.max(1, Math.round(w0 * k)), h = Math.max(1, Math.round(h0 * k));
  const x = cx === undefined ? (W - w) / 2 : cx - w / 2, y = cy === undefined ? (H - h) / 2 : cy - h / 2;
  return { x: Math.round(x), y: Math.round(y), w, h };
}
function xfOf(c) { return (c.data && c.data.xf) || defaultXf(mediaOf(c.media)); }
function presetXf(c, mode) {
  const m = mediaOf(c.media), [W, H] = canvasSize(), [w0, h0] = m.size || [W, H];
  let k = 1;
  if (mode === "fit") k = Math.min(W / w0, H / h0);
  else if (mode === "fill") k = Math.max(W / w0, H / h0);
  const w = Math.round(w0 * k), h = Math.round(h0 * k);
  return { x: Math.round((W - w) / 2), y: Math.round((H - h) / 2), w, h };
}
function imageMenu(c, x, y) {
  if (GX.isG(c)) return GX.menu(c, x, y);
  showMenu(x, y, [
    ["원본 크기", () => doOp("set_xform", { clip_ids: [c.id], xf: presetXf(c, "orig") })],
    ["화면에 맞추기 (전체가 보이게)", () => doOp("set_xform", { clip_ids: [c.id], xf: presetXf(c, "fit") })],
    ["화면 채우기 (넘치는 곳은 잘림)", () => doOp("set_xform", { clip_ids: [c.id], xf: presetXf(c, "fill") })],
    "-",
    ["지우기", () => { S.sel = new Set([c.id]); CMD.delete(); }],
  ]);
}

// ── 가운데 화면: 크기(확대)와 편집용 정지 화면 ─────────────
// 재생 화면은 재생 엔진이 직접 그리는 창이라 그 위에 손잡이를 띄울 수 없다.
// 이미지를 고르면(멈춘 상태) 그 장면의 정지 화면을 웹 화면으로 띄우고, 그 위에서 끌고 키운다.
const VZ = ["fit", 0.5, 0.75, 1, 1.5, 2];
function viewGeom() {
  const r = $("vbox").getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  const [W, H] = canvasSize();
  const bw = r.width - 2, bh = r.height - 2;
  const fit = 0.94 * Math.min(bw * dpr / W, bh * dpr / H);       // 화면 픽셀 / 캔버스 픽셀 (캠타시아처럼 둘레에 여백)
  const sc = S.vz.p === "fit" ? fit : S.vz.p;
  const vw = W * sc, vh = H * sc;                                 // 화면 픽셀
  const ox = Math.max(0, (vw - bw * dpr) / 2), oy = Math.max(0, (vh - bh * dpr) / 2);
  const panx = ox ? S.vz.px * ox / vw : 0, pany = oy ? S.vz.py * oy / vh : 0;
  return { r, dpr, W, H, bw, bh, fit, sc, vw, vh, ox, oy, panx, pany,
           // 캔버스 좌표 → vbox 안 CSS 좌표
           left: (bw - vw / dpr) / 2 - S.vz.px * ox / dpr, top: (bh - vh / dpr) / 2 - S.vz.py * oy / dpr, k: sc / dpr };
}
function applyZoom() {
  if (!S.v) return;
  const g = viewGeom();
  api.view_zoom(Math.log2(g.sc / (g.fit / 0.94)), -g.panx, -g.pany);
  placeRef();
  $("vpan").hidden = !(g.ox || g.oy);
  $("vpanX").disabled = !g.ox; $("vpanY").disabled = !g.oy;
  if (S.stage) renderStageNow();
}
function stageClip() {
  if (S.playing || S.sel.size !== 1) return null;
  const [, c] = findClip([...S.sel][0]);
  return isImageClip(c) ? c : null;
}
function updateStage() {
  let c = stageClip();
  let t = S.pos;
  if (c && S.stageFor !== c.id) {             // 이미지를 처음 고르면: 재생 위치가 밖이면 그 이미지 처음으로
    S.stageFor = c.id;
    if (!(c.start <= t && t < c.start + c.dur)) { t = c.start; S.pos = t; seek(t); }
  }
  if (!c) S.stageFor = null;
  if (c && !(c.start <= t && t < c.start + c.dur)) c = null;   // 재생 위치를 밖으로 옮기면 평소 화면으로
  // 이미지가 겹친 구간인데 합성이 아직이면, 멈춘 동안은 정지 화면 위에 이미지를 바로 그려 보여 준다
  // 멈춰 있고 그 시간에 이미지가 보이면 늘 웹 화면으로 그린다 (재생 화면 창은 마우스를 받지 못해 이미지를 고를 수 없음)
  const pend = !c && !S.playing && !S.scrub && visibleImages(t).length > 0;
  if (!c && !S.dropView && !pend) { if (S.stage) { S.stage = null; $("stage").hidden = true; sendLayout(); api.ui_log("편집 화면 닫음"); } return; }
  const fresh = !S.stage;
  S.stage = { clip: c ? c.id : null, t };
  $("stage").hidden = false;
  if (fresh) { sendLayout(); api.ui_log(`편집 화면 엶 (이미지 ${c ? c.id : "없음"}, 놓기 ${!!S.dropView})`); }
  renderStageNow();
  if (S.stageFrameT !== t) {
    S.stageFrameT = t;
    clearTimeout(S.stageTimer);
    S.stageTimer = setTimeout(() => api.frame_image(t).then(r => {
      if (r && r.ok && S.stage && S.stageFrameT === t) { S.stageFrame = r.src; renderStageNow(); }
    }), fresh ? 0 : 120);
  }
}
function imageRamps() {
  const R = {};
  for (const [, c] of allClips()) if (isImageClip(c)) R[c.id] = [c.start, c.start + c.dur, 0, 0];
  for (const x of S.v.seams) {
    if (!TR_NAMES[x.kind]) continue;
    const L = x.left && R[x.left], Rr = x.right && R[x.right], n = x.pre + x.post;
    if (L && Rr) { L[1] += x.post; L[3] = n; Rr[0] -= x.pre; Rr[2] = n; }
    else if (L && !x.right) L[3] = x.pre;
    else if (Rr && !x.left) Rr[2] = x.post;
  }
  return R;
}
function imageAlpha(r, t) {
  let a = 1;
  if (r[2] && t < r[0] + r[2]) a = Math.min(a, Math.max(0, (t - r[0]) / r[2]));
  if (r[3] && t > r[1] - r[3]) a = Math.min(a, Math.max(0, (r[1] - t) / r[3]));
  return a;
}
function visibleImages(t) {
  // 그 시간에 보이는 이미지들 (아래 → 위). 영상 클립이 나오면 그 아래는 가려진다.
  const R = imageRamps();
  let out = [];
  for (const tr of S.v.tracks) {
    if (tr.kind !== "video" || tr.hide) continue;
    for (const c of [...tr.clips].sort((a, b) => (R[a.id] || [a.start])[0] - (R[b.id] || [b.start])[0])) {
      const r = R[c.id], s0 = r ? r[0] : c.start, s1 = r ? r[1] : c.start + c.dur;
      if (s0 <= t && t < s1) out = isImageClip(c) ? [...out, Object.assign({}, c, { alpha: imageAlpha(r, t) })] : [];
    }
  }
  return out;
}
function loadImg(mid) {
  if (S.imgs[mid] !== undefined) return S.imgs[mid];
  S.imgs[mid] = "";
  api.image_data(mid).then(r => { if (r && r.ok) { S.imgs[mid] = r.src; if (S.stage) renderStageNow(); } });
  return "";
}
function renderStageNow() {
  if (!S.stage) return;
  if (GX.editing()) return GX.paint();                    // 화면에서 글을 고치는 중: 입력 칸을 남겨 두고 그림만 다시
  const g = viewGeom(), st = $("stage");
  const cv = `left:${g.left}px;top:${g.top}px;width:${g.W * g.k}px;height:${g.H * g.k}px`;
  let selRect = null, gx = null;
  const imgs = visibleImages(S.stage.t).map(c => {
    const f = S.drag && S.drag.type === "xf" && S.drag.cid === c.id ? S.drag.xf : xfOf(c);
    const sel = c.id === S.stage.clip;
    if (GX.isG(c)) { if (sel) gx = c; return GX.stageHtml(c, g.k, sel); }
    if (sel) selRect = { c, x: f.x * g.k, y: f.y * g.k, w: f.w * g.k, h: f.h * g.k };
    return `<div class="simg${sel ? " sel" : ""}" data-cid="${c.id}" style="left:${f.x * g.k}px;top:${f.y * g.k}px;width:${f.w * g.k}px;height:${f.h * g.k}px;${sel ? "" : `opacity:${c.alpha}`}">
      ${loadImg(c.media) ? GX.imgHtml(c, S.imgs[c.media], g.k, sel) : ""}</div>`;
  }).join("");
  // 모서리 손잡이: 이미지가 화면 밖으로 나가도 잡을 수 있게 보이는 곳 안쪽으로 당겨 그린다
  let hds = "";
  if (selRect) {
    const lo = { x: -g.left + 7, y: -g.top + 7 }, hi = { x: g.bw - g.left - 7, y: g.bh - g.top - 7 };
    const cl = (v, a, b) => Math.max(a, Math.min(b, v));
    const pts = { nw: [selRect.x, selRect.y], ne: [selRect.x + selRect.w, selRect.y],
                  sw: [selRect.x, selRect.y + selRect.h], se: [selRect.x + selRect.w, selRect.y + selRect.h] };
    hds = Object.entries(pts).map(([k, [x, y]]) =>
      `<i class="hd ${k}" data-c="${k}" data-cid="${selRect.c.id}" style="left:${cl(x, lo.x, hi.x) - 6}px;top:${cl(y, lo.y, hi.y) - 6}px"></i>`).join("");
  }
  if (gx) hds = GX.handles(gx, g);
  st.scrollTop = 0; st.scrollLeft = 0;          // 큰 이미지 때문에 화면이 밀려 있지 않게
  st.innerHTML = `<div class="canvas" style="${cv}">${S.stageFrame ? `<img class="base" src="${S.stageFrame}" draggable="false">` : ""}${imgs}${hds}</div>
    ${gx ? `<div class="stageNote">${GX.gOf(gx).type === "route" ? "점을 끌어 옮기기 · 선을 누르면 꺾는 점 더하기 · ＋를 누르면 다음 도착지 · 점에서 오른쪽 단추: 이름과 종류" : GX.gOf(gx).type === "arrow" ? "끝점을 끌어 가리킬 곳 정하기 · 가운데 점을 끌면 굽은 화살표" : ["text", "bubble"].includes(GX.gOf(gx).type) ? "한 번 더 누르면 바로 글 쓰기 · 끌어서 옮기기 · 점을 끌어 크기 바꾸기" : "끌어서 옮기기 · 점을 끌어 크기 바꾸기 · 두 번 누르면 안에 글 쓰기"} · 재생하면 돌아갑니다</div>`
      : S.stage.clip ? '<div class="stageNote">이미지를 끌어 옮기고, 모서리 흰 네모를 끌어 크기를 바꿉니다 (Shift: 비율 무시) · 재생하면 돌아갑니다</div>'
      : S.dropView ? '<div class="stageNote">여기에 놓으면 재생 위치에서 영상 위에 겹쳐 들어갑니다</div>'
      : '<div class="stageNote">이미지나 텍스트를 누르면 골라서 옮기거나 크기를 바꿀 수 있습니다</div>'}`;
  GX.paint();
}
$("stage").addEventListener("pointerdown", e => {
  if (GX.down(e)) return;
  const el = e.target.closest(".simg, .hd");
  if (!el) {                                     // 빈 곳: 고른 이미지 풀기
    if (S.stage && S.stage.clip && e.button === 0) { S.sel.clear(); renderTimeline(); renderInspector(); }
    return;
  }
  const [tr, c] = findClip(el.dataset.cid); if (!c) return;
  e.preventDefault();
  if (e.button === 2) return;
  if (!S.sel.has(c.id) || S.sel.size !== 1) { S.sel = new Set([c.id]); renderTimeline(); renderInspector(); }
  if (tr.lock) return toast("잠긴 트랙입니다. 트랙 머리의 자물쇠를 눌러 풀어 주세요");
  const h = e.target.closest(".hd");
  S.drag = { type: "xf", cid: c.id, corner: h ? h.dataset.c : null, x0: e.clientX, y0: e.clientY,
             start: { ...xfOf(c) }, xf: { ...xfOf(c) }, moved: false };
  $("stage").setPointerCapture(e.pointerId);
});
$("stage").addEventListener("pointermove", e => {
  if (GX.move(e)) return;
  const d = S.drag; if (!d || d.type !== "xf") return;
  const k = viewGeom().k, dx = (e.clientX - d.x0) / k, dy = (e.clientY - d.y0) / k, s0 = d.start;
  if (Math.abs(e.clientX - d.x0) + Math.abs(e.clientY - d.y0) > 2) d.moved = true;
  if (!d.corner) d.xf = { ...s0, x: Math.round(s0.x + dx), y: Math.round(s0.y + dy) };
  else {
    const left = d.corner[1] === "w", top = d.corner[0] === "n";
    let w = Math.max(8, s0.w + (left ? -dx : dx)), h = Math.max(8, s0.h + (top ? -dy : dy));
    if (!e.shiftKey) { const r = s0.w / s0.h; if (w / s0.w > h / s0.h) h = w / r; else w = h * r; }
    w = Math.round(w); h = Math.round(h);
    d.xf = { x: left ? s0.x + s0.w - w : s0.x, y: top ? s0.y + s0.h - h : s0.y, w, h };
  }
  renderStageNow();
  $("status").textContent = `이미지 ${d.xf.w}×${d.xf.h} · 위치 ${d.xf.x}, ${d.xf.y}`;
});
$("stage").addEventListener("pointerup", () => {
  if (GX.up()) return;
  const d = S.drag; if (!d || d.type !== "xf") return;
  S.drag = null;
  api.ui_log(`편집 화면 끌기 끝: ${d.corner || "옮기기"} ${JSON.stringify(d.xf)} 움직임 ${d.moved}`);
  if (d.moved) doOp("set_xform", { clip_ids: [d.cid], xf: d.xf }); else renderStageNow();
});
$("stage").addEventListener("contextmenu", e => {
  e.preventDefault();
  const el = e.target.closest(".simg"); if (!el) return;
  const [, c] = findClip(el.dataset.cid); if (c) imageMenu(c, e.clientX, e.clientY);
});
// 미디어 목록에서 이미지를 끌어 가운데 화면에 놓기
$("stage").addEventListener("dragover", e => {
  if (!S.dropView) return;
  e.preventDefault(); e.dataTransfer.dropEffect = "copy";
});
$("stage").addEventListener("drop", e => {
  const mids = e.dataTransfer.getData("text/nfc-media").split(",").filter(mediaOf); if (!mids.length) return;
  e.preventDefault();
  const m = mediaOf(mids[0]), g = viewGeom(), br = $("vbox").getBoundingClientRect();
  const cx = (e.clientX - br.left - 1 - g.left) / g.k, cy = (e.clientY - br.top - 1 - g.top) / g.k;
  endDropView();
  const before = clipIds();
  api.add_to_timeline(mids, S.pos, null, false, mids.length > 1 ? null : defaultXf(m, cx, cy)).then(r => {
    apply(r); selectNewImage(r, before);
    if (r.ok) { S.focus = "timeline"; status("영상 위에 이미지를 겹쳐 넣었습니다. 타임라인에서 막대 끝을 끌어 길이를 바꿉니다"); }
  });
});
// 재생 화면을 눌렀을 때 (재생 엔진이 알려 줌): 그 자리의 맨 위 이미지를 고르고 편집 화면으로
function canvasClick(e) {
  if (!S.v || !hasClips()) return;
  const hit = [...visibleImages(S.pos)].reverse().find(c => {
    const f = xfOf(c); return e.x >= f.x && e.x <= f.x + f.w && e.y >= f.y && e.y <= f.y + f.h;
  });
  api.ui_log(`재생 화면 클릭 ${e.button} (${Math.round(e.x)}, ${Math.round(e.y)}) → ${hit ? hit.id : "이미지 없음"}`);
  if (!hit) return;
  const go = () => {
    S.gxPt = null; S.sel = new Set([hit.id]); S.focus = "timeline"; S.stageFor = hit.id;
    renderTimeline(); renderInspector();
    if (e.button === "right") {
      const r = $("vbox").getBoundingClientRect();
      const [, c] = findClip(hit.id);
      if (c) imageMenu(c, r.left + 1 + e.fx * (r.width - 2), r.top + 1 + e.fy * (r.height - 2));
    }
  };
  if (S.playing) api.play(false).then(r => { if (r && r.ok) S.playing = r.playing; renderPlayhead(); go(); });
  else go();
}
function selectNewImage(r, before) {
  // 방금 넣은 이미지를 골라 가운데 화면에 바로 보이게
  if (!r || !r.ok) return;
  const nw = allClips().filter(([, c]) => !before.has(c.id) && isImageClip(c)).map(([, c]) => c);
  if (!nw.length) return;
  S.sel = new Set([nw[0].id]); S.focus = "timeline"; S.stageFor = null;
  renderTimeline(); renderInspector();
}
function clipIds() { return new Set(allClips().map(([, c]) => c.id)); }
function endDropView() { if (S.dropView) { S.dropView = false; updateStage(); } }
$("vpanX").addEventListener("input", e => { S.vz.px = +e.target.value; applyZoom(); });
$("vpanY").addEventListener("input", e => { S.vz.py = +e.target.value; applyZoom(); });
$("vzoom").addEventListener("change", e => { const v = e.target.value; S.vz = { p: v === "fit" ? "fit" : +v, px: 0, py: 0 }; $("vpanX").value = 0; $("vpanY").value = 0; applyZoom(); });
new ResizeObserver(() => { if (S.v) applyZoom(); }).observe($("vbox"));

// ── 트랙 머리 끌어 순서 바꾸기 ─────────────────────────────
$("headList").addEventListener("pointerdown", e => {
  const h = e.target.closest(".thead"); if (!h || e.target.closest("button") || h.classList.contains("pin")) return;
  S.hdrag = { tid: h.dataset.tid, y0: e.clientY, moved: false, slot: null };
  $("headList").setPointerCapture(e.pointerId);
});
$("headList").addEventListener("pointermove", e => {
  const d = S.hdrag; if (!d) return;
  if (Math.abs(e.clientY - d.y0) > 4) d.moved = true;
  if (!d.moved) return;
  const heads = [...document.querySelectorAll(".thead")].filter(x => x.dataset.tid !== d.tid && !x.classList.contains("pin"));
  let slot = heads.length, y = 0;
  for (let i = 0; i < heads.length; i++) {
    const r = heads[i].getBoundingClientRect();
    if (e.clientY < r.top + r.height / 2) { slot = i; y = r.top; break; }
    y = r.bottom;
  }
  d.slot = slot;
  let ln = $("headDrop");
  if (!ln) { ln = document.createElement("div"); ln.id = "headDrop"; document.body.appendChild(ln); }
  const hr = $("headList").getBoundingClientRect();
  ln.style.cssText = `left:${hr.left}px;top:${y - 1}px;width:${hr.width}px`;
});
$("headList").addEventListener("pointerup", () => {
  const d = S.hdrag; S.hdrag = null;
  const ln = $("headDrop"); if (ln) ln.remove();
  if (!d || !d.moved || d.slot === null) return;
  const n = S.v.tracks.length;                 // 기본 두 트랙 위에서만 (화면 위에서부터 센 자리 → 아래에서부터 센 번호)
  doOp("move_track", { track_id: d.tid, index: Math.max(basePair().length, (n - 1) - d.slot) });
});

function decodeWave(b64) { const s = atob(b64), a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return a; }
function drawWaves() {
  for (const cv of document.querySelectorAll("canvas.wave")) drawWave(cv);
}
function drawWave(cv) {
  const color = getComputedStyle(document.documentElement).getPropertyValue("--wave").trim() || "#4b8f70";
  {
    const w = S.waves[cv.dataset.media]; if (!w) return;
    const width = Math.min(8000, Math.max(1, Math.round(cv.parentElement.clientWidth))), height = Math.max(1, cv.parentElement.clientHeight - 16);
    cv.width = width; cv.height = height;
    const g = cv.getContext("2d"); g.fillStyle = color;
    const src = +cv.dataset.src / TPS() * 100, len = +cv.dataset.dur / TPS() * 100, mid = height / 2;
    const c = cv.dataset.cid ? findClip(cv.dataset.cid)[1] : null, sd = c && SND()[c.id], done = !!(sd && sd.state === "done");
    const marks = c && (sndRanges(c, "mute").length || sndRanges(c, "fill").length);
    for (let x = 0; x < width; x++) {
      const i0 = Math.floor(src + x / width * len), i1 = Math.max(i0 + 1, Math.floor(src + (x + 1) / width * len));
      let v = 0; for (let i = i0; i < i1 && i < w.length; i++) if (w[i] > v) v = w[i];
      if (marks) { const kd = sndKindAt(c, (i0 + i1) / 2 / 100 * TPS(), done); g.fillStyle = WAVE_COL[kd] || color; }   // 무음은 흐리게, 채운 곳은 주황
      const h = Math.min(height - 2, v / 255 * (height - 2) * (c ? envAt(c, (i0 + i1) / 2 / 100 * TPS()) : 1)); if (h > 0.5) g.fillRect(x, mid - h / 2, 1, h);
    }
    if (marks) for (const r of sndRanges(c, "mute")) {        // 무음 구간: 가운데 납작한 선
      const l = (r[0] / TPS() * 100 - src) / len * width, rr = (r[1] / TPS() * 100 - src) / len * width;
      if (rr > 0 && l < width) { g.fillStyle = "rgba(220,220,225,.8)"; g.fillRect(Math.max(0, l), Math.round(mid), Math.min(width, rr) - Math.max(0, l), 1); }
    }
  }
}
async function loadWaves() {
  const r = await api.waves();
  if (r && r.ok) { for (const [k, v] of Object.entries(r.waves)) if (!S.waves[k]) S.waves[k] = decodeWave(v); renderTimeline(); sndWaveDraw(); }
}

function clipHtml(tr, c, isSel, isPartner, seamLeft) {
  const k = tr.kind === "video" ? "v" : tr.kind === "audio" ? "a" : "t";
  const w = Math.max(2, t2x(c.dur)), x = t2x(c.start);
  const th = k === "v" ? S.thumbs[c.media] : "";
  const isImg = k === "v" && (mediaOf(c.media) || {}).kind === "image", isGfx = k === "v" && GX.isG(c);
  let extra = isGfx || (isImg && c.data.ani) ? GX.clipExtra(c, w) : "";
  if (k === "a") {
    const m = c.fx.find(f => f.kind === "mute" && f.on);
    if (m) for (const [a, b] of m.p.ranges) {
      const l = Math.max(0, a - c.src_in), r = Math.min(c.dur, b - c.src_in);
      if (r > l) extra += `<div class="mr" style="left:${t2x(l)}px;width:${t2x(r - l)}px" title="무음 구간"></div>`;
    }
  }
  let wk = c.media;
  if (k === "a") {
    const f = fxOf(c, "fill");
    if (f) for (const [a, b] of f.p.ranges) {
      const l = Math.max(0, a - c.src_in), r = Math.min(c.dur, b - c.src_in);
      if (r > l) extra += `<div class="fr${(SND()[c.id] || {}).state === "done" ? "" : " pend"}" style="left:${t2x(l)}px;width:${t2x(r - l)}px" title="비슷한 배경 소리로 채운 구간"></div>`;
    }
    const sd = SND()[c.id];
    if (sd) { extra += sndBadge(sd); if (sd.wave && S.waves[sd.wave]) wk = sd.wave; }
    if (c.media) extra += duckHtml(c, w) + volHtml(c, w) + (fxOf(c, "duck") ? '<span class="dkm" title="이 소리가 날 때 배경음악을 낮춥니다">음악↓</span>' : "");
  }
  if (k === "a" && S.waves[wk]) extra += `<canvas class="wave" data-media="${wk}" data-cid="${c.id}" data-src="${c.src_in}" data-dur="${c.dur}"></canvas>`;
  if (k === "v") extra += outfitBadge(c) + punchBadge(c, w);
  const seam = seamLeft ? S.v.seams.find(s => s.right === c.id) : null;
  const seamEl = seam ? `<div class="seam" style="left:0" title="컷 연결 처리: ${esc(seam.kind)}"></div>` : "";
  const cls = ["clip", k, isGfx ? "gfx " + c.data.gfx.type : isImg ? "img" : "", isSel ? "sel" : "", isPartner ? "partner" : "", c.mute ? "muted" : "",
    k === "a" && fxOf(c, "nobgm") ? "nobgm" : "", k === "a" && duckOfClip(c.id).length ? "dked" : ""].join(" ");
  return `<div class="${cls}" data-cid="${c.id}" style="left:${x}px;width:${w}px;${th ? `background-image:url('${th}')` : ""}" title="${esc(c.name)}\n${tc(c.start)} ~ ${tc(c.start + c.dur)} (${secsText(c.dur)})">
    ${seamEl}${extra}<div class="cn">${esc(c.name)}</div>${w > 90 && k !== "t" ? `<div class="cd">${secsText(c.dur)}</div>` : ""}
    ${c.link ? '<span class="lk" title="영상과 소리가 함께 움직입니다">🔗</span>' : ""}
    <div class="edge l"></div><div class="edge r"></div></div>`;
}

function rulerText(t, step) {                  // 필요한 자리만: 0:02 · 크게 확대하면 초 뒤에 프레임 0:02:12 · 한 시간이 넘으면 시간도 (중간본 60)
  const [h, m, s, f] = tc(t).split(":");
  return `${+h ? +h + ":" + m : +m}:${s}${step < 1 ? ":" + f : ""}`;
}
function rulerStep() {
  const f = F() / TPS();
  const cands = [f, 2 * f, 5 * f, 10 * f, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1200];
  return cands.find(s => s * S.pps >= 80) || 1200;
}
function renderRuler() {
  const sc = $("scroller"), step = rulerStep(), sub = step / 5;
  const x0 = sc.scrollLeft - 100, x1 = sc.scrollLeft + sc.clientWidth + 100;
  const s0 = Math.max(0, Math.floor(x0 / S.pps / step) * step), s1 = x1 / S.pps;
  let h = "";
  for (let s = s0; s <= s1; s += sub) {
    const big = Math.abs(s / step - Math.round(s / step)) < 1e-6;
    const x = s * S.pps;
    h += `<div class="tick ${big ? "big" : "small"}" style="left:${x}px"></div>`;
    if (big) h += `<div class="tlabel" style="left:${x}px">${rulerText(Math.round(s * TPS()), step)}</div>`;
  }
  for (const m of S.v.markers) h += `<div class="marker" data-mt="${m.t}" style="left:${t2x(m.t)}px" title="표시 ${tc(m.t)} · 누르면 이동 · 오른쪽 단추로 지우기"></div>`;
  $("ruler").innerHTML = h;
}
function renderPlayhead() {
  if (S.v && S.v.cmp && S.v.cmp.mode === "ref") refSync();
  $("playhead").style.left = t2x(S.pos) + "px";
  if (document.activeElement !== $("tc")) $("tc").value = tc(S.pos);
  $("tPlay").innerHTML = ICON(S.playing ? "pause" : "play");
  if ($("sndWave")) sndWaveDraw();
}
function renderRange() {
  const r = S.range, el = $("range");
  if (!r || r.t1 <= r.t0) { el.hidden = true; return; }
  el.hidden = false;
  el.style.left = t2x(r.t0) + "px"; el.style.width = t2x(r.t1 - r.t0) + "px";
  const ln = r.tid && document.querySelector(`.lane[data-tid="${r.tid}"]`);
  el.classList.toggle("one", !!ln);
  if (ln) {
    const pr = el.offsetParent ? el.offsetParent.getBoundingClientRect().top : 0;
    el.style.top = (ln.getBoundingClientRect().top - pr) + "px"; el.style.height = ln.offsetHeight + "px"; el.style.bottom = "auto";
  } else { el.style.top = ""; el.style.height = ""; el.style.bottom = ""; }
  $("rangeLabel").textContent = `${tc(r.t0)} ~ ${tc(r.t1)} · ${secsText(r.t1 - r.t0)}`;
}

function renderInspector() { renderInspector0(); sndWaveDraw(); if (S.sel.size === 1) piLoad(findClip([...S.sel][0])[1]); }
function renderInspector0() {
  const body = $("insBody"), v = S.v;
  if (S.autoRefFor && !(S.sel.size === 1 && S.sel.has(S.autoRefFor))) S.autoRefFor = null;   // 다른 것을 고르면 다음에 다시 자동
  if (S.lv && !S.sel.size && !S.range) return lvInspector(body);
  if (S.gd && !S.sel.size && !S.range) return gdInspector(body);
  if (S.nfcSel && S.nfcSel.snd && !S.sel.size && !S.range) return sjInspector(body);
  if (S.nfcSel && !S.sel.size && !S.range) return nfcInspector(body);
  if (S.diagSel && S.ptab === "diag" && !S.sel.size && !S.range) return diagInspector(body);
  if (S.range && S.range.t1 > S.range.t0 && S.range.tid) return trackRangeInspector(body);
  if (S.range && S.range.t1 > S.range.t0) {
    $("insTitle").textContent = "고른 구간";
    body.innerHTML = `<div class="prop"><span class="k">시작</span><span class="v mono">${tc(S.range.t0)}</span>
      <span class="k">끝</span><span class="v mono">${tc(S.range.t1)}</span><span class="k">길이</span><span class="v">${secsText(S.range.t1 - S.range.t0)} · ${Math.round((S.range.t1 - S.range.t0) / F())}프레임</span></div>
      <div class="btnCol"><button data-cmd="delete"><kbd>Del</kbd>구간 지우기 (빈자리 남김)</button>
      <button data-cmd="ripple_delete"><kbd>Ctrl+Del</kbd>지우고 당겨 붙이기</button>
      <button data-cmd="silence"><kbd>Shift+S</kbd>${rangeMuted(S.range.t0, S.range.t1) ? "무음 풀기" : "소리만 무음으로"}</button>
      <button data-act="fillRange">${rangeMuted(S.range.t0, S.range.t1, null, "fill") ? "배경 소리 채우기 풀기" : "소리를 비슷한 배경 소리로 채우기"}</button>
      <button data-cmd="clear_marks"><kbd>Esc</kbd>구간 풀기</button></div>
      <div class="note">구간은 모든 트랙에 걸칩니다. 잠근 트랙은 바뀌지 않습니다. 소리 트랙 하나만 고르려면 그 소리 클립을 고른 뒤 눈금자를 Shift+끌기 하세요.</div>`;
    return;
  }
  if (S.mode === "sound") {
    const [tr, c] = S.sel.size === 1 ? findClip([...S.sel][0]) : [null, null];
    if (c && tr.kind === "audio" && c.media) {
      $("insTitle").textContent = "소리 클립 · " + c.name;
      body.innerHTML = soundValues(tr, c) + duckPanel(tr, c) + soundHtml(tr, c);
      return;
    }
    $("insTitle").textContent = "소리 작업";
    body.innerHTML = `<div class="note">소리 클립을 누르면 음량·페이드 값과 소리 손질(배경음악 없애기·구간 채우기)이 여기에 보입니다.</div><div class="btnCol"><button data-lvopen title="컷마다 소리 크기를 재서 얼마나 올리고 내릴지 제안합니다">컷마다 다른 음량 고르게 맞추기…</button></div>${soundValuesHelp()}`;
    return;
  }
  if (S.sel.size === 1) {
    const [tr, c] = findClip([...S.sel][0]);
    if (GX.isG(c)) return GX.inspector(c, tr);
    if (c) {
      const m = mediaOf(c.media);
      const fpsNote = m && m.fps && tr.kind === "video" && Math.abs(m.fps[0] / m.fps[1] - v.fps[0] / v.fps[1]) > 0.01
        ? `<div class="note"><b>프레임 정리</b> · ${m.conform ? esc(m.conform) : `이 영상은 ${Math.round(m.fps[0] / m.fps[1] * 100) / 100}fps입니다. 어느 프레임을 쓸지 뒤에서 살펴보고 ${base()}fps로 맞춘 사본을 만듭니다. 그동안은 원본으로 재생하고, 편집은 그대로 하셔도 됩니다.`}</div>` : "";
      $("insTitle").textContent = tr.kind === "audio" ? "소리 클립" : tr.kind === "text" ? "자막" : isImageClip(c) ? "이미지 클립" : "영상 클립";
      const pi = tr.kind === "video" ? punchHtml(c) : "", piTop = pi && punchOf(c);      // 펀치 인을 쓰는 클립은 조절 칸을 맨 위에
      body.innerHTML = `${piTop ? pi : ""}<div class="prop"><span class="k">이름</span><span class="v">${esc(c.name)}</span>
        <span class="k">트랙</span><span class="v">${esc(tr.name)}</span>
        <span class="k">위치</span><span class="v mono">${tc(c.start)} ~ ${tc(c.start + c.dur)}</span>
        <span class="k">길이</span><span class="v">${secsText(c.dur)} · ${Math.round(c.dur / F())}프레임</span>
        ${m && m.kind === "image" ? `<span class="k">원본</span><span class="v">이미지 ${m.size ? m.size.join("×") : ""}</span>
        <span class="k">화면 크기</span><span class="v mono">${xfOf(c).w}×${xfOf(c).h}</span>
        <span class="k">화면 위치</span><span class="v mono">${xfOf(c).x}, ${xfOf(c).y}</span>` : ""}
        ${m && m.kind !== "image" ? `<span class="k">원본 구간</span><span class="v mono">${tc(c.src_in)} ~ ${tc(c.src_in + c.dur)}</span>
        <span class="k">원본</span><span class="v">${m.size ? m.size.join("×") + " · " : ""}${m.fps ? Math.round(m.fps[0] / m.fps[1] * 100) / 100 + "fps · " : ""}${secsText(m.dur)}</span>` : ""}
        <span class="k">연결</span><span class="v">${c.link ? "영상과 소리가 함께 움직임" : "따로 움직임"}</span></div>
        ${fpsNote}${tr.kind === "video" ? (piTop ? "" : pi) + outfitHtml(c) : ""}${colorFxHtml(c)}${tr.kind === "audio" && c.media ? duckPanel(tr, c) + soundHtml(tr, c) : ""}
        ${m && m.kind === "image" ? `<div class="note">가운데 화면에서 이미지를 끌어 옮기고, 모서리를 끌어 크기를 바꿉니다 (Shift: 비율 무시).</div>${GX.imgPanel(c)}
        <div class="btnCol"><button data-act="xf_orig">원본 크기</button><button data-act="xf_fit">화면에 맞추기</button>
        <button data-act="xf_fill">화면 채우기 (넘치는 곳은 잘림)</button></div>` : ""}
        <div class="btnCol"><button data-cmd="split"><kbd>S</kbd>재생 위치에서 나누기</button>
        <button data-cmd="delete"><kbd>Del</kbd>지우기 (빈자리 남김)</button>
        <button data-cmd="ripple_delete"><kbd>Ctrl+Del</kbd>지우고 당겨 붙이기</button>
        <button data-act="toggleMute">${c.mute ? "다시 켜기" : (tr.kind === "audio" ? "이 클립 소리 끄기" : "이 클립 끄기")}</button>
        ${c.link ? '<button data-act="unlink">영상과 소리 연결 풀기</button>' : ""}</div>`;
      return;
    }
  }
  if (S.sel.size > 1) {
    $("insTitle").textContent = `클립 ${S.sel.size}개`;
    body.innerHTML = `<div class="btnCol"><button data-cmd="split"><kbd>S</kbd>재생 위치에서 나누기</button>
      <button data-cmd="delete"><kbd>Del</kbd>지우기</button><button data-cmd="ripple_delete"><kbd>Ctrl+Del</kbd>지우고 당겨 붙이기</button></div>${punchManyHtml()}`;
    return;
  }
  $("insTitle").textContent = "프로젝트";
  const n = allClips().length;
  body.innerHTML = `<div class="prop"><span class="k">초당 프레임</span><span class="v">${base()}fps</span>
    <span class="k">화면 크기</span><span class="v">${v.size.join("×")}</span>
    <span class="k">길이</span><span class="v">${tc(v.end)}</span><span class="k">클립</span><span class="v">${n}개</span>
    <span class="k">저장 위치</span><span class="v">${esc(v.path || "아직 저장하지 않음")}</span>
    <span class="k">재생 엔진</span><span class="v">${esc((S.engine || {}).state || "")}${S.engine && S.engine.detail ? ` <span class="mute">${esc(S.engine.detail)}</span>` : ""}</span></div>
    <button class="small" data-act="log" title="문제가 생겼을 때 editor.log 파일을 보내 주시면 원인을 찾을 수 있습니다">기록 폴더 열기</button>
    <h4>자주 쓰는 단축키</h4>
    <div class="keys"><kbd>S</kbd><span>재생 위치에서 나누기</span><kbd>Del</kbd><span>지우기</span>
    <kbd>Ctrl+Del</kbd><span>지우고 당겨 붙이기</span><kbd>Shift+S</kbd><span>구간 무음</span>
    <kbd>I / O</kbd><span>구간 시작 / 끝 (Shift+눈금자 끌기)</span><kbd>N</kbd><span>고른 미디어를 재생 위치에 갈라 끼우기</span><kbd>← →</kbd><span>1프레임 (Shift: 10프레임)</span>
    <kbd>↑ ↓</kbd><span>앞 / 뒤 편집점</span><kbd>Space</kbd><span>재생 · 멈춤</span>
    <kbd>Q / W</kbd><span>재생 위치 앞 / 뒤 잘라 내고 당기기</span><kbd>M</kbd><span>표시 남기기</span>
    <kbd>Ctrl+D</kbd><span>재생 위치 가까운 경계에 디졸브</span>
    <kbd>Ctrl+Z / Y</kbd><span>되돌리기 / 다시 하기</span></div>
    <div class="note">빈 곳 끌기 → 여러 클립 고르기 · 클립 끌어 다른 클립 위에 놓기 → 끼워 넣기(뒤 클립 밀림), <b>Ctrl</b>을 누르고 놓으면 덮어쓰기<br>
    가장자리 끌기 → 길이 바꾸기 · <b>Ctrl</b> → 뒤를 함께 밀고 당기기 · <b>Alt</b> → 영상과 소리 따로</div>
    <h4>캐시 (가벼운 사본·섞은 소리)</h4>
    <div class="prop"><span class="k">위치</span><span class="v">${esc(S.settings.cache_root || "")}</span></div>
    <div class="row" style="display:flex;gap:6px"><button class="small" data-act="cache">위치 바꾸기</button>
    <button class="small" data-act="logo">로고 선: ${(S.settings.logo || "red") === "red" ? "빨강" : "하양"}</button></div>
    <h4 class="aiH">영상 생성 (Higgsfield)</h4>
    <div class="prop"><span class="k">연결</span><span class="v">${S.hf ? S.hf.st === "ok" ? `연결됨${S.hf.credits != null ? ` · ${Math.round(S.hf.credits).toLocaleString("ko-KR")}크레딧` : ""}` : esc(S.hf.why || "연결되지 않음") : "아직 확인하지 않음"}</span></div>
    <button class="small" data-hf="set">연결 설정</button>
    <h4 class="aiH">AI API</h4>
    <div class="prop aiP"><span class="k">Claude</span><span class="v">${aiStatHtml("claude")}</span>
    <span class="k">ChatGPT</span><span class="v">${aiStatHtml("openai")}</span>
    <span class="k">검사에 쓸 AI</span><span class="v"><select id="aiUse" title="컷 검사·애매한 판단·프롬프트 쓰기·색감 추천에 쓸 AI">${Object.entries(AI_USE).map(([k, n]) => `<option value="${k}"${k === (S.settings.ai_use || "claude") ? " selected" : ""}>${n}</option>`).join("")}</select></span></div>
    ${aiUseNote()}
    <div id="aiFeats">${aiFeatsHtml()}</div>
    <div class="row" style="display:flex;gap:6px"><button class="small primary" data-act="ai_claude">Claude API 설정</button>
    <button class="small primary" data-act="ai_openai">ChatGPT API 설정</button></div>
    <div class="row" style="display:flex;gap:6px;margin-top:6px"><button class="small" data-act="ai_eval">AI 검사 시험</button></div>
    <h4>기록</h4>
    <div class="note">이음새에서 고르신 것과 성공한 프롬프트를 이 PC에만 모아 둡니다.</div>
    <button class="small" data-act="records">기록 관리</button>`;
}

// ── AI API 설정 (중간본 39) — Claude · ChatGPT. 키는 가려진 칸에서 바로 Windows 자격 증명 관리자로 ──
const CL_KEY = { pc: "이 PC에 기억됨", session: "켜 둔 동안만" };
const AI_USE = { claude: "Claude", openai: "ChatGPT", both: "둘 다 (Claude와 ChatGPT)" };
const AI_NAME = { claude: "Claude", openai: "ChatGPT" };
function aiUseNote() {
  const u = S.settings.ai_use || "claude", on = { claude: S.settings.claude_on, openai: S.settings.openai_on };
  const off = (u === "both" ? ["claude", "openai"] : [u]).filter(k => !on[k]).map(k => AI_NAME[k]);
  if (!off.length) return "";
  return `<div class="note" style="margin:6px 0">${off.join("·")} API가 꺼져 있어 ${u === "both" && off.length === 1 ? "켜진 쪽만 씁니다" : "AI 기능을 쓰지 않습니다"}.</div>`;
}
// 기능별 켬·끔과 모델 (중간본 42): 만들어진 기능만 나온다. 금액은 한 번 물을 때의 보통 값
function aiFeatsHtml() {
  const u = S.settings.ai_use || "claude", any = (u === "both" ? ["claude", "openai"] : [u]).some(k => S.settings[k + "_on"]);
  if (!any) return "";
  if (!S.feats) { aiFeatsLoad(); return ""; }
  return S.feats.map(f => `<div class="aifeat" title="${esc(f.tip)}"><label><input type="checkbox" data-featon="${f.id}"${f.on ? " checked" : ""}> ${esc(f.name)}</label>
    ${f.on ? f.pvs.map(p => `<div class="aifm">${f.pvs.length > 1 ? `<span>${esc(p.name)}</span>` : ""}<select data-featm="${f.id}" data-pv="${p.pv}" title="이 기능에 쓸 모델 — 금액은 ${esc(f.unit)}을 한 번 검사할 때">${p.models.map(m =>
      `<option value="${esc(m.id)}"${m.id === p.model ? " selected" : ""}>${esc(m.name)}${m.id === p.rec ? " (추천)" : ""} · ${m.usd == null ? "가격 미확인" : `약 $${m.usd < 0.01 ? m.usd.toFixed(3) : m.usd.toFixed(2)}`}</option>`).join("")}</select></div>`).join("") : ""}
  </div>`).join("");
}
function aiFeatsSet(r) {
  if (!r || !r.ok) { if (r && r.error) toast(r.error, { err: true }); return; }
  S.feats = r.feats; const el = $("aiFeats"); if (el) el.innerHTML = aiFeatsHtml();
}
function aiFeatsLoad() { if (S.featsBusy) return; S.featsBusy = true; api.ai_feats().then(r => { S.featsBusy = false; aiFeatsSet(r); }); }
document.addEventListener("change", e => {
  const d = e.target.dataset || {};
  if (d.featon) api.ai_feat_set(d.featon, e.target.checked).then(aiFeatsSet);
  else if (d.featm) api.ai_feat_set(d.featm, null, d.pv, e.target.value).then(aiFeatsSet);
});
// 켜짐 표시: 실제로 연결된 때만 연두색 (연결 확인은 모델 목록만 받아 본다)
S.ai = {};
function aiStat(pv) {
  if (!S.settings[pv + "_on"]) return { state: "off", text: "꺼짐", why: "" };
  const st = S.ai[pv];
  return st && st.state !== "off" ? st : { state: "wait", text: "연결 확인 중", why: "" };
}
function aiStatHtml(pv) {
  const st = aiStat(pv);
  return `<span class="aist" data-aist="${pv}" data-st="${st.state}"><i class="aidot"></i><b>${esc(st.text)}</b></span>`
    + `<span class="aiwhy" data-aiwhy="${pv}">${esc(st.why || "")}</span>`;
}
function aiStatPaint(pv) {                 // 칸 전체를 다시 그리지 않고 표시만 바꾼다
  const st = aiStat(pv);
  document.querySelectorAll(`[data-aist="${pv}"]`).forEach(e => { e.dataset.st = st.state; e.querySelector("b").textContent = st.text; });
  document.querySelectorAll(`[data-aiwhy="${pv}"]`).forEach(e => { e.textContent = st.why || ""; });
}
function clUsage(c) {
  const u = c.usage || {};
  return `이번 달 ${u.calls || 0}회 · 약 $${(u.usd || 0).toFixed(2)} / 한도 $${(+c.limit).toFixed(2)}`
    + (u.cached ? ` · 기억해 둔 답 ${u.cached}회` : "") + (u.fail ? ` · 실패 ${u.fail}회` : "");
}
function aiModelName(m) {
  return m.name + (m.price ? ` — 입력 $${m.price[0]} · 출력 $${m.price[1]}` : " — 새 모델, 가격 미확인")
    + (m.end ? " · 종료 예정" : "") + (m.gone ? " · 이 키로는 쓸 수 없음" : "");
}
function aiLimitHtml(c, limit) {
  const u = (c.usage || {}).usd || 0, p = limit > 0 ? Math.min(100, u / limit * 100) : 100;
  const full = u >= limit, near = !full && p >= 80;
  return `<div class="aibar ${full ? "full" : near ? "near" : ""}"><i style="width:${p.toFixed(1)}%"></i></div>
    <div class="aibarT">이번 달 약 $${u.toFixed(2)} 사용 · 한도 $${limit.toFixed(2)} (${Math.round(limit > 0 ? u / limit * 100 : 100)}%) · 남은 금액 $${Math.max(0, limit - u).toFixed(2)}</div>
    <div class="aibarN">${full ? "<b>한도를 다 썼습니다.</b> 위 칸에 더 큰 금액을 넣고 저장하면 바로 이어서 쓸 수 있습니다."
      : near ? "한도에 가까워졌습니다. 다 쓰면 AI 기능만 멈추고, 한도를 올리면 바로 이어집니다."
      : "다 쓰면 AI 기능만 멈춥니다. 한도를 올리면 바로 이어서 쓸 수 있고, 매달 1일에 0부터 다시 셉니다."}</div>`;
}
async function aiDialog(pv, opt = {}) {
  const r0 = await api.ai_state(pv);
  if (!r0 || !r0.ok) { toast((r0 && r0.error) || "API 설정을 열지 못했습니다", { err: true }); return; }
  let c = r0.ai, on = c.on, testing = false;
  const err = t => note(t, "bad");
  const note = (t, k) => { const e = $("clNote"); if (e) { e.textContent = t || ""; e.className = "ainote " + (k || ""); e.hidden = !t; } };
  const limitNow = () => { const v = parseFloat(($("clLimit") || {}).value); return isFinite(v) ? v : NaN; };
  const paint = () => {                       // 켬·끔 스위치, 안내, 한도 막대
    const sw = $("clOn"); if (!sw) return;
    sw.setAttribute("aria-checked", on ? "true" : "false");
    $("clOnT").textContent = !$("clAgree").hidden ? "켜기 전에 아래 안내를 확인해 주세요"
      : on !== c.on ? (on ? "'저장'을 누르면 켜집니다" : "'저장'을 누르면 꺼집니다") : on ? "켜짐 — AI 검사에 씁니다" : "꺼짐 — 아무것도 보내지 않습니다";
    const l = limitNow(); $("clBar").innerHTML = aiLimitHtml(c, isFinite(l) ? l : c.limit);
    const need = !c.on && !on && !!c.key;
    $("clHint").hidden = !need;
    $("clKeyT").innerHTML = c.key ? `${CL_KEY[c.key]} <span class="mono">····${esc(c.tail)}</span>` : "없음";
    const dirty = isDirty(); $("clDirty").hidden = !dirty;
  };
  const fill = () => {
    const sel = $("clModel"), cur = sel.value || c.model;
    sel.innerHTML = c.models.filter(m => !m.gone || m.id === c.model).map(m => `<option value="${esc(m.id)}">${esc(aiModelName(m))}</option>`).join("");
    sel.value = [...sel.options].some(o => o.value === cur) ? cur : c.model;
    $("clWhen").textContent = c.list_when ? `목록 받은 때 ${new Date(c.list_when * 1000).toLocaleDateString("ko-KR")}` : "아직 목록을 받지 않음";
  };
  const isDirty = () => !!$("clKey") && (!!$("clKey").value || on !== c.on || $("clModel").value !== c.model || limitNow() !== +c.limit);
  // 넣은 값을 모두 저장 (어느 버튼을 눌러도 같은 길) → 되면 true
  const save = async (turnOn) => {
    const key = $("clKey").value, rem = $("clRem").checked, model = $("clModel").value, limit = limitNow();
    if (turnOn) on = true;
    if (!isFinite(limit)) { err("한 달 한도에 숫자를 넣어 주세요."); return false; }
    if (key) {
      const k = await api.ai_key(pv, key, rem);
      if (!k.ok) { err(k.error); return false; }
      $("clKey").value = ""; c = k.ai;                   // 가려진 칸의 키를 화면에서 바로 지운다
    }
    if (on && !c.key) { on = c.on; paint(); err("키를 먼저 넣어 주세요."); return false; }
    let notice = c.notice;
    if (on && !notice) {
      if ($("clAgree").hidden) {                          // 처음 켤 때 한 번: 보내는 내용 안내 (같은 창 안에서)
        $("clAgree").hidden = false; paint(); $("clAgreeOk").focus();
        const yes = await new Promise(res => { $("clAgreeOk").onclick = () => res(true); $("clAgreeNo").onclick = () => res(false); });
        if (!$("clAgree")) return false;
        $("clAgree").hidden = true; notice = yes; if (!yes) on = false;
      } else return false;
    }
    const s = await api.ai_set(pv, { on, model, limit, notice });
    if (!$("clKey")) return false;
    if (!s.ok) { err(s.error); if (s.ai) { c = s.ai; on = c.on; } paint(); return false; }
    c = s.ai; on = c.on; S.settings = s.settings; S.ai[pv] = c.stat;
    renderInspector(); if (S.ptab === "diag") loadDiag();
    paint(); return true;
  };
  const html = `<h3>${esc(c.name)} API</h3>
    <div class="airow"><button id="clOn" class="aisw" role="switch" aria-label="${esc(c.name)} API 사용"><i></i></button><span id="clOnT"></span><span class="grow"></span>${aiStatHtml(pv)}</div>
    <div id="clHint" class="ainote warn">키는 연결됐지만 <b>아직 꺼져 있어</b> AI 검사를 하지 않습니다. <button id="clNow" class="small primary">지금 켜기</button></div>
    <div id="clAgree" class="ainote warn" hidden>${esc(c.notice_text)}
      <div class="row" style="display:flex;gap:6px;margin-top:8px"><button id="clAgreeNo" class="small">켜지 않기</button><button id="clAgreeOk" class="small primary">확인하고 켜기</button></div></div>
    <div class="prop" style="margin-top:12px"><span class="k">키</span><span class="v" id="clKeyT"></span>
    <span class="k">새 키</span><span class="v"><input id="clKey" type="password" autocomplete="off" spellcheck="false" placeholder="${c.key ? "바꿀 때만 넣으세요" : "발급받은 키를 붙여 넣으세요"}" style="width:100%">
      <label style="display:block;margin-top:5px"><input id="clRem" type="checkbox" ${c.remember_ok ? "checked" : "disabled"}> 이 PC에 기억하기 (Windows 자격 증명 관리자)</label></span>
    <span class="k">모델</span><span class="v"><select id="clModel" style="max-width:100%"></select>
      <span style="display:block;margin-top:5px" class="mute"><button id="clList" class="small">목록 새로 받기</button> <span id="clWhen"></span> · 가격은 백만 토큰당</span></span>
    <span class="k">한 달 한도</span><span class="v">$ <input id="clLimit" type="number" min="0" max="1000" step="1" value="${c.limit}" style="width:90px"><div id="clBar"></div></span></div>
    <div id="clNote" class="ainote" hidden></div>
    <div class="note" style="margin-top:8px">작게 줄인 정지 화면 몇 장과 측정 숫자만 보냅니다. 키는 프로젝트·설정·기록 파일에 남기지 않습니다.
      <span id="clDirty" style="color:var(--amber)" hidden><br>저장하지 않은 변경이 있습니다.</span></div>`;
  const pr = ask(html, [
    ["닫기", async (b, done) => {
      if (isDirty() && !b.dataset.sure) { note("저장하지 않은 변경이 있습니다. 저장하려면 '저장', 버리려면 '닫기'를 한 번 더 누르세요.", "warn"); b.dataset.sure = "1"; return; }
      done(null);
    }],
    ["키 지우기", async b => {
      if (!c.key) { err("지울 키가 없습니다."); return; }
      if (!b.dataset.sure) { note("Windows 자격 증명 관리자에서도 지웁니다. 지우려면 '키 지우기'를 한 번 더 누르세요.", "warn"); b.dataset.sure = "1"; return; }
      delete b.dataset.sure;
      const r = await api.ai_forget(pv); if (r.ok && $("clKey")) { c = r.ai; S.ai[pv] = c.stat; aiStatPaint(pv); paint(); note(`${c.name} API 키를 지웠습니다.`, "ok"); }
    }],
    ["연결 확인", async () => {
      if (testing || !(await save())) return;
      if (!c.key) { err("키를 먼저 넣어 주세요."); return; }
      testing = true; note("설정을 저장했습니다. 연결을 확인하는 중…", ""); api.ai_test(pv);
    }],
    ["저장", async (b, done) => {
      if (!(await save())) return;
      status(c.on ? `${c.name} API가 켜져 있습니다` : `${c.name} API 설정을 저장했습니다 (꺼짐)`);
      if (c.key && !c.on) { note("저장했습니다. 아직 꺼져 있어 AI 검사를 하지 않습니다.", "warn"); paint(); return; }
      done("saved");
    }, "primary"]]);
  fill(); paint();
  $("clOn").onclick = () => { on = !on; paint(); };
  $("clNow").onclick = async () => { if (await save(true)) note(c.on ? "켰습니다. 이제 AI 검사에 씁니다." : "", "ok"); };
  $("clList").onclick = async () => { note("모델 목록을 받는 중…"); const r = await api.ai_list(pv); if (!r.ok) err(r.error); };
  $("clKey").oninput = $("clModel").onchange = $("clLimit").oninput = () => {
    document.querySelectorAll("#mBtns [data-sure]").forEach(b => delete b.dataset.sure); paint();
  };
  if (opt.focus === "limit") { $("clLimit").focus(); $("clLimit").select(); }
  S.aiDlg = async e => {                       // 열려 있는 동안 오는 알림: 연결 확인 결과·모델 목록·상태
    if (e.pv !== pv || !$("clNote")) return false;
    if (e.type === "aitest" || e.type === "ailist" || (e.type === "ai" && e.ok)) {
      if (e.type === "aitest") testing = false;
      const r = await api.ai_state(pv);
      if (!$("clNote")) return true;
      if (r.ok) { c = r.ai; S.ai[pv] = c.stat; aiStatPaint(pv); fill(); paint(); }
      note(e.text + (e.type === "aitest" && e.ok && !c.on ? " 아직 꺼져 있으니 '지금 켜기'를 눌러 주세요." : ""), e.ok ? "ok" : "bad");
      return true;
    }
    return false;
  };
  const out = await pr;
  S.aiDlg = null; $("mBody").innerHTML = "";
  return out;
}
// ── AI 검사 시험 (중간본 40) — 시험 묶음으로 AI가 문제를 얼마나 잡는지 재 본다 ──
const EVAL_GROUP = { seam: "① 컷 연결 눈 검사", gen: "A 생성 결함 찾기", kind: "② 이어진 컷인지" };
async function aiEvalDialog() {
  for (;;) {
    const r = await api.aieval_info();
    if (!r || !r.ok) { toast((r && r.error) || "AI 검사 시험을 열지 못했습니다", { err: true }); return; }
    if (!r.loaded) {
      const act = await ask(`<h3>AI 검사 시험</h3><div class="note">받으신 시험 묶음을 푼 폴더(NFC_AI시험묶음3)를 골라 주세요.${r.why ? "<br>" + esc(r.why) : ""}</div>`,
        [["닫기", null], ["폴더 고르기", "pick", "primary"]]);
      if (act !== "pick") return;
      const p = await api.aieval_pick();
      if (!p.ok) toast(p.error, { err: true });
      if (!p.ok || p.picked) continue;
      return;
    }
    const ok = r.ais.filter(x => !x.why), bad = r.ais.filter(x => x.why);
    const html = `<h3>AI 검사 시험</h3>
      <div class="prop" style="grid-template-columns:150px 1fr">${Object.entries(r.counts).map(([g, n]) => `<span class="k">${EVAL_GROUP[g]}</span><span class="v">${n}곳</span>`).join("")}</div>
      ${ok.length ? `<h4 style="margin:12px 0 4px">시험할 모델 (여러 개를 고르면 나란히 비교합니다)</h4>
      <div class="aipick">${ok.map(x => x.models.map(m => `<label><input type="checkbox" data-ev="${x.pv}|${esc(m.id)}" data-usd="${m.usd}" ${m.pick ? "checked" : ""}> ${esc(x.name)} ${esc(m.name)}<span class="mute"> 약 $${m.usd.toFixed(2)}${m.known ? "" : " (가격 미확인)"}</span></label>`).join("")).join("")}</div>
      <div id="evSum" class="note" style="margin-top:8px"></div>` : ""}
      ${bad.map(x => `<div class="ainote warn">${esc(x.why.startsWith(x.name) ? x.why : x.name + " " + x.why)} <button class="small primary" data-evset="${x.pv}">설정 열기</button></div>`).join("")}
      <div class="note" style="margin-top:8px">시험 묶음의 장면을 실제 기능과 같은 방법으로 AI에게 보내 정답과 맞춰 봅니다. 이미 시험한 모델은 기억해 둔 답을 써서 비용이 들지 않습니다.
      '보고서 저장'으로 결과를 파일로 저장할 수 있습니다 (장면·키는 들어가지 않습니다).</div>`;
    const btns = [["닫기", null], ["폴더 바꾸기", "pick"]];
    if (r.last) btns.push(["지난 결과", "last"]);
    let picks = [];
    if (ok.length) btns.push(["시험 시작", (b, done) => { if (picks.length) done("run"); }, "primary"]);
    const pr = ask(html, btns);
    const sum = () => {
      const on = [...document.querySelectorAll("[data-ev]:checked")];
      picks = on.map(e => { const i = e.dataset.ev.indexOf("|"); return [e.dataset.ev.slice(0, i), e.dataset.ev.slice(i + 1)]; });
      const usd = on.reduce((t, e) => t + +e.dataset.usd, 0), left = Math.min(...ok.map(x => x.left));
      const e = $("evSum"); if (!e) return;
      e.innerHTML = picks.length ? `모델 ${picks.length}개 · 예상 비용 약 <b style="font-size:inherit">$${usd.toFixed(2)}</b> · 이번 달 남은 한도 $${left.toFixed(2)}${usd > left ? `<br><span style="color:var(--amber)">남은 한도보다 많습니다. 설정에서 한도를 올려 주세요.</span>` : ""}` : "시험할 모델을 하나 이상 골라 주세요.";
      $("mBtns").lastChild.disabled = !picks.length;
    };
    document.querySelectorAll("[data-ev]").forEach(e => { e.onchange = sum; });
    if (ok.length) sum();
    let setPv = null;
    document.querySelectorAll("[data-evset]").forEach(e => { e.onclick = () => { setPv = e.dataset.evset; $("mBtns").firstChild.click(); }; });
    const act = await pr;
    if (setPv) { await aiDialog(setPv); continue; }
    if (act === "pick") { const p = await api.aieval_pick(); if (!p.ok) toast(p.error, { err: true }); continue; }
    if (act === "last") return aiEvalResult();
    if (act !== "run") return;
    const g = await api.aieval_run(picks);
    if (!g.ok) { toast(g.error, { err: true }); return; }
    status("AI 검사 시험을 시작했습니다 — 끝나면 결과를 보여 드립니다");
    return;
  }
}
async function aiEvalResult() {
  const r = await api.aieval_result();
  if (!r || !r.ok || !r.has) { toast("시험 결과가 없습니다", { err: true }); return; }
  const html = `<h3>AI 검사 시험 결과</h3>
    <div class="note">${esc(r.when)} · 이번에 든 비용 약 $${r.usd.toFixed(2)} · ${Math.round(r.sec)}초</div>
    <table class="evtab"><tr><th></th>${r.table.head.map(h => `<th>${esc(h)}</th>`).join("")}</tr>
    ${r.table.rows.map(x => `<tr class="${x[x.length - 1] ? "b" : ""}">${x.slice(0, -1).map((c, i) => i ? `<td>${esc(c)}</td>` : `<th>${esc(c)}</th>`).join("")}</tr>`).join("")}</table>
    <h4 style="margin:10px 0 4px">틀린 곳</h4>
    <div class="mono" style="font-size:11.5px;line-height:1.5">${r.misses.length ? r.misses.map(esc).join("<br>") : "없음"}</div>`;
  $("modal").classList.add("wide");
  const act = await ask(html, [["닫기", null], ["보고서 저장", "save", "primary"]]);
  $("modal").classList.remove("wide");
  if (act !== "save") return;
  const s = await api.aieval_save();
  if (!s.ok) toast(s.error, { err: true });
  else if (s.saved) status(`보고서를 저장했습니다 (${s.name})`);
}
document.addEventListener("change", e => {
  if (e.target.id !== "aiUse") return;
  api.ai_set_use(e.target.value).then(r => { if (r.ok) { S.settings = r.settings; S.feats = null; renderInspector(); if (S.ptab === "diag") loadDiag(); status(`검사에 쓸 AI: ${AI_USE[S.settings.ai_use]}`); } });
});

function renderWelcome() {
  const w = $("welcome");
  if (hasClips()) { w.hidden = true; return; }
  w.hidden = false;
  const rec = (S.settings.recent || []).map(p => `<button data-open="${esc(p)}" title="${esc(p)}">${esc(p.split(/[\\/]/).pop())}<span class="mute"> · ${esc(p)}</span></button>`).join("");
  const rcv = S.recover.map(r => `<div class="recover"><b>지난번에 저장하지 않고 닫은 작업이 있습니다</b><br>
    <span class="mute">${esc(r.name)} · 클립 ${r.clips}개 · ${esc(r.time)}</span>
    <div class="row" style="justify-content:flex-start;margin-top:8px"><button class="primary" data-recover="${esc(r.path)}">이어서 하기</button>
    <button data-discard="${esc(r.path)}">버리기</button></div></div>`).join("");
  w.innerHTML = `${rcv}<h2>영상을 불러와 편집을 시작하세요</h2>
    <div class="mute">여러 개를 고르면 파일 이름 순서대로 이어 붙입니다</div>
    <div class="row"><button class="primary" data-act="import">영상 불러오기 (Ctrl+I)</button><button data-act="open">프로젝트 열기 (Ctrl+O)</button></div>
    ${rec ? `<div class="list"><h4>최근 프로젝트</h4>${rec}</div>` : ""}`;
}

function renderStatus() {
  const v = S.v;
  $("status").textContent = `${base()}fps · ${v.size.join("×")} · 클립 ${allClips().length}개 · 길이 ${tc(v.end)}`;
  $("hint").textContent = hasClips()
    ? "클립을 끌면 옮기기(Shift: 뒤까지 함께, Alt: 영상과 소리 따로) · 가장자리를 끌면 길이 조절(Ctrl: 뒤를 밀고 당김) · 빈 곳을 끌면 여러 개 고르기 · 구간: Shift+눈금자"
    : "";
}

// ── 재생 화면 위치 (재생 엔진 창을 칸에 맞춘다) ────────────
let layoutRaf = 0;
function sendLayout() {
  cancelAnimationFrame(layoutRaf);
  layoutRaf = requestAnimationFrame(() => {
    if (!S.v) return;
    const r = $("vbox").getBoundingClientRect();
    const r2 = $("vbox2").getBoundingClientRect();
    const free = !S.modal;                           // 질문 창이 열려 있으면 재생 화면을 숨긴다 (참·거짓만 — 빈 값이면 보이기로 읽힘)
    const show2 = !!S.settings.compare && !!S.v.cmp && S.v.cmp.mode !== "ref" && hasClips() && free && !S.cover && r2.width > 4;
    api.layout({ x: r.left + 1, y: r.top + 1, w: r.width - 2, h: r.height - 2, show: !!(hasClips() && free && !S.stage && !S.cover && !trimShown()) }, window.devicePixelRatio || 1,
               { x: r2.left + 1, y: r2.top + 1, w: r2.width - 2, h: r2.height - 2, show: show2 });
  });
}
new ResizeObserver(sendLayout).observe($("vbox"));
// 재생 화면은 재생 엔진이 프로그램 위에 따로 띄운 창이라 메뉴가 그 아래로 깔린다 →
// 메뉴가 영상 위로 펼쳐져 있는 동안만 재생 창을 숨기고, 그 자리에 지금 장면을 정지 화면으로 깔아 둔다.
function coverPlayer(on) {
  if (!!S.cover === !!on) return;
  S.cover = !!on;
  const vb = $("vbox");
  if (!on) { vb.style.backgroundImage = ""; sendLayout(); return; }
  if (S.coverSrc && S.coverT === S.pos) vb.style.backgroundImage = `url(${S.coverSrc})`;
  sendLayout();
  if (!hasClips() || (S.coverSrc && S.coverT === S.pos)) return;
  const t = S.pos;
  api.frame_image(t).then(r => {
    if (!r || !r.ok) return;
    S.coverSrc = r.src; S.coverT = t;
    if (S.cover) vb.style.backgroundImage = `url(${r.src})`;
  });
}
const overVideo = el => { const a = el.getBoundingClientRect(), b = $("vbox").getBoundingClientRect();
  return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top; };
window.addEventListener("resize", () => { sendLayout(); renderRuler(); });

// ── 알림 · 대화 상자 ──────────────────────────────────────
function toast(text, o = {}) {
  const el = document.createElement("div");
  el.className = "toast" + (o.err ? " err" : "") + (o.long ? " pass" : "");   // 알림만 하는 글은 클릭·끌기를 막지 않음
  if (o.tag) el.dataset.still = o.tag;
  el.innerHTML = `<span>${esc(text)}</span>`;
  if (o.undo) {
    const b = document.createElement("button"); b.textContent = "되돌리기";
    b.onclick = () => { api.undo().then(apply); el.remove(); };
    el.appendChild(b);
  }
  for (const x of o.buttons || []) {
    const b = document.createElement("button"); b.textContent = x.label;
    b.onclick = () => { el.remove(); x.fn(); };
    el.appendChild(b);
  }
  const tc = $("tcards");                                 // 진행 카드 칸은 늘 맨 아래, 알림은 그 위로 쌓인다
  if (tc && tc.parentNode === $("toasts")) $("toasts").insertBefore(el, tc); else $("toasts").appendChild(el);
  if (!o.sticky) setTimeout(() => el.remove(), o.buttons ? 12000 : o.long ? 10000 : o.undo ? 7000 : o.err ? 9000 : 4000);
}
let statusTimer = 0;
function status(text) {
  const s = $("status"), keep = s.textContent;
  s.textContent = text; clearTimeout(statusTimer);
  statusTimer = setTimeout(() => renderStatus(), 2500);
  return keep;
}
function ask(html, buttons) {        // buttons: [글, 값, 모양] — 값이 함수면 창을 닫지 않고 그 함수만 부른다
  return new Promise(res => {
    S.modal = true; sendLayout();
    $("mBody").innerHTML = html;
    $("mBtns").innerHTML = "";
    for (const [label, val, cls] of buttons) {
      const b = document.createElement("button"); b.textContent = label; if (cls) b.className = cls;
      b.onclick = typeof val === "function" ? () => val(b, v => { $("modal").hidden = true; S.modal = false; sendLayout(); res(v); })
        : () => { $("modal").hidden = true; S.modal = false; sendLayout(); res(val); };
      $("mBtns").appendChild(b);
    }
    $("modal").hidden = false;
    $("mBtns").lastChild.focus();
  });
}
const KIND_NAME = { cont: "이어짐", shot: "다른 숏", trans: "전환 효과" };
function seamWarn(x, kind, color) {
  // 앱이 확실하게 본 판단과 크게 다른 선택 (애매한 줄은 무엇을 골라도 안내하지 않음)
  if (!x.amb && x.prog && kind !== x.prog) {
    if (kind === "cont") return `앱은 '${KIND_NAME[x.prog]}'으로 봤습니다 — 화면 차이가 커서 이어지지 않을 수 있습니다. 안 되면 원본대로 붙이고, 디졸브·모핑은 자동으로 쓰지 않습니다.`;
    if (x.prog === "cont") return "앱은 '이어짐'으로 봤습니다 — 이어서 생성한 영상이면 겹친 동작이 남을 수 있습니다.";
  }
  if (kind === "trans" && color) return "흰·검은 전환 화면까지 색이 바뀔 수 있습니다.";
  return "";
}
// 컷 체크리스트는 따로 뜨는 보통 창 (중간본 29): 버튼으로 켜고 끔, 분석이 끝나면 저절로 (첫 확인 전 줄을 골라)
function openChecklist(opt = {}) {
  return api.checklist(true, opt.focus || null, !!opt.first).then(r => { if (r && r.ok) { S.v.cl_open = true; renderTop(); } else if (r) toast(r.error, { err: true }); });
}
function openChecklistSoon() {      // 불러온 영상 살펴보기(점검표) 같은 창이 열려 있으면 확인을 누른 뒤에 띄운다
  if (S.modal || S.diagAskQ) { clearTimeout(S.clSoonT); S.clSoonT = setTimeout(openChecklistSoon, 400); return; }
  openChecklist({ first: true });
}
function toggleChecklist() {
  return api.checklist(null).then(r => { if (r && r.ok) { S.v.cl_open = r.open; renderTop(); } else if (r) toast(r.error, { err: true }); });
}
async function confirmDiscard() {
  if (!S.v.dirty) return true;
  const a = await ask("<b>저장하지 않은 편집이 있습니다</b><br>지금 저장할까요?", [["취소", "cancel"], ["저장 안 함", "no"], ["저장", "yes", "primary"]]);
  if (a === "cancel") return false;
  if (a === "yes") { const r = await save(); return !!(r && r.saved); }
  return true;
}

// ── 프로젝트 ─────────────────────────────────────────────
async function importMedia() { await busy(() => api.import_media(null, true).then(r => { apply(r); if (r.ok && r.added) status(`영상 ${r.added}개를 불러왔습니다`); })); }
async function openProject(path = null) {
  if (!(await confirmDiscard())) return;
  const r = apply(await busy(() => api.open_project(path)));
  if (r.ok && r.missing && r.missing.length) toast(`파일을 찾을 수 없는 영상 ${r.missing.length}개 — 미디어 목록의 '파일 없음'을 눌러 다시 연결하세요`, { err: true });
  S.sel.clear(); S.range = null;
}
async function save(as = false) {
  const r = apply(await busy(() => api.save(as)));
  if (r.ok && r.saved) status("저장했습니다");
  return r;
}
async function newProject() {
  if (!(await confirmDiscard())) return;
  S.sel.clear(); S.range = null; apply(await api.new_project());
}

// ── 재생 ─────────────────────────────────────────────────
let seekRaf = 0, seekWant = null;
function seek(t, now = false) {
  S.pos = Math.max(0, Math.min(fsnap(t), S.v.end));
  renderPlayhead();
  seekWant = S.pos;
  if (now) { api.seek(S.pos); return; }
  if (!seekRaf) seekRaf = requestAnimationFrame(() => { seekRaf = 0; if (seekWant !== null) api.seek(seekWant); seekWant = null; });
}
function follow() {
  const sc = $("scroller"), x = t2x(S.pos);
  if (x > sc.scrollLeft + sc.clientWidth - 40 || x < sc.scrollLeft) sc.scrollLeft = Math.max(0, x - 120);
}
window.nfc = {
  onEvent(e) {
    if (!S.v) return;
    if (e.type === "pos" || e.type === "play") { trimPlayback(e); aroundPlayback(e); }
    if (e.type === "pos" && !S.scrub) { S.pos = Math.min(e.t, S.v.end); renderPlayhead(); if (S.playing) follow(); else if (S.stage || S.stageFor) updateStage(); }
    else if (e.type === "play") { S.playing = e.playing; renderPlayhead(); updateStage(); }
    else if (e.type === "gfx") GX.pump();
    else if (e.type === "media") { if (e.media_rev !== S.mediaRev) loadThumbs(); }
    else if (e.type === "error") toast(e.text, { err: true });
    else if (e.type === "refresh") api.state().then(r => { apply(r, { quiet: true }); if (S.nfcSel) loadNfc(); });
    else if (e.type === "layout") sendLayout();
    else if (e.type === "waves") loadWaves();
    else if (e.type === "sound") onSound(e.sound);
    else if (e.type === "parts") onParts(e.parts);
    else if (e.type === "tasks") onTasks(e.tasks);
    else if (e.type === "takes") onTakes(e);
    else if (e.type === "seek") onSeek(e);
    else if (e.type === "odfiles") odFiles(e.paths);
    else if (e.type === "diag") onDiag(e);
    else if (e.type === "gen") onGen(e);
    else if (e.type === "diag_ask") diagAsk(e);
    else if (e.type === "exported") toast(`${e.text}: ${e.path}`, { long: false, buttons: [{ label: "폴더 열기", fn: () => api.reveal_path(e.path) }] });
    else if (e.type === "canvas_click") canvasClick(e);
    else if (e.type === "comp") { S.compPending = e.pending || []; if (!S.playing) updateStage(); }
    else if (e.type === "jobs") { S.jobsBusy = !!e.busy; setLogo(); }       // 작업 글은 노캣 말풍선이 보여 준다
    else if (e.type === "status") status(e.text);
    else if (e.type === "toast") toast(e.text, e.err ? { err: true, long: true } : { undo: true });
    else if (e.type === "notice") toast(e.text, { long: true });
    else if (e.type === "aistat") { const was = (S.ai[e.pv] || {}).state; S.ai[e.pv] = e.stat; aiStatPaint(e.pv); if (e.stat.state === "ok" && was !== "send" && was !== "ok") aiFeatsLoad(); if (S.gd && e.stat.state !== was && !(((S.v.gen || {}).run || {}).busy)) { S.gd.rev = ""; if (!S.sel.size && !S.range) renderInspector(); } }
    else if (e.type === "aiseam") toast(e.text, { err: e.err, long: true, buttons: e.left ? [{ label: "컷 체크리스트 보기", fn: () => api.checklist(true) }] : undefined });
    else if (e.type === "ai" || e.type === "aitest" || e.type === "ailist") {        // 설정 창이 열려 있으면 그 안에, 아니면 알림으로
      Promise.resolve(S.aiDlg ? S.aiDlg(e) : false).then(done => { if (!done) toast((e.type === "ai" ? "" : AI_NAME[e.pv] + " API: ") + e.text, { err: !e.ok, long: true }); });
      if (S.ptab === "diag") loadDiag();
    }
    else if (e.type === "ailimit") toast(e.text, { buttons: [{ label: "한도 올리기", fn: () => aiDialog(e.pv, { focus: "limit" }) }] });
    else if (e.type === "aieval") { if (e.ok) aiEvalResult(); else toast("AI 검사 시험: " + e.text, { err: true, long: true }); }
    else if (e.type === "seam_still") stillToast(e);
    else if (e.type === "again") toast(e.names.length > 1 ? `이미 미디어 목록에 있는 영상 ${e.names.length}개입니다. 타임라인 끝에 한 번 더 넣을까요?` : `${e.names[0]}은(는) 이미 미디어 목록에 있습니다. 타임라인 끝에 한 번 더 넣을까요?`,
      { sticky: true, buttons: [{ label: "타임라인에 넣기", fn: () => api.add_to_timeline(e.ids, null).then(apply) }, { label: "그대로 두기", fn: () => {} }] });
    else if (e.type === "seam_table") openChecklistSoon();        // 분석이 끝나면 체크리스트 창을 저절로 (첫 확인 전 줄을 골라)
    else if (e.type === "cl") { if (S.v) { S.v.cl_open = !!e.open; renderTop(); } }
    else if (e.type === "goto") { seek(e.t, true); follow(); if (e.text) status(e.text); }   // 타임라인도 그 자리로 (재생 바가 화면 안에)
    else if (e.type === "seam_fail") toast(e.text, { long: true, buttons: [...(e.remake ? [{ label: "연결 컷 생성…", fn: () => openOrder("link", [e.left, e.right]) }] : []), { label: "컷 연결 보기", fn: () => openNfc(e.left, e.right) }] });
    else if (e.type === "seam_ask") askToast(e.pairs);
    else if (e.type === "seams") { api.state().then(r => { apply(r, { quiet: true }); if (S.nfcSel) loadNfc(); }); }
    else if (e.type === "engine") { S.engine = { state: e.state, detail: e.detail }; if (!S.sel.size && !S.range) renderInspector(); }
  },
};

// ── 맨 위 글자 메뉴 (파일 · 편집 · 수정 · 보기 · 컷 연결 · 도움말) ─────
const LATER = "다음 단계에서 열립니다";
function selOne() { return S.sel.size === 1 ? findClip([...S.sel][0])[1] : null; }
const MENUS = {
  file: [["새 프로젝트", "Ctrl+N", () => newProject()], ["열기…", "Ctrl+O", () => openProject()], null,
    ["저장", "Ctrl+S", () => save(false)], ["다른 이름으로 저장…", "", () => save(true)], null,
    ["영상 불러오기…", "Ctrl+I", () => importMedia()], ["내보내기…", "Ctrl+E", () => exportAsk(), hasClips],
    ["기록 관리…", "", () => openRec()], ["프롬프트 사전…", "", () => openDict()], null,
    ["기록 폴더 열기", "", () => api.reveal_log()]],
  edit: [["되돌리기", "Ctrl+Z", () => CMD.undo(), () => S.v && S.v.undo], ["다시 하기", "Ctrl+Y", () => CMD.redo(), () => S.v && S.v.redo], null,
    ["잘라내기", "Ctrl+X", null, LATER], ["복사", "Ctrl+C", null, LATER], ["붙이기", "Ctrl+V", null, LATER], null,
    ["지우기 (빈자리 남김)", "Delete", () => CMD.delete(), hasClips], ["지우고 당겨 붙이기", "Ctrl+Delete", () => CMD.ripple_delete(), hasClips], null,
    ["모두 고르기", "Ctrl+A", () => CMD.select_all(), hasClips], ["고른 것·구간 풀기", "Esc", () => CMD.clear_marks(), hasClips]],
  modify: [["재생 위치에서 나누기", "S", () => CMD.split(), hasClips], ["모든 트랙 나누기", "Ctrl+Shift+S", () => CMD.split_all(), hasClips],
    ["갈라 끼워 넣기", "N", () => CMD.insert_media()], null,
    ["구간 시작", "I", () => CMD.mark_in(), hasClips], ["구간 끝", "O", () => CMD.mark_out(), hasClips], ["구간 무음", "Shift+S", () => CMD.silence(), hasClips], null,
    ["전환 넣기 (디졸브)", "Ctrl+D", () => CMD.add_transition(), hasClips],
    ["트림 화면 (컷 앞뒤를 한 프레임씩)", "T", () => CMD.trim_view(), hasClips], null,
    ["펀치 인: 120% 확대", "", () => punchAdd(punchIds(), "hold"), () => punchIds().length > 0],
    ["펀치 인: 서서히 당겨 들어가기", "", () => punchAdd(punchIds(), "in"), () => punchIds().length > 0],
    ["재생 위치에서 나누고 뒤를 확대", "", () => punchCut(), hasClips], null,
    ["컷마다 다른 음량 고르게 맞추기…", "", () => lvOpen(), hasClips],
    ["생성 결함 찾기 (AI)…", "", () => gdOpen(outfitIds()), hasClips],
    ["연결 컷 생성… (다음 컷과의 사이)", "", () => { const c = selOne(); openOrder("link", [c.id, odNext(c).id]); }, () => outfitIds().length === 1 && !!selOne() && !!odNext(selOne())],
    ["이 컷 다시 만들기…", "", () => openOrder("redo", outfitIds()), () => outfitIds().length === 1],
    ["배경음악 없애기", "", () => setNobgm(selSoundIds(), nobgmDefault()), () => selSoundIds().length > 0],
    ["구간을 배경 소리로 채우기", "", () => fillRange(), () => !!(S.range && S.range.t1 > S.range.t0)], null,
    ["색감 기준으로 정하기", "", () => { const c = selOne(); S.colorRef = c.id; status("색감 기준을 정했습니다. 맞출 클립을 고르고 '색감만 맞추기'를 누르세요"); }, () => !!selOne()],
    ["색감만 맞추기", "", () => { const c = selOne(); api.color_match(c.id, S.colorRef, 1).then(r => { apply(r); if (r.ok) status("색감을 맞추는 중입니다. 끝나면 바로 적용합니다"); }); },
      () => !!selOne() && S.colorRef && S.colorRef !== [...S.sel][0]],
    ["옷 색만 맞추기…", "", () => openOutfit(outfitIds()), () => outfitIds().length > 0]],
  view: [["비교 화면", "", () => $("bCompare").click(), null, () => !!S.settings.compare],
    ["속성 패널 보기", "", () => { S.sel.clear(); S.selSeam = null; renderTimeline(); renderInspector(); }], null,
    ["타임라인 넓게", "Ctrl+=", () => CMD.zoom_in()], ["타임라인 좁게", "Ctrl+-", () => CMD.zoom_out()], ["전체 보기", "Shift+Z", () => CMD.zoom_fit(), hasClips], null,
    ["가장자리에 붙기", "", () => $("bSnap").click(), null, () => !!S.snap]],
  seam: [["컷 체크리스트 열기", "", () => openChecklist(), () => S.v && S.v.seam_total]],
  help: [["단축키 보기", "", () => { S.sel.clear(); S.selSeam = null; renderTimeline(); renderInspector(); }], ["기록 폴더 열기", "", () => api.reveal_log()], null,
    ["NO FRAME CAT 정보", "", () => toast(`NO FRAME CAT — AI 영화 편집 (편집 미리보기 중간본 ${S.v.build})`)]],
};
let menuOpen = null;
function showTopMenu(name) {
  const pop = $("menuPop"), btn = document.querySelector(`.mtop[data-menu="${name}"]`);
  document.querySelectorAll(".mtop").forEach(b => b.classList.toggle("open", b === btn));
  pop.innerHTML = MENUS[name].map((it, i) => {
    if (!it) return '<div class="msep"></div>';
    const [label, key, fn, en, chk] = it;
    const later = typeof en === "string";
    const ok = fn && !later && (typeof en !== "function" || !!en());
    return `<button class="mi${chk && chk() ? " chk" : ""}" data-mi="${i}"${ok ? "" : " disabled"}${later ? ` title="${en}"` : ""}>
      <span class="mck">${chk ? (chk() ? "✓" : "") : ""}</span><span class="ml">${label}</span><span class="mk">${later ? "다음 단계" : key}</span></button>`;
  }).join("");
  const r = btn.getBoundingClientRect();
  pop.style.top = r.bottom + "px"; pop.style.left = r.left + "px"; pop.hidden = false;
  // Camtasia처럼 메뉴가 왼쪽 미디어 칸 안에서 펼쳐지게 (영상 칸에 걸치지 않게) — 오른쪽 메뉴는 왼쪽으로 당긴다
  const edge = $("vbox").getBoundingClientRect().left - 6, w = pop.getBoundingClientRect().width;
  if (r.left + w > edge) pop.style.left = Math.max(4, edge - w) + "px";
  menuOpen = name;
  coverPlayer(overVideo(pop));
}
function hideTopMenu() { $("menuPop").hidden = true; menuOpen = null; if (!$("ctxmenu")) coverPlayer(false); document.querySelectorAll(".mtop.open").forEach(b => b.classList.remove("open")); }
function initMenus() {
  document.querySelectorAll(".mtop").forEach(b => {
    b.addEventListener("mousedown", e => { e.preventDefault(); menuOpen === b.dataset.menu ? hideTopMenu() : showTopMenu(b.dataset.menu); });
    b.addEventListener("mouseenter", () => { if (menuOpen && menuOpen !== b.dataset.menu) showTopMenu(b.dataset.menu); });
  });
  $("menuPop").addEventListener("click", e => {
    const it = e.target.closest(".mi"); if (!it || it.disabled) return;
    const f = MENUS[menuOpen][+it.dataset.mi][2]; hideTopMenu(); f();
  });
  document.addEventListener("mousedown", e => { if (menuOpen && !e.target.closest("#menuPop, .mtop")) hideTopMenu(); }, true);
  document.addEventListener("keydown", e => { if (menuOpen && e.key === "Escape") { hideTopMenu(); e.stopPropagation(); } }, true);
}

// ── 명령 (단축키 · 단추가 함께 쓴다) ──────────────────────
function editPoints() {
  const s = new Set([0, S.v.end]);
  for (const [, c] of allClips()) { s.add(c.start); s.add(c.start + c.dur); }
  return [...s].sort((a, b) => a - b);
}
function clipAtPlayhead() {
  if (S.sel.size === 1) return findClip([...S.sel][0])[1];
  for (const tr of trackOrder()) if (tr.kind === "video" && !tr.hide)
    for (const c of tr.clips) if (c.start <= S.pos && S.pos < c.start + c.dur) return c;
  return null;
}
function selIds() { return [...S.sel]; }
function needSomething() { toast("먼저 클립을 누르거나, 빈 곳을 끌어 구간을 고르세요"); }

const CMD = {
  split() { const kw = { t: S.pos }; if (S.sel.size) kw.clip_ids = selIds(); doOp("split", kw); },
  split_all() { doOp("split", { t: S.pos }); },
  delete() {
    if (S.focus === "pool") return S.ptab !== "media" ? undefined : S.poolSel.size ? removeMedia(poolIds()) : toast("지울 미디어를 먼저 고르세요");
    if (S.selSeam) { const id = S.selSeam; S.selSeam = null; return doOp("remove_seam", { seam_id: id }); }
    if (S.range) { const r = S.range; S.range = null; return doOp("delete_range", Object.assign({ t0: r.t0, t1: r.t1 }, r.tid ? { track_ids: [r.tid] } : {})); }
    if (GX.dropPoint()) return;                            // 이동 경로에서 점을 골라 두었으면 점만
    if (S.sel.size) return doOp("delete_clips", { clip_ids: selIds() });
    needSomething();
  },
  ripple_delete() {
    if (S.range) { const r = S.range; S.range = null; return doOp("delete_range", { t0: r.t0, t1: r.t1, ripple: true }); }
    if (S.sel.size) return doOp("ripple_delete_clips", { clip_ids: selIds() });
    needSomething();
  },
  silence() {
    // 이미 무음인 구간을 다시 고르고 Shift+S → 무음 풀기 (일부만 고르면 그 부분만)
    if (S.range) {
      const tid = S.range.tid || null, off = rangeMuted(S.range.t0, S.range.t1, null, "mute", tid);
      return doOp(off ? "unsilence" : "silence", Object.assign({ t0: S.range.t0, t1: S.range.t1 }, tid ? { track_ids: [tid] } : {})).then(r => { if (r && r.ok) status(off ? "무음을 풀었습니다" : "무음으로 만들었습니다 (같은 구간에서 Shift+S를 다시 누르면 풀립니다)"); });
    }
    if (S.sel.size) {
      const ids = partners(S.sel), steps = [];
      const auds = allClips().filter(([tr, c]) => ids.has(c.id) && tr.kind === "audio");
      const off = auds.length && auds.every(([, c]) => rangeMuted(c.start, c.start + c.dur, new Set([c.id])));
      for (const [tr, c] of auds)
        steps.push([off ? "unsilence" : "silence", { t0: c.start, t1: c.start + c.dur, track_ids: [tr.id] }]);
      if (steps.length) return api.batch(steps, off ? "무음 풀기" : "무음으로").then(apply);
    }
    needSomething();
  },
  undo() { api.undo().then(apply); },
  redo() { api.redo().then(apply); },
  save() { save(false); },
  export() { exportAsk(); },
  copy() { toast("복사·붙여넣기는 다음 단계에서 넣습니다"); }, cut() { CMD.copy(); }, paste() { CMD.copy(); },
  play_pause() {
    if (S.stage && !S.playing) { S.stage = null; $("stage").hidden = true; sendLayout(); }
    api.play(null).then(r => { if (r && r.ok) { S.playing = r.playing; renderPlayhead(); updateStage(); } });
  },
  "step_-1"() { api.step(-1); }, "step_+1"() { api.step(1); },
  "step_-10"() { api.step(-10); }, "step_+10"() { api.step(10); },
  mark_in() { const t1 = S.range ? S.range.t1 : S.v.end; S.range = { t0: S.pos, t1: Math.max(t1, S.pos + F()) }; renderRange(); renderInspector(); },
  mark_out() { const t0 = S.range ? S.range.t0 : 0; S.range = { t0: Math.min(t0, S.pos - F()), t1: S.pos }; if (S.range.t0 < 0) S.range.t0 = 0; renderRange(); renderInspector(); },
  clear_marks() { if (S.poolSel.size) poolPick([]); S.lv = S.gd = null; if (S.nfcSel && S.nfcSel.snd) S.nfcSel = null; S.range = null; S.sel.clear(); S.selSeam = null; renderTimeline(); renderInspector(); },
  add_transition() {
    // 재생 위치에서 가장 가까운 경계에 디졸브 (맨 앞·맨 뒤면 페이드)
    const sc = $("scroller").getBoundingClientRect();
    const tg = trTarget(sc.left + t2x(S.pos) - $("scroller").scrollLeft, -1);
    dropTransition("tr_dissolve", tg);
  },
  shuttle_back() { api.play(false); seek(S.pos - TPS(), true); },
  shuttle_stop() { api.play(false); },
  shuttle_forward() { api.play(true); },
  prev_edit() { const p = editPoints().filter(t => t < S.pos); if (p.length) seek(p[p.length - 1], true); },
  next_edit() { const p = editPoints().find(t => t > S.pos); if (p !== undefined) seek(p, true); },
  go_start() { seek(0, true); follow(); }, go_end() { seek(S.v.end, true); follow(); },
  ripple_trim_in_to_playhead() {
    const c = clipAtPlayhead(); if (!c) return needSomething();
    const start = c.start;
    doOp("trim", { clip_id: c.id, edge: "in", t: S.pos, ripple: true }).then(r => { if (r.ok) seek(start, true); });
  },
  ripple_trim_out_to_playhead() { const c = clipAtPlayhead(); if (!c) return needSomething(); doOp("trim", { clip_id: c.id, edge: "out", t: S.pos, ripple: true }); },
  add_marker() {
    if (S.v.markers.some(m => m.t === S.pos)) return;
    doOp("set_markers", { markers: [...S.v.markers, { t: S.pos }].sort((a, b) => a.t - b.t) });
  },
  trim_view() { S.trim ? closeTrim() : openTrim(); },
  insert_media() {
    const ids = poolIds(), kind = groupKind(ids);
    if (!ids.length) return toast("미디어 목록에서 넣을 영상을 먼저 눌러 고르세요");
    if (kind === "image") {
      const before = clipIds();
      return api.add_to_timeline(ids, S.pos, null, false).then(r => { apply(r); selectNewImage(r, before); if (r.ok) status("재생 위치에서 영상 위로 이미지를 겹쳐 넣었습니다"); });
    }
    if (kind === "audio") return addSound(ids, S.pos, null);
    api.add_to_timeline(ids, S.pos, null, true).then(r => { apply(r); if (r.ok) status("재생 위치에 갈라 끼워 넣었습니다"); });
  },
  zoom_in() { zoomTo(S.pps * 1.5); }, zoom_out() { zoomTo(S.pps / 1.5); },
  zoom_fit() { const w = $("scroller").clientWidth - 40; zoomTo(S.v.end ? w / (S.v.end / TPS()) : 60, 0); },
  import: importMedia, open: () => openProject(), new: newProject,
  select_all() {
    if (S.focus === "pool" && S.ptab === "media") return poolPick(S.v.media.map(m => m.id));
    S.sel = new Set(allClips().map(([, c]) => c.id)); renderTimeline(); renderInspector(); },
};
const EXTRA_KEYS = { "Ctrl+O": "open", "Ctrl+I": "import", "Ctrl+N": "new", "Escape": "clear_marks", "Backspace": "delete",
  "Ctrl+Backspace": "ripple_delete", "Ctrl+A": "select_all", "Ctrl+Shift+S": "split_all" };

function keyName(e) {
  const map = { " ": "Space", ArrowLeft: "Left", ArrowRight: "Right", ArrowUp: "Up", ArrowDown: "Down", Esc: "Escape" };
  let k = map[e.key] || e.key;
  if (k.length === 1) k = k.toUpperCase();
  if (k === "+") k = "=";
  return (e.ctrlKey || e.metaKey ? "Ctrl+" : "") + (e.shiftKey ? "Shift+" : "") + (e.altKey ? "Alt+" : "") + k;
}
document.addEventListener("keydown", e => {
  if (S.pick && !e.ctrlKey && !e.altKey && /^[abc]$|^Key[ABC]$/i.test(e.code || e.key)) { const x = S.pick.v.items.find(i => i.id === (e.code || e.key).slice(-1).toUpperCase()); if (x) { e.preventDefault(); return pkShow(x.vi); } }
  if (S.modal) { if (e.key === "Escape") S.dic ? closeDict() : S.outfit ? closeOutfit() : S.order ? closeOrder() : S.pick ? closePick() : $("mBtns").firstChild.click(); return; }
  if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) return;
  const name = keyName(e);
  if (trimShown() && trimKey(name)) return e.preventDefault();
  const cmd = name === "Ctrl+Shift+S" ? "split_all" : (S.keys[name] || EXTRA_KEYS[name]);
  if (cmd && CMD[cmd]) {
    e.preventDefault();
    if (!hasClips() && !["import", "open", "new", "undo", "redo", "save", "insert_media"].includes(cmd) && !(["delete", "select_all", "clear_marks"].includes(cmd) && S.focus === "pool")) return;
    CMD[cmd]();
  }
});

// ── 확대 ─────────────────────────────────────────────────
const PPS_MIN = 2, PPS_MAX = 900;
function zoomTo(pps, anchorX = null) {
  const sc = $("scroller");
  pps = Math.max(PPS_MIN, Math.min(PPS_MAX, pps));
  const ax = anchorX === null ? t2x(S.pos) - sc.scrollLeft : anchorX;
  const t = (sc.scrollLeft + ax) / S.pps;
  S.pps = pps;
  $("zoom").value = Math.round(Math.log(pps / PPS_MIN) / Math.log(PPS_MAX / PPS_MIN) * 1000); $("zoom").style.setProperty("--p", $("zoom").value / 1000);
  renderTimeline();
  sc.scrollLeft = Math.max(0, t * pps - ax);
  renderRuler();
}
$("zoom").addEventListener("input", e => zoomTo(PPS_MIN * Math.pow(PPS_MAX / PPS_MIN, e.target.value / 1000)));
// 휠: 트랙 위아래 (트랙이 다 보이면 좌우) · Shift+휠: 좌우 · Ctrl+휠: 확대·축소. 왼쪽 이름 칸 위에서도 같다 (중간본 63-1)
for (const box of [$("scroller"), $("heads")]) box.addEventListener("wheel", e => {
  const sc = $("scroller"), d = e.deltaY || e.deltaX;
  if (e.ctrlKey) { e.preventDefault(); zoomTo(S.pps * (d < 0 ? 1.2 : 1 / 1.2), box === sc ? e.clientX - sc.getBoundingClientRect().left : null); }
  else if (e.shiftKey) { e.preventDefault(); sc.scrollLeft += d; }
  else if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { e.preventDefault(); sc[sc.scrollHeight - sc.clientHeight > 1 ? "scrollTop" : "scrollLeft"] += e.deltaY; }
  else if (box !== sc) { e.preventDefault(); sc.scrollLeft += e.deltaX; }
}, { passive: false });
$("scroller").addEventListener("scroll", () => {
  const sc = $("scroller"), H = sc.scrollHeight - sc.clientHeight; if (H === S.tlH) S.tlBot = H - sc.scrollTop;
  $("headList").scrollTop = sc.scrollTop; renderRuler();
});

// ── 마우스: 타임라인 ─────────────────────────────────────
function tAt(clientX) { const sc = $("scroller"); return Math.max(0, x2t(clientX - sc.getBoundingClientRect().left + sc.scrollLeft)); }
function snapTargets(exclude) {
  const out = [0, S.pos];
  if (S.range) out.push(S.range.t0, S.range.t1);
  for (const m of S.v.markers) out.push(m.t);
  for (const [, c] of allClips()) if (!exclude.has(c.id)) out.push(c.start, c.start + c.dur);
  return out;
}
function snapTo(t, targets, noSnap) {
  if (S.snap && !noSnap) {
    let best = null, bd = SNAP_PX / S.pps * TPS();
    for (const x of targets) { const d = Math.abs(x - t); if (d < bd) { bd = d; best = x; } }
    if (best !== null) { showSnap(best); return best; }
  }
  hideSnap();
  return fsnap(t);
}
function showSnap(t) {
  let el = document.querySelector(".snapline");
  if (!el) { el = document.createElement("div"); el.className = "snapline"; $("content").appendChild(el); }
  el.style.left = t2x(t) + "px";
}
function hideSnap() { const el = document.querySelector(".snapline"); if (el) el.remove(); }

$("scroller").addEventListener("pointerdown", e => {
  if (e.button !== 0 || !S.v || !hasClips()) return;
  if (e.target.closest("#ruler, #range .rh, .phHead, #tlEmpty")) return;
  if (e.clientY - $("scroller").getBoundingClientRect().top > $("scroller").clientHeight) return;   // 가로 스크롤 막대
  const band = e.target.closest(".trband:not(.ghost)");
  if (band) {
    $("scroller").setPointerCapture(e.pointerId);
    const x = S.v.seams.find(y => y.id === band.dataset.sid); if (!x) return;
    const [tr] = findClip(x.left || x.right);
    S.selSeam = x.id; S.sel.clear(); S.range = null;
    if (e.target.classList.contains("bh")) {
      if (tr && tr.lock) { toast("잠긴 트랙입니다. 트랙 머리의 자물쇠를 눌러 풀어 주세요"); return; }
      S.drag = { type: x.kind === "xfade" ? "xfband" : "band", seam: x, edge: e.target.classList.contains("l") ? "l" : "r", x0: e.clientX, y0: e.clientY, moved: false };
    }
    renderTimeline(); renderInspector();
    status(x.kind === "xfade" ? `소리 겹쳐 잇기 ${secsText(x.p.len)} · Delete로 풀기 · 양 끝을 끌어 길이 조절` : `${TR_NAMES[x.kind]} · Delete로 지우기 · 양 끝을 끌어 타이밍 조절`);
    return;
  }
  const nb = e.target.closest(".nfcb");
  if (nb) { if (nb.dataset.pend) openChecklist({ focus: [nb.dataset.nl, nb.dataset.nr] }); else openNfc(nb.dataset.nl, nb.dataset.nr); return; }
  if (S.selSeam) { S.selSeam = null; }
  if (S.nfcSel) { S.nfcSel = null; S.nfcD = null; }
  const vh = e.target.closest(".clip .vol, .clip .fdot, .clip .vpt");
  if (vh) {
    const ce = vh.closest(".clip"), [tr, c] = findClip(ce.dataset.cid);
    if (tr.lock) { toast("잠긴 트랙입니다. 트랙 머리의 자물쇠를 눌러 풀어 주세요"); return; }
    const kind = vh.classList.contains("vpt") ? "vpt" : vh.classList.contains("vol") ? "vol" : "fade", now = Date.now();
    if (kind === "vol" && S.lastVol && S.lastVol.id === c.id && now - S.lastVol.t < 400 && Math.abs(e.clientX - S.lastVol.x) < 6) {
      S.lastVol = null; addVolPoint(c, e.clientX); return;                              // 두 번 누르면 점
    }
    S.lastVol = kind === "vol" ? { id: c.id, t: now, x: e.clientX } : null;
    $("scroller").setPointerCapture(e.pointerId);
    if (!partners(S.sel).has(c.id)) { S.sel = new Set([c.id]); S.range = null; }
    S.drag = { type: kind, side: vh.classList.contains("l") ? "l" : "r", i: +vh.dataset.i, c, ce, x0: e.clientX, y0: e.clientY, moved: false, ...volGrab(kind, c, ce, e, +vh.dataset.i) };
    for (const x of document.querySelectorAll(".clip")) x.classList.toggle("sel", S.sel.has(x.dataset.cid));
    return;
  }
  if (e.target.closest(".dkb")) return;                            // 낮춤 표시: 눌러서 메뉴
  const clipEl = e.target.closest(".clip");
  const laneEl = e.target.closest(".lane") || (e.target.closest("#content, #scroller") ? true : null);
  $("scroller").setPointerCapture(e.pointerId);
  if (clipEl) {
    const id = clipEl.dataset.cid, [tr, c] = findClip(id);
    if (tr.lock) { toast("잠긴 트랙입니다. 트랙 머리의 자물쇠를 눌러 풀어 주세요"); return; }
    if (e.target.classList.contains("edge")) {
      S.drag = { type: "trim", id, edge: e.target.classList.contains("l") ? "in" : "out", x0: e.clientX, c, alt: e.altKey, ctrl: e.ctrlKey, moved: false };
      if (!S.sel.has(id)) { S.sel = new Set([id]); renderTimeline(); renderInspector(); }
      return;
    }
    // 어디를 잡아도 옮기기. Shift·Ctrl은 누르기만 하면 여러 개 고르기, 끌면 '뒤까지 함께'·'덮어쓰기'
    const multi = e.shiftKey || e.ctrlKey;
    if (!multi && !S.sel.has(id)) S.sel = new Set([id]);
    S.range = null;
    if (!multi) { renderTimeline(); renderInspector(); }
    S.drag = { type: "move", id, toggle: multi, x0: e.clientX, y0: e.clientY, sl0: $("scroller").scrollLeft, moved: false, dt: 0,
               seek: tr.kind === "audio" && !multi && e.clientY - clipEl.getBoundingClientRect().top > 17 };
    return;
  }
  if (laneEl) {
    const cr = $("content").getBoundingClientRect();
    S.drag = { type: "box", x0: e.clientX, y0: e.clientY, cx: e.clientX - cr.left, cy: e.clientY - cr.top, moved: false,
               shift: e.shiftKey, base: e.shiftKey ? new Set(S.sel) : new Set() };
  }
});

window.addEventListener("pointermove", e => {
  const d = S.drag; if (!d) return;
  if (!d.moved && Math.abs(e.clientX - d.x0) < 3 && (!["move", "box", "vol", "vpt"].includes(d.type) || Math.abs(e.clientY - d.y0) < 3)) return;
  if (!d.moved && d.type === "vol" && Math.abs(e.clientX - d.x0) > Math.abs(e.clientY - d.y0)) {      // 음량선을 잡았어도 옆으로 끌면 옮기기
    Object.assign(d, { type: "move", id: d.c.id, sl0: $("scroller").scrollLeft, dt: 0 }); S.lastVol = null;
    if (!S.sel.has(d.id)) S.sel = new Set([d.id]);
  }
  d.moved = true;
  if (d.type === "move") { dragMove(e, d); edgeScroll(e, d); }
  else if (d.type === "trim") dragTrim(e, d);
  else if (d.type === "box") dragBox(e, d);
  else if (d.type === "band") dragBand(e, d);
  else if (d.type === "vol" || d.type === "vpt" || d.type === "fade") dragVol(e, d);
  else if (d.type === "xfband") dragXf(e, d);
  else if (d.type === "range") {
    const ex = new Set(), tg = snapTargets(ex);
    const t = Math.min(snapTo(tAt(e.clientX), tg, e.altKey), S.v.end);
    const a = Math.min(snapTo(d.t0, tg, true), S.v.end);
    S.range = { t0: Math.min(a, t), t1: Math.max(a, t) };
    if (d.tid) S.range.tid = d.tid;
    S.sel.clear(); renderRange();
  } else if (d.type === "rangeEdge") {
    const t = snapTo(tAt(e.clientX), snapTargets(new Set()), e.altKey);
    if (d.edge === "l") S.range.t0 = Math.min(t, S.range.t1 - F()); else S.range.t1 = Math.max(t, S.range.t0 + F());
    renderRange();
  } else if (d.type === "scrub") {
    seek(snapTo(tAt(e.clientX), snapTargets(new Set()), true));
  }
});

function dragBox(e, d) {
  const cr = $("content").getBoundingClientRect();
  const x = e.clientX - cr.left, y = e.clientY - cr.top;
  let el = document.querySelector(".marquee");
  if (!el) { el = document.createElement("div"); el.className = "marquee"; $("content").appendChild(el); }
  const l = Math.min(x, d.cx), t = Math.min(y, d.cy), w = Math.abs(x - d.cx), h = Math.abs(y - d.cy);
  Object.assign(el.style, { left: l + "px", top: t + "px", width: w + "px", height: h + "px" });
  const box = { l: cr.left + l, t: cr.top + t, r: cr.left + l + w, b: cr.top + t + h };
  const sel = new Set(d.base);
  for (const c of document.querySelectorAll(".clip")) {
    const r = c.getBoundingClientRect();
    if (r.left < box.r && box.l < r.right && r.top < box.b && box.t < r.bottom) sel.add(c.dataset.cid);
  }
  const before = [...S.sel].join();
  S.sel = sel; S.range = null;
  if ([...sel].join() !== before) {
    const part = partners(sel);
    for (const c of document.querySelectorAll(".clip")) {
      c.classList.toggle("sel", sel.has(c.dataset.cid));
      c.classList.toggle("partner", !sel.has(c.dataset.cid) && part.has(c.dataset.cid));
    }
  }
  $("status").textContent = sel.size ? `클립 ${sel.size}개 고름 · 고른 클립 하나를 끌면 함께 움직입니다` : "끌어서 클립 고르기";
}
// ── 끌어 옮기기 (중간본 46) ──
// 놓일 자리는 파이썬(ops.drag_preview)이 계산하고, 놓을 때도 같은 계산(drag_clips)을 쓴다 → 보이는 자리에 그대로 놓인다.
function moving(d) { return d.alt ? new Set(S.sel) : partners(S.sel); }
function dragMove(e, d) {
  d.last = e;
  if (d.toggle && !S.sel.has(d.id)) S.sel = new Set([d.id]);
  d.toggle = false;
  d.alt = e.altKey; d.shift = e.shiftKey; d.over = e.ctrlKey;
  const ids = moving(d), sc = $("scroller");
  if (d.st0 === undefined) d.st0 = sc.scrollTop;
  d.toTrack = dragTracks(e, d);
  let dt = x2t(e.clientX - d.x0 + sc.scrollLeft - d.sl0);
  const free = dt, tg = snapTargets(ids);
  let best = null, line = null, bd = SNAP_PX / S.pps * TPS(), minStart = Infinity;
  for (const [, c] of allClips()) if (ids.has(c.id)) {
    minStart = Math.min(minStart, c.start);
    if (S.snap) for (const edge of [c.start, c.start + c.dur]) for (const x of tg) {
      const dd = Math.abs(edge + dt - x); if (dd < bd) { bd = dd; best = x - edge; line = x; }
    }
  }
  if (d.toTrack && S.snap && Math.abs(free) < bd) { best = 0; line = findClip(d.id)[1].start; }        // 위아래로만 올리면 제 시간 그대로
  dt = best !== null ? best : fsnap(dt);
  if (minStart + dt < 0) dt = -minStart;
  d.dt = dt;
  if (best !== null) showSnap(line); else hideSnap();
  d.kw = { clip_ids: selIds(), dt, linked: !d.alt, pt: Math.round(tAt(e.clientX)), shift: d.shift, over: d.over };
  if (d.toTrack) d.kw.to_track = d.toTrack;
  document.body.classList.add("moving");
  floatClips(d, ids, t2x(Math.max(free, -minStart)), e.clientY - d.y0 + sc.scrollTop - d.st0);
  askDrop(d); dragTip(e, d);
}
// 커서가 있는 트랙으로 (같은 종류만). 여러 개면 고른 것들이 같은 칸 수만큼 함께, 맨 위 트랙보다 위면 새 트랙. → {클립: 트랙} 또는 null
function dragTracks(e, d) {
  const [home] = findClip(d.id); if (!home) return null;
  const mine = selIds().map(findClip).filter(([tr]) => tr && tr.kind === home.kind), rows = trackOrder().filter(t => t.kind === home.kind);
  const top = document.querySelector("#lanes > .lane"), sr = $("scroller").getBoundingClientRect();
  if (top && e.clientY < top.getBoundingClientRect().top && e.clientY > sr.top - 12) {
    if (mine.some(([tr]) => tr.id !== home.id) || (trackOrder()[0].id === home.id && home.clips.length === mine.length)) return null;
    return Object.fromEntries(mine.map(([, c]) => [c.id, "+"]));
  }
  const lane = document.elementsFromPoint(e.clientX, e.clientY).map(x => x.closest && x.closest(".lane")).find(Boolean);
  const to = lane ? rows.findIndex(t => t.id === lane.dataset.tid) : -1, from = rows.findIndex(t => t.id === home.id), n = to - from;
  if (to < 0 || !n) return null;
  const out = {};
  for (const [tr, c] of mine) {
    const t = rows[rows.findIndex(x => x.id === tr.id) + n]; if (!t || t.lock) return null;
    out[c.id] = t.id;
  }
  return out;
}
// 잡은 클립의 모습을 떠 있는 층에 본떠 커서를 그대로 따라오게 한다 (원래 자리는 흐리게 남고, 다른 클립은 가만히 있다)
function floatClips(d, ids, dx, dy) {
  const key = [...ids].join();
  if (!d.float || d.floatKey !== key || !d.float.isConnected) {
    if (d.float) d.float.remove();
    d.float = document.createElement("div"); d.float.id = "dragFloat"; d.floatKey = key;
    const cr = $("content").getBoundingClientRect();
    for (const el of document.querySelectorAll(".lane > .clip")) {
      if (!ids.has(el.dataset.cid)) continue;
      const r = el.getBoundingClientRect(), x = el.cloneNode(true), cv = [...el.querySelectorAll("canvas")];
      x.classList.remove("ghost"); x.removeAttribute("data-cid"); if (!S.sel.has(el.dataset.cid)) x.classList.add("stay");      // 짝은 제 트랙에서 시간만 함께
      x.querySelectorAll("canvas").forEach((c, i) => { c.width = cv[i].width; c.height = cv[i].height; if (cv[i].width && cv[i].height) c.getContext("2d").drawImage(cv[i], 0, 0); });
      Object.assign(x.style, { left: r.left - cr.left + "px", top: r.top - cr.top + "px", width: r.width + "px", height: r.height + "px", bottom: "auto" });
      d.float.appendChild(x);
    }
    $("content").appendChild(d.float);
  }
  for (const x of d.float.children) x.style.transform = `translate(${dx}px,${x.classList.contains("stay") ? 0 : dy}px)`;
  markGhost(ids);
}
function markGhost(ids) { for (const el of document.querySelectorAll(".lane > .clip")) el.classList.toggle("ghost", ids.has(el.dataset.cid)); }
async function askDrop(d) {                                     // 한 번에 하나만 묻고, 그 사이 바뀌면 마지막 것만 다시
  if (d.asking) { d.again = true; return; }
  d.asking = true;
  const r = await api.drag_preview(d.kw);
  d.asking = false;
  if (S.drag !== d) return;
  if (r && r.ok) { d.pv = r; showDrop(d); }
  if (d.again) { d.again = false; askDrop(d); }
}
function clearDrop() { document.querySelectorAll(".landbox, .landline, #newLane").forEach(x => x.remove()); }
function newLane(kind, n = 1) {                                          // 맨 위에 새로 생길 트랙
  const top = document.querySelector("#lanes > .lane"), cr = $("content").getBoundingClientRect(), h = LANE_H[kind];
  const el = document.createElement("div"); el.id = "newLane";
  Object.assign(el.style, { top: Math.max($("scroller").scrollTop + 32, top.getBoundingClientRect().top - cr.top - h) + "px", height: h + "px" });
  el.innerHTML = `<span style="left:${$("scroller").scrollLeft + 8}px">새 ${kind === "audio" ? "소리" : kind === "text" ? "글자" : "영상"} 트랙${n > 1 ? ` ${n}개` : ""}</span>`;
  $("content").appendChild(el); return el;
}
function showDrop(d) {                                            // 놓일 자리만 표시: 빈 곳은 노란 칸, 클립 사이에 끼우면 세로 선
  const ids = moving(d), pv = d.pv, mv = pv.moves || {};
  clearDrop();
  if (pv.no) return dragTip(d.last, d);
  let fresh = null;
  for (const id of ids) {
    const [tr, c] = findClip(id); if (!c) continue;
    const [at, tid] = mv[id] || [c.start, tr.id];
    if (pv.line && pv.line.track && tid === pv.line.track) continue;
    const lane = document.querySelector(`.lane[data-tid="${tid}"]`) || (fresh = fresh || newLane(tr.kind));
    const el = document.createElement("div");
    el.className = "landbox" + (pv.how === "over" ? " over" : ""); el.style.left = t2x(at) + "px"; el.style.width = Math.max(2, t2x(c.dur)) + "px";
    el.dataset.at = at; lane.appendChild(el);
  }
  const lane = pv.line && pv.line.track && document.querySelector(`.lane[data-tid="${pv.line.track}"]`);
  if (lane) {
    const el = document.createElement("div"); el.className = "landline"; el.style.left = t2x(pv.line.edge) + "px";
    el.dataset.after = pv.line.after; el.dataset.before = pv.line.before; lane.appendChild(el);
  }
  dragTip(d.last, d);
}
function dragTip(e, d) {
  let el = $("dragTip");
  if (!el) { el = document.createElement("div"); el.id = "dragTip"; document.body.appendChild(el); }
  const pv = d.pv || {}, first = d.id && findClip(d.id)[1], at = pv.moves && pv.moves[d.id] ? pv.moves[d.id][0] : first ? first.start : 0;
  const how = pv.no ? pv.no : pv.how === "order" ? "순서 바꾸기" : pv.how === "ripple" ? "뒤 클립까지 함께" : pv.how === "over" ? "덮어쓰기"
    : pv.how === "room" ? `${pv.room ? "새" : "빈"} 소리 트랙에 놓기` : pv.room ? "새 트랙에 놓기" : "여기에 놓기";
  const ids = moving(d), push = pv.how === "free" || pv.how === "room" ? Object.keys(pv.moves || {}).filter(i => !ids.has(i) && findClip(i)[1] && pv.moves[i][0] !== findClip(i)[1].start && findClip(i)[0].kind !== "audio").length : 0;
  el.innerHTML = `<b>${how}</b> <span>${tc(at)}</span>${pv.lost ? `<em>컷 연결 ${pv.lost}곳이 풀립니다</em>` : ""}${push ? `<em>뒤 클립 ${push}개가 겹친 만큼 밀립니다</em>` : ""}`;
  el.classList.toggle("bad", !!pv.no);
  const w = el.offsetWidth;
  el.style.left = Math.max(4, Math.min(innerWidth - w - 8, e.clientX + 14)) + "px"; el.style.top = Math.max(4, e.clientY - 44) + "px";
  $("status").textContent = "끄는 중 · 위아래: 다른 트랙으로, 맨 위 빈 곳이면 새 트랙 · Shift: 뒤 클립까지 함께 · Alt: 영상과 소리 따로 · Ctrl: 덮어쓰기 · Esc: 취소";
}
function endMove(d) {
  clearInterval(d.timer); document.body.classList.remove("moving"); hideSnap(); clearDrop();
  if (d.float) d.float.remove();
  const el = $("dragTip"); if (el) el.remove();
}
function edgeScroll(e, d) {                                      // 화면 끝까지 끌면 타임라인이 따라 넘어간다
  const r = $("scroller").getBoundingClientRect(), v = e.clientX > r.right - 36 ? 1 : e.clientX < r.left + 36 ? -1 : 0;
  const vy = () => { const y = d.last.clientY, sc = $("scroller"); return sc.scrollHeight <= sc.clientHeight + 1 ? 0 : y > r.top + sc.clientHeight - 22 ? 1 : y < r.top + 54 ? -1 : 0; };
  if (!v && !vy()) { clearInterval(d.timer); d.timer = 0; return; }
  if (d.timer) return;
  d.timer = setInterval(() => {
    if (S.drag !== d) return clearInterval(d.timer);
    const sc = $("scroller"), was = sc.scrollLeft + "," + sc.scrollTop;
    const x = d.last.clientX, far = Math.min(4, 1 + Math.max(0, x - (r.right - 36), r.left + 36 - x) / 18);
    if (x > r.right - 36 || x < r.left + 36) sc.scrollLeft += (x > r.right - 36 ? 1 : -1) * 9 * far;
    sc.scrollTop += vy() * 8;                                     // 트랙이 많으면 위아래로도
    if (sc.scrollLeft + "," + sc.scrollTop !== was) dragMove(d.last, d);
  }, 30);
}
window.addEventListener("keydown", e => {
  const d = S.drag; if (e.key !== "Escape" || !d || !["move", "vol", "vpt", "fade"].includes(d.type)) return;
  e.preventDefault(); e.stopImmediatePropagation();
  S.drag = null; S.volLive = null; endMove(d); volTip(null); renderTimeline(); status("끌기를 취소했습니다");
}, true);
function dragTrim(e, d) {
  const c = d.c, m = mediaOf(c.media);
  const [tr] = findClip(c.id);
  const i = tr.clips.findIndex(x => x.id === c.id);
  const prev = tr.clips[i - 1], next = tr.clips[i + 1];
  const ex = new Set([c.id]);
  let t = snapTo((d.edge === "in" ? c.start : c.start + c.dur) + x2t(e.clientX - d.x0), snapTargets(ex), false);
  if (d.edge === "in") {
    t = Math.min(t, c.start + c.dur - F());
    if (c.kind === "media") t = Math.max(t, c.start - c.src_in);
    if (!d.ctrl && prev) t = Math.max(t, prev.start + prev.dur);
    t = Math.max(0, t);
  } else {
    t = Math.max(t, c.start + F());
    if (m) t = Math.min(t, c.start + (m.dur - c.src_in));
    if (!d.ctrl && next) t = Math.min(t, next.start);
  }
  d.t = t;
  const el = document.querySelector(`.clip[data-cid="${c.id}"]`);
  if (d.edge === "in") { el.style.left = t2x(d.ctrl ? c.start : t) + "px"; el.style.width = t2x(c.start + c.dur - t) + "px"; }
  else el.style.width = t2x(t - c.start) + "px";
  el.classList.add("ghost");
  const delta = d.edge === "in" ? t - c.start : t - (c.start + c.dur);
  $("status").textContent = `${d.edge === "in" ? "앞" : "뒤"} 가장자리 ${delta >= 0 ? "+" : "−"}${Math.abs(Math.round(delta / F()))}프레임 · 길이 ${secsText(d.edge === "in" ? c.start + c.dur - t : t - c.start)}${d.ctrl ? " · 뒤를 함께 밀고 당김" : ""}`;
}

window.addEventListener("pointerup", async e => {
  const d = S.drag; S.drag = null; hideSnap();
  if (!d) return;
  if (d.type === "move") {
    endMove(d);
    if (d.moved && d.kw && (d.dt || d.toTrack || (d.pv && Object.keys(d.pv.moves || {}).length))) {
      const lost = d.pv && d.pv.lost, r = await doOp("drag_clips", d.kw);
      if (!r.ok) renderTimeline(); else if (lost) toast(`옮기면서 컷 연결 ${lost}곳이 풀렸습니다`, { undo: true });
    } else {
      if (!d.moved && d.toggle) { S.sel.has(d.id) ? S.sel.delete(d.id) : S.sel.add(d.id); renderInspector(); }
      if (!d.moved && d.seek) seek(tAt(e.clientX), true);
      renderTimeline();
    }
    renderStatus();
  } else if (d.type === "trim") {
    if (d.moved && d.t !== undefined) {
      const r = await doOp("trim", { clip_id: d.id, edge: d.edge, t: d.t, linked: !d.alt, ripple: d.ctrl });
      if (!r.ok) renderTimeline();
    } else renderTimeline();
    renderStatus();
  } else if (d.type === "box") {
    const m = document.querySelector(".marquee"); if (m) m.remove();
    if (!d.moved) { S.range = null; if (!d.shift) S.sel.clear(); seek(tAt(e.clientX), true); }
    renderTimeline(); renderInspector(); renderStatus();
  } else if (d.type === "range") {
    if (!d.moved || (S.range && S.range.t1 <= S.range.t0)) S.range = null;
    if (!d.moved && d.clip) { S.sel = new Set([d.clip]); seek(tAt(e.clientX), true); renderTimeline(); }
    renderRange(); renderInspector();
  } else if (d.type === "rangeEdge") renderInspector();
  else if (d.type === "vol" || d.type === "vpt" || d.type === "fade") {
    volTip(null);
    if (d.moved && d.steps) {
      const r = await api.batch(d.steps, d.type === "fade" ? "페이드" : d.steps.length > 1 ? `음량 (${d.steps.length}개)` : "음량").then(x => { S.volLive = null; return apply(x); });
      if (!r.ok) renderTimeline();
    } else { S.volLive = null; renderInspector(); }          // 다시 그리지 않아야 두 번 누르기가 이어진다
    renderStatus();
  }
  else if (d.type === "xfband") {
    if (d.moved && d.len) { const r = await doOp("set_xfade", { left: d.seam.left, right: d.seam.right, length: d.len }); if (!r.ok) renderTimeline(); }
    else renderTimeline();
  }
  else if (d.type === "band") {
    if (d.moved && d.pre !== undefined && (d.pre !== d.seam.pre || d.post !== d.seam.post)) {
      const x = d.seam;
      const r = await doOp("set_transition", { left: x.left, right: x.right, kind: x.kind, pre: d.pre, post: d.post });
      if (!r.ok) renderTimeline();
    } else renderTimeline();
  }
  else if (d.type === "scrub") { S.scrub = false; document.body.classList.remove("scrubbing"); seek(S.pos, true); }
});

// 눈금자 · 재생 위치 끌기
function startScrub(e) {
  if (e.button !== 0 || !S.v) return;
  const mk = e.target.closest(".marker");
  if (mk) { seek(+mk.dataset.mt, true); return; }
  if (e.shiftKey) {
    const t0 = snapTo(tAt(e.clientX), snapTargets(new Set()), false);
    const one = S.sel.size === 1 && findClip([...S.sel][0]), only = one && one[0] && one[0].kind === "audio" ? one[0].id : null;   // 소리 클립을 골라 두었으면 그 트랙만
    S.range = { t0, t1: t0 }; S.sel.clear();
    S.drag = { type: "range", x0: e.clientX, t0, moved: false, ...(only ? { tid: only } : {}) };
    renderTimeline(); return;
  }
  S.scrub = true; S.drag = { type: "scrub", x0: e.clientX, moved: true };
  document.body.classList.add("scrubbing");
  seek(tAt(e.clientX));
}
$("ruler").addEventListener("pointerdown", startScrub);
document.querySelector(".phHead").addEventListener("pointerdown", startScrub);
$("scroller").addEventListener("contextmenu", e => {
  const band = e.target.closest(".trband:not(.ghost)");
  if (band) {
    e.preventDefault();
    const x = S.v.seams.find(y => y.id === band.dataset.sid); if (!x) return;
    S.selSeam = x.id; S.focus = "timeline"; renderTimeline();
    return showMenu(e.clientX, e.clientY, [[x.kind === "xfade" ? "겹쳐 잇기 풀기" : "전환 지우기", () => { S.selSeam = null; doOp("remove_seam", { seam_id: x.id }); }]]);
  }
  const ce = e.target.closest(".clip");
  if (ce) {
    const [, c] = findClip(ce.dataset.cid);
    if (isImageClip(c)) { e.preventDefault(); S.sel = new Set([c.id]); renderTimeline(); renderInspector(); imageMenu(c, e.clientX, e.clientY); }
    else if (c && c.media && findClip(c.id)[0].kind === "audio") {
      e.preventDefault(); if (!partners(S.sel).has(c.id)) { S.sel = new Set([c.id]); renderTimeline(); renderInspector(); }
      { const v = e.target.closest(".vpt"); soundMenu(c, e.clientX, e.clientY, v ? +v.dataset.i : undefined); }
    }
    else if (c && c.media && (mediaOf(c.media) || {}).kind === "video") {
      e.preventDefault(); if (!S.sel.has(c.id)) S.sel = new Set([c.id]); renderTimeline(); renderInspector();
      const ofs = outfitIds(c), many = ofs.length > 1 ? ` (고른 클립 ${ofs.length}개)` : "";
      const saved = r => { if (r.ok) toast(`저장했습니다: ${r.path}`); else toast(r.error, { err: true }); };
      const ref = S.colorRef && S.colorRef !== c.id ? findClip(S.colorRef)[1] : null;
      showMenu(e.clientX, e.clientY, [
        ["이 클립을 색감 기준으로 정하기", () => { S.colorRef = c.id; status("색감 기준을 정했습니다. 맞출 클립을 우클릭해 '색감만 맞추기'를 고르세요"); }],
        ...(ref ? [[`색감만 맞추기 (기준: ${ref.name})`, () => api.color_match(c.id, ref.id, 1).then(r => { apply(r); if (r.ok) status("색감을 맞추는 중입니다. 끝나면 바로 적용합니다"); })]] : []),
        ...trimMenu(c),
        ...punchMenu(c),
        [`옷 색만 맞추기…${many}`, () => openOutfit(ofs)],
        ...(ofs.some(i => outfitFx(findClip(i)[1])) ? [[`옷 색 맞춤 지우기${many}`, () => api.outfit_clear(ofs).then(apply)]] : []),
        [`생성 결함 찾기 (AI)…${many}`, () => gdOpen(ofs)],
        ...odMenu(c),
        "-",
        ["마지막 프레임 저장 (PNG, 원본 크기)", () => api.save_clip_frame(c.id).then(saved)],
        ["끝 2초 영상 저장 (이어 만들기용)", () => api.save_clip_tail(c.id, 2).then(saved)],
        ...linkedSoundItems(c),
      ]);
    }
  }
});
$("ruler").addEventListener("contextmenu", e => {
  const mk = e.target.closest(".marker"); if (!mk) return;
  e.preventDefault();
  doOp("set_markers", { markers: S.v.markers.filter(m => m.t !== +mk.dataset.mt) });
});
$("range").addEventListener("pointerdown", e => {
  const h = e.target.closest(".rh"); if (!h) return;
  e.stopPropagation();
  S.drag = { type: "rangeEdge", edge: h.classList.contains("l") ? "l" : "r", x0: e.clientX, moved: true };
});

// 트랙 머리
$("headList").addEventListener("click", e => {
  e.stopPropagation();
  const b = e.target.closest("button"); if (!b) return;
  const tid = b.closest(".thead").dataset.tid, tr = S.v.tracks.find(t => t.id === tid);
  const act = b.dataset.tact;
  if (act === "remove") return removeTrack(tr);
  doOp("set_track", { track_id: tid, [act]: !tr[act] });
});
$("addV").onclick = () => doOp("add_track", { kind: "video" });
$("addA").onclick = () => doOp("add_track", { kind: "audio" });

async function removeTrack(tr) {
  const kind = tr.kind;
  if ((kind === "video" || kind === "audio") && S.v.tracks.filter(t => t.kind === kind).length <= 1)
    return toast(`${kind === "video" ? "영상" : "소리"} 트랙은 하나는 남겨 두어야 합니다`, { err: true });
  if (tr.lock) return toast("잠긴 트랙입니다. 자물쇠를 풀고 지워 주세요", { err: true });
  if (tr.clips.length) {
    const a = await ask(`<b>'${esc(tr.name)}' 트랙을 지울까요?</b><br>이 트랙의 클립 ${tr.clips.length}개도 함께 지워집니다. (Ctrl+Z로 되돌릴 수 있습니다)`,
      [["취소", false], ["트랙 지우기", true, "primary"]]);
    if (!a) return;
  }
  doOp("remove_track", { track_id: tr.id });
}
async function removeMedia(ids) {
  ids = ids.filter(mediaOf); if (!ids.length) return;
  const used = allClips().filter(([, c]) => ids.includes(c.media)).length, n = ids.length;
  if (used) {
    const a = await ask(`<b>${n > 1 ? `고르신 ${n}개를` : `'${esc(mediaOf(ids[0]).name)}'을(를)`} 미디어 목록에서 지울까요?</b><br>컴퓨터에 있는 원본 파일은 지우지 않습니다.<br>타임라인에서 쓰고 있는 클립 ${used}개도 함께 지워집니다 (빈자리를 남김). Ctrl+Z로 되돌릴 수 있습니다.`,
      [["취소", false], ["함께 지우기", true, "primary"]]);
    if (!a) return;
  }
  api.remove_media(ids).then(r => { apply(r); if (r.ok) status(`미디어 ${n > 1 ? `${n}개를` : "를"} 목록에서 지웠습니다 · Ctrl+Z로 되돌립니다`.replace("미디어 를", "미디어를")); });
}
// ── 미디어 목록에서 여러 개 고르기 (중간본 61-2)
const poolIds = () => S.v.media.filter(m => S.poolSel.has(m.id)).map(m => m.id);      // 목록에 보이는 순서
function groupKind(ids) { const k = new Set(ids.map(i => (mediaOf(i) || {}).kind)); return k.has("video") ? "video" : k.has("image") ? "image" : k.has("audio") ? "audio" : ""; }
function poolPick(ids) {                                       // 다시 그리지 않고 표시만 (다시 그리면 두 번 누르기와 끌기가 끊긴다)
  S.poolSel = new Set(ids);
  for (const x of $("poolList").querySelectorAll(".mitem")) x.classList.toggle("on", S.poolSel.has(x.dataset.mid));
  const n = S.poolSel.size, k = groupKind([...S.poolSel]);
  status(!n ? "" : n > 1 ? `${n}개를 골랐습니다 · 하나를 잡아 타임라인으로 끌면 모두 들어갑니다 · Delete: 목록에서 지우기`
    : k === "audio" ? "소리가 나길 원하는 무비 위로 끌어다 놓으세요 (N·두 번 누르기: 재생 위치에 얹기)" : "두 번 누르면 맨 뒤에 붙고, N을 누르면 재생 위치에 갈라 끼웁니다 (Ctrl·Shift: 여러 개 고르기)");
}
$("poolList").addEventListener("pointerdown", e => {           // 빈 곳을 끌면 네모 안의 것을 고른다
  const L = $("poolList"); if (e.button || e.target.closest(".mitem")) return;
  const r0 = L.getBoundingClientRect(); if (e.clientX - r0.left > L.clientWidth) return;       // 스크롤 막대
  e.preventDefault();
  const was = e.ctrlKey || e.shiftKey ? new Set(S.poolSel) : new Set(), x0 = e.clientX - r0.left, y0 = e.clientY - r0.top + L.scrollTop;
  let box = null, last = e, timer = 0;
  const go = ev => {
    last = ev; const x = ev.clientX - r0.left, y = ev.clientY - r0.top + L.scrollTop;
    if (!box) { if (Math.hypot(x - x0, y - y0) < 4) return; box = document.createElement("div"); box.id = "poolBox"; L.appendChild(box); timer = setInterval(() => { const d = last.clientY > r0.bottom - 18 ? 9 : last.clientY < r0.top + 18 ? -9 : 0, s = L.scrollTop; if (d) { L.scrollTop += d; if (L.scrollTop !== s) go(last); } }, 30); }
    const a = Math.max(0, Math.min(x0, x)), b = Math.min(L.clientWidth, Math.max(x0, x)), t = Math.max(0, Math.min(y0, y)), u = Math.min(L.scrollHeight, Math.max(y0, y));
    Object.assign(box.style, { left: a + "px", top: t + "px", width: b - a + "px", height: u - t + "px" });
    const hit = [...L.querySelectorAll(".mitem")].filter(m => { const q = m.getBoundingClientRect(), l = q.left - r0.left, p = q.top - r0.top + L.scrollTop; return l < b && l + q.width > a && p < u && p + q.height > t; }).map(m => m.dataset.mid);
    poolPick([...was, ...hit]);
  };
  const end = () => { clearInterval(timer); removeEventListener("pointermove", go); removeEventListener("pointerup", end); removeEventListener("pointercancel", end); if (box) box.remove(); else poolPick(was); };
  addEventListener("pointermove", go); addEventListener("pointerup", end); addEventListener("pointercancel", end);
});
function dragBadge(e, it, n) {                                 // 여러 개를 끌 때 커서 옆에 몇 개인지
  const el = document.createElement("div"); el.id = "dragPile"; const th = it.querySelector(".th");
  el.innerHTML = `<i></i><i></i><u style="${esc(th.getAttribute("style") || "")}"></u><b>${n}개</b>`; document.body.appendChild(el);
  e.dataTransfer.setDragImage(el, 24, 24); setTimeout(() => el.remove(), 0);
}

// 미디어 목록: 끌어서 타임라인에 넣기
$("trList").addEventListener("dragstart", e => {
  const it = e.target.closest(".tritem"); if (!it) return;
  S.trDrag = it.dataset.kind;
  e.dataTransfer.setData("text/nfc-tr", it.dataset.kind);
  e.dataTransfer.effectAllowed = "copy";
  trLanes(S.trDrag);
});
$("trList").addEventListener("dragend", () => { S.trDrag = null; trGhost(null); fadeGhost(null); trLanes(null); });
for (const b of document.querySelectorAll(".ptab")) b.addEventListener("click", () => setPtab(b.dataset.ptab));
$("poolList").addEventListener("dragstart", e => {
  const it = e.target.closest(".mitem"); if (!it) return;
  if (!S.poolSel.has(it.dataset.mid)) { poolPick([it.dataset.mid]); S.poolAt = it.dataset.mid; }      // 고르지 않은 것을 끌면 그것 하나만
  const ids = poolIds();
  e.dataTransfer.setData("text/nfc-media", ids.join());
  e.dataTransfer.effectAllowed = "copy";
  S.mediaDrag = ids;
  if (ids.length > 1) dragBadge(e, it, ids.length);
  if (groupKind(ids) === "image" && hasClips()) {
    if (S.playing) api.play(false).then(r => { if (r && r.ok) { S.playing = r.playing; renderPlayhead(); } });
    S.playing = false; S.dropView = true; updateStage();
  }
});
$("poolList").addEventListener("dragend", () => { S.mediaDrag = null; soundEnd(); endDropView(); });
$("poolList").addEventListener("dblclick", e => {
  const it = e.target.closest(".mitem"); if (!it) return;
  if ((mediaOf(it.dataset.mid) || {}).kind === "audio") return addSound([it.dataset.mid], S.pos, null);      // 소리는 재생 위치에 얹기
  api.add_to_timeline([it.dataset.mid], null).then(apply);
});
$("poolList").addEventListener("click", e => {
  const x = e.target.closest("[data-del]");
  if (x) { e.stopPropagation(); removeMedia([x.dataset.del]); return; }
  const w = e.target.closest(".warn");
  if (w) { api.relink(w.closest(".mitem").dataset.mid).then(apply); return; }
  const it = e.target.closest(".mitem"); if (!it) return;
  const id = it.dataset.mid, all = S.v.media.map(m => m.id);
  if (e.shiftKey && S.poolAt && all.includes(S.poolAt)) {       // 마지막에 누른 것부터 여기까지
    const [a, b] = [all.indexOf(S.poolAt), all.indexOf(id)].sort((x, y) => x - y);
    return poolPick([...(e.ctrlKey ? S.poolSel : []), ...all.slice(a, b + 1)]);
  }
  S.poolAt = id;
  if (e.ctrlKey || e.metaKey) { const q = new Set(S.poolSel); q.has(id) ? q.delete(id) : q.add(id); return poolPick(q); }
  poolPick([id]);
});
// ── 소리 쌓기 (중간본 61-1): 놓은 시간 그대로 무비 위에. 들어갈 트랙은 파이썬(ops.sound_spot)이 정하고 놓을 때도 같은 계산을 쓴다
function soundDropAt(e) {
  const top = document.querySelector("#lanes > .lane"), lane = document.elementsFromPoint(e.clientX, e.clientY).map(x => x.closest && x.closest(".lane")).find(Boolean);
  const at = hasClips() ? snapTo(tAt(e.clientX), snapTargets(new Set()), false) : 0;
  return { mid: S.mediaDrag || [], at, tid: lane ? lane.dataset.tid : top && e.clientY < top.getBoundingClientRect().top ? "+" : null };
}
function soundOver(e) {
  const sc = $("scroller"), r = sc.getBoundingClientRect();                  // 층이 많으면 위아래로 넘긴다
  if (e.clientY < r.top + 54) sc.scrollTop -= 10; else if (e.clientY > r.top + sc.clientHeight - 22) sc.scrollTop += 10;
  const d = soundDropAt(e), key = `${d.at}/${d.tid}`; S.sndDrop = d;
  if (S.sndKey === key) return;
  S.sndKey = key;
  if (S.sndAsk) return;
  S.sndAsk = true;
  const ask = async () => {
    const q = S.sndDrop, k = S.sndKey, r = await api.sound_spot(q.mid, q.at, q.tid);
    if (S.sndKey && S.sndKey !== k) return ask();
    S.sndAsk = false;
    if (S.sndKey && r && r.ok) { S.sndSpot = [q.mid, r]; soundGhost(q.mid, r); }
  };
  ask();
}
function soundGhost(mids, r) {
  clearDrop();
  let fresh = null;
  for (const q of r.rows) {
    const lane = q.track ? document.querySelector(`.lane[data-tid="${q.track}"]`) : fresh || (fresh = newLane("audio", r.fresh)); if (!lane) continue;
    if (!q.track && lane.querySelector(".landbox")) continue;      // 새로 생길 층이 여럿이면 하나만 그리고 몇 개인지 적는다
    const el = document.createElement("div"); el.className = "landbox snd"; el.dataset.at = q.at;
    Object.assign(el.style, { left: t2x(q.at) + "px", width: Math.max(4, t2x(q.dur)) + "px" });
    el.innerHTML = `<b>${esc((mediaOf(q.id) || {}).name || "")}</b>`; lane.appendChild(el);
  }
  const n = r.rows.length;
  $("status").textContent = `${tc(r.at)}부터 소리${n > 1 ? ` ${n}개` : ""}가 ${n > 1 ? "함께 " : ""}납니다 · ${r.fresh ? `새 소리 트랙${r.fresh > 1 ? ` ${r.fresh}개` : "을"}${r.fresh > 1 ? "를" : ""} 만들어` : "이 소리 트랙에"} 얹기 (Ctrl: 무비를 뒤로 밀고 사이에 끼우기)`;
}
function soundEnd() { if (!S.sndKey) return; S.sndKey = S.sndDrop = S.sndSpot = null; clearDrop(); hideSnap(); }
function showLane(tid) {                                          // 그 층이 안 보이면 보일 만큼만 넘긴다
  const el = document.querySelector(`.lane[data-tid="${tid}"]`), sc = $("scroller"); if (!el) return;
  const r = el.getBoundingClientRect(), s = sc.getBoundingClientRect(), up = s.top + 32 - r.top, dn = r.bottom - s.top - sc.clientHeight;
  if (up > 0) sc.scrollTop -= up; else if (dn > 0) sc.scrollTop += dn;
}
function addSound(mids, at, tid) {
  const before = clipIds();
  return api.add_to_timeline(mids, at, tid, false).then(r => {
    apply(r); renderStatus(); if (!r.ok) return toast(r.error, { err: true });
    const all = allClips().filter(([, c]) => !before.has(c.id)), nw = all[all.length - 1]; if (!nw) return;
    S.sel = new Set(all.map(([, c]) => c.id)); S.range = null; S.focus = "timeline"; renderTimeline(); renderInspector(); showLane(nw[0].id);
    status(`${tc(nw[1].start)}에 소리${all.length > 1 ? ` ${all.length}개` : ""}를 얹었습니다. 잡고 끌면 자리를 옮깁니다`);
  });
}
function dropLine(t) {
  let el = document.querySelector(".dropline");
  if (t === null) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement("div"); el.className = "dropline"; $("content").appendChild(el); }
  el.style.left = t2x(t) + "px";
}
function edgeNear(t) {
  if (!hasClips()) return 0;                            // 처음 넣는 것은 맨 앞에
  for (const [tr, c] of allClips()) if (tr.kind === "video" && c.start < t && t < c.start + c.dur)
    return t - c.start < c.start + c.dur - t ? c.start : c.start + c.dur;
  return fsnap(t);
}
$("scroller").addEventListener("dragover", e => {
  if ([...e.dataTransfer.types].includes("text/nfc-tr") && SND_FADE[S.trDrag]) {
    if (!hasClips()) return;
    const c = fadeTarget(e.clientX, e.clientY);
    e.preventDefault(); e.dataTransfer.dropEffect = c ? "copy" : "none"; fadeGhost(c, S.trDrag);
    $("status").textContent = !c ? "소리 클립 위에 놓아 주세요" : S.trDrag === "a_fin" ? "놓으면 이 소리 맨 앞에 페이드 인" : "놓으면 이 소리 맨 뒤에 페이드 아웃";
    return;
  }
  if ([...e.dataTransfer.types].includes("text/nfc-tr") && S.trDrag === "xfade") {
    if (!hasClips()) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "copy";
    const tg = xfTarget(e.clientX, e.clientY); xfGhost(tg);
    $("status").textContent = tg ? "놓으면 두 소리를 0.5초 겹쳐 잇습니다" : "맞닿은 소리 클립이 없습니다";
    return;
  }
  if ([...e.dataTransfer.types].includes("text/nfc-tr")) {
    if (!hasClips()) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "copy";
    const tg = trTarget(e.clientX, e.clientY);
    trGhost(tg, S.trDrag || "tr_dissolve");
    $("status").textContent = !tg ? "" : !tg.left ? "놓으면 이 클립 맨 앞에 페이드 인" : !tg.right ? "놓으면 이 클립 맨 뒤에 페이드 아웃" : "놓으면 두 클립 사이에 전환";
    return;
  }
  if (![...e.dataTransfer.types].includes("text/nfc-media")) return;
  e.preventDefault();
  const dk = groupKind(S.mediaDrag || []), many = (S.mediaDrag || []).length > 1 ? `${S.mediaDrag.length}개를 ` : "";
  if (dk === "audio" && !(e.ctrlKey && hasClips())) { dropLine(null); return soundOver(e); }
  soundEnd();
  if (dk === "image" && !e.ctrlKey) {
    dropLine(hasClips() ? fsnap(tAt(e.clientX)) : 0);
    $("status").textContent = !hasClips() ? "놓으면 맨 앞에 들어갑니다" : "놓으면 이 시간에 영상 위로 겹쳐 들어갑니다 (Ctrl: 같은 트랙에 갈라 끼우기)";
    return;
  }
  dropLine(e.ctrlKey && hasClips() ? fsnap(tAt(e.clientX)) : edgeNear(tAt(e.clientX)));
  $("status").textContent = many && !e.ctrlKey ? `놓으면 ${many}${hasClips() ? "여기부터" : "맨 앞부터"} 차례로 잇습니다 (소리와 이미지는 그 위에 쌓입니다)` : !hasClips() ? "놓으면 맨 앞에 들어갑니다" : e.ctrlKey ? "놓으면 이 자리에서 갈라 끼웁니다" : "놓으면 가까운 클립 경계에 끼웁니다 (Ctrl: 이 자리에서 갈라 끼우기)";
});
$("scroller").addEventListener("dragleave", e => { if (!$("scroller").contains(e.relatedTarget)) { dropLine(null); trGhost(null); fadeGhost(null); soundEnd(); } });
$("scroller").addEventListener("drop", e => {
  const kind = e.dataTransfer.getData("text/nfc-tr");
  if (SND_FADE[kind]) {
    e.preventDefault(); const c = fadeTarget(e.clientX, e.clientY); fadeGhost(null); trLanes(null); S.trDrag = null;
    if (!c) return toast("소리 클립 위에 놓아 주세요");
    return addFade(c, SND_FADE[kind]);
  }
  if (kind === "xfade") {
    e.preventDefault(); const tg = xfTarget(e.clientX, e.clientY); xfGhost(null); S.trDrag = null;
    if (!tg) return toast("맞닿은 두 소리 클립 사이에 놓아 주세요");
    doOp("set_xfade", { left: tg.left, right: tg.right, length: Math.round(TPS() / 2) }).then(r => { if (r && r.ok) status("두 소리를 0.5초 겹쳐 이었습니다. 띠 양 끝을 끌어 길이를 바꿉니다"); });
    return;
  }
  if (kind) { e.preventDefault(); const tg = trTarget(e.clientX, e.clientY); trGhost(null); S.trDrag = null; dropTransition(kind, tg); return; }
  const mids = e.dataTransfer.getData("text/nfc-media").split(",").filter(mediaOf), dk = groupKind(mids); dropLine(null);
  if (!mids.length) return;
  e.preventDefault();
  const split = e.ctrlKey;
  endDropView();
  if (dk === "audio" && !(split && hasClips())) { const d = soundDropAt(e); soundEnd(); hideSnap(); return addSound(mids, d.at, d.tid); }
  if (dk === "image" && !split) {
    let tid = null;
    for (const el of document.querySelectorAll(".lane")) {
      const r = el.getBoundingClientRect();
      if (e.clientY >= r.top && e.clientY < r.bottom) tid = el.dataset.tid;
    }
    // 그 트랙 클립 끝·시작 가까이(8픽셀)에 놓으면 딱 붙인다
    let at = fsnap(tAt(e.clientX));
    const ltr = tid && S.v.tracks.find(t => t.id === tid);
    if (ltr) for (const c of ltr.clips) for (const edge of [c.start, c.start + c.dur])
      if (Math.abs(t2x(edge) - t2x(at)) < 8) at = edge;
    const before = clipIds();
    return api.add_to_timeline(mids, at, tid, false).then(r => {
      apply(r); renderStatus(); selectNewImage(r, before); if (r.ok) { S.focus = "timeline"; status("영상 위에 이미지를 겹쳐 넣었습니다. 막대 끝을 끌어 길이를 바꿉니다"); }
    });
  }
  api.add_to_timeline(mids, split ? fsnap(tAt(e.clientX)) : edgeNear(tAt(e.clientX)), null, split).then(r => { apply(r); renderStatus(); if (r.ok && mids.length > 1) status(`${mids.length}개를 타임라인에 넣었습니다`); });
});

// ── 단추들 ───────────────────────────────────────────────
document.addEventListener("click", e => {
  const co = e.target.closest("[data-cmoff]");
  if (co) { const [, c] = findClip(co.dataset.cmoff); const cm = (c.fx || []).find(x => x.kind === "color_match"); if (cm) doOp("del_fx", { clip_id: c.id, fx_id: cm.id }); return; }
  const nf = e.target.closest("[data-nfc]");
  if (nf) { nfcClick(nf); return; }
  const b = e.target.closest("[data-cmd]");
  if (b && CMD[b.dataset.cmd]) { if (hasClips()) CMD[b.dataset.cmd](); return; }
  const a = e.target.closest("[data-act]");
  if (a) {
    const act = a.dataset.act;
    if (act === "import") importMedia();
    else if (act === "open") openProject();
    else if (act === "toggleMute") { const [, c] = findClip([...S.sel][0]); doOp("set_clip", { clip_id: c.id, mute: !c.mute }); }
    else if (act === "log") api.reveal_log();
    else if (act === "ai_claude") aiDialog("claude");
    else if (act === "ai_openai") aiDialog("openai");
    else if (act === "ai_eval") aiEvalDialog();
    else if (act === "records") openRec();
    else if (act === "cache") api.change_cache().then(r => { if (r.ok && r.settings) { S.settings = r.settings; renderInspector(); status("캐시 위치를 바꿨습니다. 준비물을 새 위치에 다시 만듭니다"); } });
    else if (act === "logo") { S.settings.logo = (S.settings.logo || "red") === "red" ? "white" : "red"; api.set_setting("logo", S.settings.logo); renderTop(); renderInspector(); }
    else if (act === "unlink") doOp("unlink", { clip_ids: [...partners(S.sel)] });
    else if (act.startsWith("xf_")) { const [, c] = findClip([...S.sel][0]); if (c) doOp("set_xform", { clip_ids: [c.id], xf: presetXf(c, act.slice(3)) }); }
    return;
  }
  const o = e.target.closest("[data-open]"); if (o) { openProject(o.dataset.open); return; }
  const rc = e.target.closest("[data-recover]");
  if (rc) { api.recover(rc.dataset.recover, true).then(r => { apply(r); if (r.ok) status("자동 저장본으로 이어서 합니다. 저장을 눌러 주세요"); }); return; }
  const dc = e.target.closest("[data-discard]");
  if (dc) { api.recover(dc.dataset.discard, false).then(r => { apply(r); renderWelcome(); }); }
});
$("pool").addEventListener("pointerdown", () => { S.focus = "pool"; }, true);
$("timeline").addEventListener("pointerdown", () => { S.focus = "timeline"; }, true);
$("bImport").onclick = importMedia;
$("bImportTop").onclick = importMedia;
$("bExport").onclick = () => exportAsk();
$("navExport").onclick = () => exportAsk();
$("vzoomSlot").appendChild($("vzoom"));
fillIcons();
$("tPlay").innerHTML = ICON("play");
initMenus();
$("poolEmpty").onclick = importMedia;
$("tlEmpty").onclick = importMedia;
$("bNew").onclick = newProject;
$("bOpen").onclick = () => openProject();
$("bSave").onclick = e => save(e.shiftKey);
$("bUndo").onclick = CMD.undo; $("bRedo").onclick = CMD.redo;
$("bCompare").onclick = () => {
  S.settings.compare = !S.settings.compare; renderTop(); renderCmp(); sendLayout(); api.set_setting("compare", S.settings.compare);
  if (!S.settings.compare && S.v.cmp) api.diag_compare(null).then(r => apply(r, { quiet: true }));
};
$("bSeamTable").onclick = () => toggleChecklist();
$("sbOpen").onclick = () => openChecklist();
$("bSnap").onclick = () => { S.snap = !S.snap; $("bSnap").classList.toggle("on", S.snap); $("bSnap").setAttribute("aria-pressed", String(S.snap)); };
$("tPlay").onclick = () => CMD.play_pause();
$("tBack").onclick = () => CMD["step_-1"](); $("tFwd").onclick = () => CMD["step_+1"]();
$("tHome").onclick = () => CMD.go_start(); $("tEnd").onclick = () => CMD.go_end();
$("tc").addEventListener("focus", e => e.target.select());
$("tc").addEventListener("keydown", async e => {
  if (e.key === "Enter") {
    const r = await api.parse_tc(e.target.value);
    if (r.ok) { e.target.classList.remove("bad"); e.target.blur(); seek(r.t, true); follow(); }
    else { e.target.classList.add("bad"); toast("시간을 읽을 수 없습니다. 예: 120 (1초 20프레임), 1:02:10, 83.5", { err: true }); }
  } else if (e.key === "Escape") { e.target.classList.remove("bad"); e.target.blur(); renderPlayhead(); }
});

// 타임라인 높이
$("split").addEventListener("pointerdown", e => {
  const y0 = e.clientY, h0 = $("timeline").getBoundingClientRect().height;
  $("split").classList.add("drag"); $("split").setPointerCapture(e.pointerId);
  const mv = ev => {
    const h = Math.max(170, Math.min(window.innerHeight - 300, h0 - (ev.clientY - y0)));
    document.getElementById("app").style.setProperty("--tlh", h + "px");
  };
  const up = () => { $("split").classList.remove("drag"); window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); sendLayout(); renderTimeline(); };
  window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up);
});

// ── 시작 ─────────────────────────────────────────────────
async function start() {
  const r = await api.state();
  apply(r);
  document.documentElement.dataset.theme = "dark";      // 화면은 짙은 흑연색 하나 (밝은 화면은 없앰)
  mountLogo(); renderTop(); renderTrPane();
  loadWaves();
  zoomTo(S.pps, 0);
  initTasks();
  if (S.settings.claude_on || S.settings.openai_on)      // 켜 둔 API만 연결 확인 (모델 목록만 받는다)
    api.ai_boot().then(x => { if (x && x.ok) for (const pv in x.stat) { S.ai[pv] = x.stat[pv]; aiStatPaint(pv); } });
  if (!/[?&]noparts\b/.test(location.search))           // 시험 주소(?dev&noparts)에서는 묻지 않음
    setTimeout(() => { const pt = S.v && S.v.parts; if (pt && !pt.ok && pt.state !== "busy" && pt.missing > 0) partsAsk(); }, 900);
  if (DEV) {
    const es = new EventSource("/events");
    es.onmessage = m => window.nfc.onEvent(JSON.parse(m.data));
  }
}
if (DEV) start();
else window.addEventListener("pywebviewready", start);

// ── 소리 손질 (NO BGM CAT): 배경음악 없애기 · 구간 채우기 ─────────────────────
// 소리 클립의 효과로 적는다: nobgm {strong, voice, denoise, loud} · fill {ranges} (소재 시간). 결과는 뒤에서 만들고, 준비되면 그 소리로 튼다.
function SND() { return (S.v && S.v.sound) || {}; }
function fxOf(c, kind) { return (c.fx || []).find(x => x.kind === kind && x.on !== false); }
function nobgmDefault() { return Object.assign({ strong: false, voice: false, denoise: false, loud: false }, S.nobgmLast || {}); }
function selSoundIds() {
  const ids = partners(S.sel);
  return allClips().filter(([tr, c]) => ids.has(c.id) && tr.kind === "audio" && c.media && !tr.lock).map(([, c]) => c.id);
}
function sndBadge(sd) {
  const t = sd.state === "done" ? (sd.bgm ? "BGM 없음" : "채움") : sd.state === "busy" ? `${Math.round((sd.f || 0) * 100)}%`
    : sd.state === "wait" ? "대기" : sd.state === "need" ? "부품 대기" : "!";
  const tip = sd.state === "done" ? (sd.bgm ? "배경음악을 없앤 소리로 틉니다" : "구간을 채운 소리로 틉니다")
    : sd.state === "busy" ? `소리 손질 중 · ${sd.msg || ""}` : sd.state === "wait" ? "소리 손질 차례를 기다리는 중 (그동안은 원래 소리로 틉니다)" : (sd.msg || "소리를 손질하지 못했습니다");
  return `<span class="sbadge ${sd.state}" title="${esc(tip)}">${t}</span>`;
}
function setNobgm(ids, p) {
  if (!ids.length) return needSomething();
  if (p) S.nobgmLast = Object.assign({}, p);
  const pt = S.v.parts || {};
  return doOp("set_nobgm", { clip_ids: ids, p }).then(r => {
    if (!r || !r.ok) return;
    if (p && !pt.ok && pt.state !== "busy") return partsAsk();
    if (p && !pt.ok) return status("배경음악 없애기 부품을 받는 중입니다. 다 받으면 바로 시작합니다");
    status(p ? "배경음악을 없애는 중입니다. 끝나면 그 소리로 바로 바뀌고, 그동안은 원래 소리로 틉니다" : "원래 소리로 되돌렸습니다");
  });
}
// 배경음악 없애기 부품 (PyTorch·모델): 한 번 받아 고른 폴더에 두고, 판이 바뀌어도 계속 쓴다
async function partsAsk() {
  const pt = S.v.parts || {};
  if (S.modal || pt.ok || pt.state === "busy") return;
  let root = pt.root || pt.default;
  const html = `<h3>배경음악 없애기 부품 받기</h3>
    <p>배경음악 없애기에 쓰는 부품(PyTorch·분리 모델)을 한 번 받습니다. 받을 양은 약 <b>${esc(pt.need_text || "2.5GB")}</b>,
    받은 뒤 쓰는 공간은 약 <b>${pt.installed_gb || 3.9}GB</b>입니다. 보통 5~10분 걸리고, 받는 동안에도 편집할 수 있습니다.</p>
    <p>받은 부품은 아래 폴더에 두고, 다음 판에서도 그대로 씁니다.</p>
    <div class="partsPath"><span id="ppath" class="mono">${esc(root)}</span><button id="ppick" class="small">폴더 바꾸기</button></div>
    <p class="dim">구간 채우기는 부품 없이도 됩니다.</p>`;
  const go = ask(html, [["나중에", false], ["받기", true, "primary"]]);
  $("ppick").onclick = () => api.pick_parts_folder(root).then(r => { if (r.ok && r.root) { root = r.root; $("ppath").textContent = root; } });
  if (!(await go)) { status("배경음악 없애기를 누르면 다시 물어봅니다"); return; }
  const r = await api.start_parts(root);
  if (!r.ok) return toast(r.error, { err: true });
  S.v.parts = r.parts; onParts(r.parts);
}
function onParts(pt) {
  if (!S.v || !pt) return;
  const was = (S.v.parts || {}).state;
  S.v.parts = pt;
  if (pt.state === "done" && was === "busy") { toast("배경음악 없애기 부품을 다 받았습니다. 이제 배경음악 없애기를 쓸 수 있습니다", { long: true }); }
  if (pt.state === "error" && was !== "error") toast(pt.msg || "부품을 받지 못했습니다", { err: true, buttons: [{ label: "다시 받기", fn: partsAsk }] });
  if ($("sndBox")) renderInspector();
}
function partsLine() {
  const pt = S.v.parts || {};
  if (pt.ok) return "";
  if (pt.state === "busy") return `<div class="note">배경음악 없애기 부품을 받는 중입니다 · ${Math.round((pt.f || 0) * 100)}%<br><span class="dim">${esc(pt.msg || "")}</span>
    <button class="small" data-act="partsStop">멈추기</button></div>`;
  return `<div class="note${pt.state === "error" ? " err" : ""}">${pt.state === "error" ? esc(pt.msg) : "배경음악 없애기에는 부품(약 " + esc(pt.need_text || "2.5GB") + ")을 한 번 받아야 합니다."}
    <button class="small" data-act="partsGet">부품 받기</button></div>`;
}
function fillRange(c) {
  const r = S.range;
  if (!r || r.t1 <= r.t0) return status("먼저 채울 구간을 고르세요 (소리 클립을 고르고 위쪽 눈금자를 Shift+끌기)");
  const tid = r.tid || (c ? findClip(c.id)[0].id : null), on = rangeMuted(r.t0, r.t1, null, "fill", tid);
  return doOp(on ? "unfill_range" : "fill_range", Object.assign({ t0: r.t0, t1: r.t1 }, tid ? { track_ids: [tid] } : {}))
    .then(x => { if (x && x.ok) status(on ? "채우기를 풀었습니다" : "비슷한 배경 소리로 채우는 중입니다. 끝나면 그 소리로 틉니다"); });
}
function soundMenu(c, x, y, pt) {
  const sd = SND()[c.id], on = !!fxOf(c, "nobgm"), ids = selSoundIds();
  const r = S.range && S.range.t1 > S.range.t0 && S.range.t0 < c.start + c.dur && c.start < S.range.t1 ? S.range : null;
  const items = on
    ? [["배경음악 없애기 끄기 (원래 소리로)", () => setNobgm(ids, null)], ["소리 손질 설정 열기", () => openSound(c)]]
    : [["배경음악 없애기", () => setNobgm(ids, nobgmDefault())], ["소리 손질… (처리 설정 고르기)", () => openSound(c)]];
  if (r) items.push("-", [rangeMuted(r.t0, r.t1, null, "fill", r.tid) ? "이 구간 채우기 풀기" : "이 구간 비슷한 배경 소리로 채우기", () => fillRange(c)],
    [rangeMuted(r.t0, r.t1, null, "mute", r.tid) ? "이 구간 무음 풀기" : "이 구간 무음", () => CMD.silence()]);
  items.push("-", ["이 소리 저장… (MP3 · WAV · 영상)", () => clipSaveAsk(c)]);
  items.push(...xfItems(c, x), ...sjItems(c));
  if (sd && sd.state === "error") items.push("-", ["다시 해 보기", () => api.sound_retry(c.id).then(apply)]);
  if (sd && sd.state === "need" && (S.v.parts || {}).state !== "busy") items.push("-", ["배경음악 없애기 부품 받기", partsAsk]);
  showMenu(x, y, [...fadeItems(c), ...duckItems(c, x), ...volItems(c, pt, x), ...items]);
}
function linkedSoundItems(v) {
  if (!v.link) return [];
  const auds = allClips().filter(([tr, c]) => tr.kind === "audio" && c.link === v.link && c.media && !tr.lock).map(([, c]) => c);
  if (!auds.length) return [];
  const on = auds.every(c => fxOf(c, "nobgm")), dk = auds.every(c => fxOf(c, "duck"));
  return ["-", [dk ? "이 영상 소리: 배경음악 낮추기 빼기" : "이 영상 소리가 날 때 배경음악 낮추기", () => dk ? duckOff(auds.map(c => c.id)) : duckOn(auds.map(c => c.id))], [on ? "이 영상 소리: 배경음악 없애기 끄기" : "이 영상 소리: 배경음악 없애기", () => setNobgm(auds.map(c => c.id), on ? null : nobgmDefault())]];
}
function openSound(c) {
  S.sel = new Set([c.id]); S.range = null; renderTimeline(); renderInspector();
  const el = $("sndBox"); if (el) el.scrollIntoView({ block: "nearest" });
}
function onSound(sound) {
  if (!S.v) return;
  const before = JSON.stringify(Object.fromEntries(Object.entries(SND()).map(([k, v]) => [k, v.state])));
  S.v.sound = sound || {};
  const after = JSON.stringify(Object.fromEntries(Object.entries(S.v.sound).map(([k, v]) => [k, v.state])));
  renderTimeline();
  const one = S.sel.size === 1 ? [...S.sel][0] : null, st = one && S.v.sound[one];
  if (before !== after) { if (one) renderInspector(); }
  else if (st && $("sndStat")) $("sndStat").textContent = sndStatText(st);
}
function sndStatText(sd) {
  if (!sd) return "꺼져 있음";
  return sd.state === "done" ? (sd.bgm ? "배경음악을 없앤 소리로 틉니다" : "구간을 채운 소리로 틉니다")
    : sd.state === "busy" ? `손질 중 ${Math.round((sd.f || 0) * 100)}% · ${sd.msg || ""}` : sd.state === "wait" ? "차례를 기다리는 중 (그동안은 원래 소리)"
    : sd.msg || "손질하지 못했습니다";
}
function soundHtml(tr, c) {
  sndEnsure(c);
  if (S.bigSnd && S.bigSnd !== c.id) setTimeout(() => openBigSound(c), 0);     // 크게 연 화면도 고른 클립으로
  const nb = fxOf(c, "nobgm"), p = nb ? nb.p : nobgmDefault(), sd = SND()[c.id];
  const fills = (fxOf(c, "fill") || { p: { ranges: [] } }).p.ranges, mutes = (fxOf(c, "mute") || { p: { ranges: [] } }).p.ranges;
  const lst = [...fills.map(r => [r, "fill"]), ...mutes.map(r => [r, "mute"])].filter(([r]) => r[1] > c.src_in && r[0] < c.src_in + c.dur)
    .sort((a, b) => a[0][0] - b[0][0]);
  const ck = (k, label) => `<label class="ck"><input type="checkbox" data-snd="${k}"${p[k] ? " checked" : ""}${nb ? "" : " disabled"}> ${label}</label>`;
  return `<div id="sndBox"><h4>소리 손질 <span class="dim">NO BGM CAT</span></h4>
    <div class="prop"><span class="k">상태</span><span class="v" id="sndStat">${esc(nb || fills.length ? sndStatText(sd) : "꺼져 있음")}</span></div>
    <label class="ck big"><input type="checkbox" data-snd="on"${nb ? " checked" : ""}> 배경음악 없애기</label>
    <div class="seg" style="margin:6px 0"><button data-sndw="0" class="${nb && !p.strong ? "on" : ""}"${nb ? "" : " disabled"}>기본</button><button data-sndw="1" class="${nb && p.strong ? "on" : ""}"${nb ? "" : " disabled"}>더 강하게</button></div>
    ${ck("voice", "대사만 남기기 (효과음·주변 소리도 지움)")}${ck("denoise", "녹음 잡음 제거")}${ck("loud", "원래 음량으로 키우기")}
    ${partsLine()}
    <div class="sndHead"><span>파형</span><span class="swzr"><button data-swz="out" title="축소">−</button><span class="swzv">전체</span><button data-swz="in" title="확대">+</button>
      <button data-swz="all" title="전체 보기">전체</button><button data-act="bigOpen" title="타임라인 자리에 크게 열기">크게 열기</button></span></div>
    <canvas id="sndWave" class="sndWv" data-cid="${c.id}"></canvas><div class="sbar"><i></i></div>
    <div class="dim sndTip">끌어서 구간 · 휠 확대 · Shift+휠 좌우 · 두 번 눌러 전체</div>
    <div class="btnRow"><button data-sndf="fill" disabled class="wide" title="고른 구간을 같은 소리의 비슷한 배경 소리로 덮기">배경 소리로 채우기</button><button data-sndf="mute" disabled>무음</button><button data-sndf="play" disabled title="고른 구간 듣기">▶ 듣기</button></div>
    ${lst.length ? `<div class="fills">${lst.map(([r, k]) => `<div class="fl"><i class="${k}"></i><span class="mono">${tc(c.start + r[0] - c.src_in)} ~ ${tc(c.start + r[1] - c.src_in)}</span>
      <span class="dim">${k === "fill" ? "배경 소리" : "무음"}</span><button data-sndp="${r[0]},${r[1]}" title="듣기">▶</button><button data-sndx="${k}:${r[0]},${r[1]}" title="지우기">✕</button></div>`).join("")}</div>` : ""}
    <div class="btnCol"><button data-sndbp="1" class="${S.v.bypass ? "on" : ""}">${S.v.bypass ? "손질 전 소리 끄기" : "손질 전 소리와 비교 (잠시 끄고 듣기)"}</button>
      ${sd && sd.state === "error" ? `<button data-act="sndRetry">다시 해 보기</button>` : ""}</div></div>`;
}
// 확대 파형 (오른쪽 칸 #sndWave · 크게 여는 소리 편집 #bigWave, 같은 보기를 함께 씀)
// 보는 구간 S.sw = {cid, v0, v1} (소재 시간), 고른 구간 S.sws = {a, b}. 확대하면 그 구간만 자세한 파형을 따로 받아 그린다 (가장 크게: 1칸 0.5ms).
// 처리 결과를 그대로 보이게: 무음 구간은 원래 파형을 흐리게 + 가운데 납작한 선, 채운 구간은 결과가 나오면 주황 파형, 만드는 동안은 흐리게 + 빗금.
function sndClip() { const id = S.sw && S.sw.cid; return id ? findClip(id)[1] : null; }
function sndCanvases() { return [...document.querySelectorAll("canvas.sndWv")]; }
function sndEnsure(c) {
  if (!S.sw || S.sw.cid !== c.id) { S.sw = { cid: c.id, v0: c.src_in, v1: c.src_in + c.dur }; S.sws = null; }
  const lo = c.src_in, hi = c.src_in + c.dur;
  if (S.sw.v1 - S.sw.v0 > hi - lo) { S.sw.v0 = lo; S.sw.v1 = hi; }
  if (S.sw.v0 < lo) { S.sw.v1 += lo - S.sw.v0; S.sw.v0 = lo; }
  if (S.sw.v1 > hi) { S.sw.v0 -= S.sw.v1 - hi; S.sw.v1 = hi; S.sw.v0 = Math.max(lo, S.sw.v0); }
}
function sndMinSpan(W) { return Math.max(TPS() / 100, W * TPS() / 2000); }       // 1칸 = 0.5ms 까지
function sndRanges(c, kind) { return ((fxOf(c, kind) || { p: { ranges: [] } }).p.ranges) || []; }
// 시각 t(소재 시간)의 처리 상태: "mute" | "fill" (결과 있음) | "pend" (채우기 만드는 중) | ""
function sndKindAt(c, t, done) {
  for (const r of sndRanges(c, "mute")) if (t >= r[0] && t < r[1]) return "mute";
  for (const r of sndRanges(c, "fill")) if (t >= r[0] && t < r[1]) return done ? "fill" : "pend";
  return "";
}
const WAVE_COL = { "": null, mute: "rgba(176,226,204,.16)", fill: "#e8a838", pend: "rgba(176,226,204,.25)" };
function sndDetail(cv, c, W, src) {
  const d = (S.wdet || {})[cv.id];
  const want = `${src}|${Math.round(S.sw.v0)}|${Math.round(S.sw.v1)}|${W}`;
  if (d && d.want === want) return d.ok ? d : null;
  if (!S.wdet) S.wdet = {};
  if (d && d.busy === want) return null;
  clearTimeout(S.wdetT && S.wdetT[cv.id]);
  S.wdetT = S.wdetT || {};
  S.wdetT[cv.id] = setTimeout(() => {
    S.wdet[cv.id] = { want: d && d.want, ok: d && d.ok, mn: d && d.mn, mx: d && d.mx, busy: want };
    api.wave_detail(c.id, Math.round(S.sw.v0), Math.round(S.sw.v1), W).then(r => {
      if (!r || !r.ok) return;
      const dec = b => { const s = atob(b), a = new Int8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = (s.charCodeAt(i) << 24) >> 24; return a; };
      S.wdet[cv.id] = { want: `${r.src}|${r.a}|${r.b}|${r.n}`, ok: true, mn: dec(r.mn), mx: dec(r.mx) };
      drawSndCanvas(cv);
    });
  }, 120);
  return null;
}
function drawSndCanvas(cv) {
  const c = findClip(cv.dataset.cid)[1]; if (!c) return;
  sndEnsure(c);
  const sd = SND()[c.id], done = !!(sd && sd.state === "done"), wk = sd && sd.wave && S.waves[sd.wave] ? sd.wave : c.media, w = S.waves[wk];
  const big = cv.id === "bigWave", foot = big ? 16 : 0;
  const W = cv.width = Math.max(100, Math.round(cv.clientWidth)), H = cv.height = Math.max(40, Math.round(cv.clientHeight)), g = cv.getContext("2d");
  const WH = H - foot, mid = WH / 2, base = getComputedStyle(document.documentElement).getPropertyValue("--wave").trim() || "#4b8f70";
  g.clearRect(0, 0, W, H);
  const span = S.sw.v1 - S.sw.v0, x = t => (t - S.sw.v0) / span * W, tAtX = i => S.sw.v0 + (i + 0.5) / W * span;
  const comp = v => Math.sign(v) * Math.pow(Math.abs(v), 0.6);
  const det = sndDetail(cv, c, W, wk);
  for (let i = 0; i < W; i++) {
    const k = sndKindAt(c, tAtX(i), done);
    g.fillStyle = WAVE_COL[k] || base;
    let top, bot;
    if (det) { top = comp(det.mx[i] / 127); bot = comp(det.mn[i] / 127); }
    else if (w) {
      const s0 = S.sw.v0 / TPS() * 100 + i * span / TPS() * 100 / W, i0 = Math.floor(s0), i1 = Math.max(i0 + 1, Math.floor(s0 + span / TPS() * 100 / W));
      let v = 0; for (let q = i0; q < i1 && q < w.length; q++) if (w[q] > v) v = w[q];
      top = v / 255; bot = -top;
    } else continue;
    const y0 = mid - top * (WH / 2 - 2), y1 = mid - bot * (WH / 2 - 2);
    if (y1 - y0 >= 0.5) g.fillRect(i, y0, 1, Math.max(1, y1 - y0));
  }
  for (const r of sndRanges(c, "mute")) {                       // 무음: 납작한 선 + 옅은 덮개
    const l = Math.max(0, x(r[0])), rr = Math.min(W, x(r[1])); if (rr <= l) continue;
    g.fillStyle = "rgba(150,150,160,.14)"; g.fillRect(l, 0, rr - l, WH);
    g.fillStyle = "rgba(220,220,225,.85)"; g.fillRect(l, Math.round(mid), rr - l, 1);
  }
  for (const r of sndRanges(c, "fill")) {
    const l = Math.max(0, x(r[0])), rr = Math.min(W, x(r[1])); if (rr <= l) continue;
    if (done) { g.fillStyle = "rgba(232,168,56,.10)"; g.fillRect(l, 0, rr - l, WH); continue; }
    g.save(); g.beginPath(); g.rect(l, 0, rr - l, WH); g.clip();          // 만드는 중: 빗금
    g.strokeStyle = "rgba(232,168,56,.55)"; g.lineWidth = 1;
    for (let q = l - WH; q < rr; q += 7) { g.beginPath(); g.moveTo(q, WH); g.lineTo(q + WH, 0); g.stroke(); }
    g.restore();
  }
  const lo = x(c.src_in), hi = x(c.src_in + c.dur);
  g.fillStyle = "rgba(0,0,0,.45)"; if (lo > 0) g.fillRect(0, 0, lo, WH); if (hi < W) g.fillRect(hi, 0, W - hi, WH);
  if (S.sws && S.sws.b > S.sws.a) {
    const l = x(S.sws.a), r = x(S.sws.b);
    g.fillStyle = "rgba(229,72,77,.18)"; g.fillRect(l, 0, r - l, WH);
    g.strokeStyle = "#e5484d"; g.lineWidth = 1; g.strokeRect(l + 0.5, 0.5, Math.max(1, r - l - 1), WH - 1);
  }
  const ph = x(S.pos - c.start + c.src_in);
  if (ph >= 0 && ph <= W) { g.fillStyle = "#fff"; g.fillRect(Math.round(ph), 0, 1, WH); }
  if (big) {                                                     // 아래 눈금 (타임라인 시각)
    g.fillStyle = "rgba(0,0,0,.35)"; g.fillRect(0, WH, W, foot);
    const secs = span / TPS(), cands = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 30, 60];
    const step = cands.find(s => s / secs * W >= 90) || 60;
    const t0 = (c.start + S.sw.v0 - c.src_in) / TPS(), first = Math.ceil(t0 / step) * step;
    g.fillStyle = "#9a9ca3"; g.font = "10px sans-serif"; g.textBaseline = "middle";
    for (let s = first; s <= t0 + secs + 1e-9; s += step) {
      const px = (s - t0) / secs * W;
      g.fillRect(Math.round(px), WH, 1, 4);
      const dec = step < 0.01 ? 3 : step < 0.1 ? 2 : step < 1 ? 1 : 0;
      g.fillText(tc(Math.round(s * TPS())).replace(/:\d\d$/, "") + (dec ? (s % 1).toFixed(dec).slice(1) : ""), px + 3, WH + foot / 2 + 1);
    }
  }
}
function sndWaveDraw() {
  const bw = $("bigWave");
  if (bw && !findClip(bw.dataset.cid)[1]) closeBigSound();
  for (const cv of sndCanvases()) drawSndCanvas(cv);
  const c = sndClip(), sel = !!(S.sws && S.sws.b > S.sws.a);
  for (const b of document.querySelectorAll("[data-sndf]")) b.disabled = !sel;
  for (const bar of document.querySelectorAll(".sbar")) {      // 스크롤 막대
    const i = bar.firstElementChild; if (!c || !i) continue;
    const full = c.dur || 1, l = (S.sw.v0 - c.src_in) / full, w = (S.sw.v1 - S.sw.v0) / full;
    i.style.left = (l * 100) + "%"; i.style.width = Math.max(2, w * 100) + "%";
    bar.classList.toggle("all", w > 0.999);
  }
  const z = c && S.sw ? c.dur / (S.sw.v1 - S.sw.v0) : 1;
  for (const el of document.querySelectorAll(".swzv")) el.textContent = z < 1.05 ? "전체" : `×${z < 10 ? z.toFixed(1) : Math.round(z)}`;
  const rl = $("bsRange");
  if (rl && c) rl.textContent = sel ? `${tc(c.start + S.sws.a - c.src_in)} ~ ${tc(c.start + S.sws.b - c.src_in)} · ${((S.sws.b - S.sws.a) / TPS()).toFixed(3)}초` : "구간을 끌어서 고르세요";
}
function sndAt(e, cv) {
  const r = cv.getBoundingClientRect();
  return Math.round(S.sw.v0 + Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * (S.sw.v1 - S.sw.v0));
}
function sndClamp(c, t) { return Math.min(c.src_in + c.dur, Math.max(c.src_in, t)); }
function sndZoom(c, k, at) {
  const cv = sndCanvases()[0], W = cv ? cv.clientWidth : 300, min = sndMinSpan(Math.max(...sndCanvases().map(x => x.clientWidth), W));
  at = at == null ? (S.sws && S.sws.b > S.sws.a ? (S.sws.a + S.sws.b) / 2 : (S.sw.v0 + S.sw.v1) / 2) : at;
  let v0 = at - (at - S.sw.v0) * k, v1 = at + (S.sw.v1 - at) * k;
  if (v1 - v0 < min) { const m = (v0 + v1) / 2; v0 = m - min / 2; v1 = m + min / 2; }
  S.sw.v0 = v0; S.sw.v1 = v1; sndEnsure(c); sndWaveDraw();
}
function sndScroll(c, dt) { S.sw.v0 += dt; S.sw.v1 += dt; sndEnsure(c); sndWaveDraw(); }
document.addEventListener("pointerdown", e => {
  if (e.button !== 0) return;
  const bar = e.target.closest(".sbar");
  if (bar) {
    const c = sndClip(); if (!c) return;
    bar.setPointerCapture(e.pointerId);
    const r = bar.getBoundingClientRect(), th = bar.firstElementChild.getBoundingClientRect();
    const span = S.sw.v1 - S.sw.v0;
    if (e.clientX < th.left || e.clientX > th.right) {            // 막대 빈 곳: 그 자리로
      const t = c.src_in + (e.clientX - r.left) / r.width * c.dur;
      S.sw.v0 = t - span / 2; S.sw.v1 = t + span / 2; sndEnsure(c); sndWaveDraw();
    }
    S.sbd = { x0: e.clientX, v0: S.sw.v0, w: r.width, c };
    return;
  }
  const cv = e.target.closest("canvas.sndWv"); if (!cv) return;
  const c = findClip(cv.dataset.cid)[1]; if (!c) return;
  cv.setPointerCapture(e.pointerId);
  const t = sndClamp(c, sndAt(e, cv));
  S.swd = { a: t, c, cv }; S.sws = { a: t, b: t }; sndWaveDraw();
});
document.addEventListener("pointermove", e => {
  if (S.sbd) { const d = S.sbd, span = S.sw.v1 - S.sw.v0; S.sw.v0 = d.v0 + (e.clientX - d.x0) / d.w * d.c.dur; S.sw.v1 = S.sw.v0 + span; sndEnsure(d.c); sndWaveDraw(); return; }
  if (!S.swd) return;
  const t = sndClamp(S.swd.c, sndAt(e, S.swd.cv));
  S.sws = { a: Math.min(S.swd.a, t), b: Math.max(S.swd.a, t) }; sndWaveDraw();
});
document.addEventListener("pointerup", () => {
  if (S.sbd) { S.sbd = null; return; }
  if (!S.swd) return;
  const c = S.swd.c; S.swd = null;
  if (S.sws && S.sws.b - S.sws.a < (S.sw.v1 - S.sw.v0) / 400) { seek(c.start + S.sws.a - c.src_in, true); S.sws = null; }   // 그냥 누르면 그 자리로
  sndWaveDraw();
});
document.addEventListener("wheel", e => {
  const cv = e.target.closest("canvas.sndWv, .sbar"); if (!cv || !S.sw) return;
  e.preventDefault();
  const c = sndClip(); if (!c) return;
  if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY) || cv.classList.contains("sbar"))      // Shift+휠·옆 휠: 좌우로
    return sndScroll(c, (e.deltaX || e.deltaY) / 400 * (S.sw.v1 - S.sw.v0));
  sndZoom(c, e.deltaY > 0 ? 1.25 : 0.8, sndAt(e, cv));
}, { passive: false });
document.addEventListener("dblclick", e => {
  if (!e.target.closest("canvas.sndWv")) return;
  const c = sndClip(); if (c) { S.sw = { cid: c.id, v0: c.src_in, v1: c.src_in + c.dur }; sndWaveDraw(); }
});
document.addEventListener("click", e => {
  const z = e.target.closest("[data-swz]"); if (!z) return;
  const c = sndClip(); if (!c) return;
  const k = z.dataset.swz;
  if (k === "all") { S.sw.v0 = c.src_in; S.sw.v1 = c.src_in + c.dur; sndWaveDraw(); }
  else if (k === "sel" && S.sws && S.sws.b > S.sws.a) { const m = (S.sws.b - S.sws.a) * 0.15; S.sw.v0 = S.sws.a - m; S.sw.v1 = S.sws.b + m; sndEnsure(c); sndWaveDraw(); }
  else sndZoom(c, k === "in" ? 0.5 : 2);
});
// 크게 여는 소리 편집 화면 (타임라인 자리 — 영상은 가리지 않는다)
function openBigSound(c) {
  closeBigSound();
  const tl = $("timeline"), el = document.createElement("div");
  el.id = "bigSnd";
  el.innerHTML = `<div class="bsHead"><b>소리 편집</b><span class="dim bsName">${esc(c.name || "")}</span>
    <span class="bsZ"><button data-swz="out" title="축소">−</button><span class="swzv">전체</span><button data-swz="in" title="확대">+</button>
    <button data-swz="sel" title="고른 구간에 맞춰 확대">구간 확대</button><button data-swz="all" title="전체 보기">전체</button></span>
    <span id="bsRange" class="mono dim"></span><span class="sp"></span>
    <button data-sndf="play" disabled>▶ 듣기</button><button data-sndf="fill" disabled>배경 소리로 채우기</button><button data-sndf="mute" disabled>무음</button>
    <button data-act="bigClose" class="bsX" title="닫기 (Esc)">✕</button></div>
    <canvas id="bigWave" class="sndWv" data-cid="${c.id}"></canvas><div class="sbar big"><i></i></div>
    <div class="bsHelp dim">끌어서 구간 고르기 · 휠: 확대·축소 · Shift+휠 또는 아래 막대: 좌우로 · 두 번 눌러 전체 · Esc: 닫기</div>`;
  tl.appendChild(el);
  S.bigSnd = c.id; sndWaveDraw();
}
function closeBigSound() { const el = $("bigSnd"); if (el) el.remove(); S.bigSnd = null; }
document.addEventListener("click", e => {
  const a = e.target.closest("[data-act]"); if (!a) return;
  if (a.dataset.act === "bigOpen") { const c = sndClip(); if (c) openBigSound(c); }
  else if (a.dataset.act === "bigClose") closeBigSound();
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && $("bigSnd") && !S.modal) { e.preventDefault(); e.stopImmediatePropagation(); closeBigSound(); }
}, true);
function sndPlay(c, a, b) {
  seek(c.start + a - c.src_in, true);
  clearTimeout(S.sndTimer);
  api.play(true).then(r => {
    if (r && r.ok) { S.playing = r.playing; renderPlayhead(); }
    S.sndTimer = setTimeout(() => { if (S.playing) api.play(false).then(x => { if (x && x.ok) { S.playing = x.playing; renderPlayhead(); } }); }, (b - a) / TPS() * 1000 + 250);
  });
}
document.addEventListener("click", e => {
  const c = sndClip();
  const tr = c && findClip(c.id)[0];
  const f = e.target.closest("[data-sndf]");
  if (f && c && S.sws) {
    const t0 = c.start + S.sws.a - c.src_in, t1 = c.start + S.sws.b - c.src_in, k = f.dataset.sndf;
    if (k === "play") return sndPlay(c, S.sws.a, S.sws.b);
    const kw = { t0, t1, track_ids: [tr.id] };
    S.sws = null;
    return doOp(k === "fill" ? "fill_range" : "silence", kw).then(r => { if (r && r.ok) status(k === "fill" ? "비슷한 배경 소리로 채우는 중입니다" : "무음으로 만들었습니다"); });
  }
  const pl = e.target.closest("[data-sndp]");
  if (pl && c) { const [a, b] = pl.dataset.sndp.split(",").map(Number); return sndPlay(c, a, b); }
  const x = e.target.closest("[data-sndx]");
  if (x && c) {
    const [k, rr] = x.dataset.sndx.split(":"), [a, b] = rr.split(",").map(Number);
    return doOp(k === "fill" ? "unfill_range" : "unsilence", { t0: c.start + a - c.src_in, t1: c.start + b - c.src_in, track_ids: [tr.id] });
  }
  const w = e.target.closest("[data-sndw]");
  if (w && c) { const nb = fxOf(c, "nobgm"); if (nb) setNobgm([c.id], Object.assign({}, nb.p, { strong: w.dataset.sndw === "1" })); return; }
  const a = e.target.closest("[data-act]");
  if (a && a.dataset.act === "partsGet") partsAsk();
  else if (a && a.dataset.act === "partsStop") api.cancel_parts();
  else if (a && a.dataset.act === "sndRetry" && c) api.sound_retry(c.id).then(apply);
  else if (a && a.dataset.act === "fillRange") fillRange();
});
document.addEventListener("change", e => {
  const el = e.target.closest("[data-snd]"); if (!el) return;
  const c = sndClip(); if (!c) return;
  const nb = fxOf(c, "nobgm"), k = el.dataset.snd;
  if (k === "on") return setNobgm([c.id], el.checked ? nobgmDefault() : null);
  if (nb) setNobgm([c.id], Object.assign({}, nb.p, { [k]: el.checked }));
});
function trackRangeInspector(body) {
  const r = S.range, tr = S.v.tracks.find(t => t.id === r.tid);
  const filled = rangeMuted(r.t0, r.t1, null, "fill", r.tid), muted = rangeMuted(r.t0, r.t1, null, "mute", r.tid);
  $("insTitle").textContent = `고른 구간 · ${tr ? tr.name : "소리"}`;
  body.innerHTML = `<div class="prop"><span class="k">시작</span><span class="v mono">${tc(r.t0)}</span>
    <span class="k">끝</span><span class="v mono">${tc(r.t1)}</span><span class="k">길이</span><span class="v">${secsText(r.t1 - r.t0)}</span></div>
    <div class="btnCol"><button data-act="fillRange">${filled ? "배경 소리 채우기 풀기" : "비슷한 배경 소리로 채우기"}</button>
    <button data-cmd="silence"><kbd>Shift+S</kbd>${muted ? "무음 풀기" : "무음으로"}</button>
    <button data-cmd="delete"><kbd>Del</kbd>이 트랙에서만 지우기 (빈자리 남김)</button>
    <button data-cmd="clear_marks"><kbd>Esc</kbd>구간 풀기</button></div>
    <div class="note">이 소리 트랙에만 걸리는 구간입니다. '비슷한 배경 소리로 채우기'는 같은 소리 안에서 앞뒤와 가장 비슷한 배경 소리를 찾아 덮습니다 (Seedance 영상 첫머리 '딩' 소리 같은 것).</div>`;
}
// ── 소리 탭: 음량선 · 페이드 점 · 소리 겹쳐 잇기 · 소리 작업 모드 ─────────────────────
// 음량: 클립 안 노란 선을 위아래로 (무음 ~ +12dB, 두 번 누르면 점). 페이드: 선 양 끝 점을 좌우로.
const GMAX = Math.pow(10, 12 / 20);
function envAt(c, srcT) {             // 파형 높이에 음량·페이드를 반영 (보이는 크기는 파형처럼 0.6제곱)
  const db = dbAt(c, srcT), [fi, fo] = fadeOf(c), t = srcT - c.src_in;
  let k = db <= -60 ? 0 : Math.pow(Math.pow(10, db / 20), 0.6);
  const dk = duckH(c, c.start + t); if (dk < 1) k *= Math.pow(dk * dk, 0.6);
  if (fi && t < fi) k *= Math.max(0, t / fi);
  if (fo && t > c.dur - fo) k *= Math.max(0, (c.dur - t) / fo);
  return k;
}
// 끄는 동안에는 S.volLive[클립] = {db, pts, fade}의 값을 먼저 보여 준다
function live(c) { return (S.volLive && S.volLive[c.id]) || {}; }
function gainOf(c) { const l = live(c); if (l.db !== undefined) return l.db; const f = fxOf(c, "gain"); return f ? +f.p.db : 0; }
function ptsOf(c) { const l = live(c); if (l.pts) return l.pts; const f = fxOf(c, "gain"); return (f && f.p.pts) || []; }
function fadeOf(c) { const l = live(c); if (l.fade) return l.fade; const f = fxOf(c, "fade"); return f ? [f.p.fin || 0, f.p.fout || 0] : [0, 0]; }
function pAt(c, srcT) {                // 그 자리의 선 높이 0~1 (점 사이는 곧은 선 — prep.gain_curve와 같은 식)
  const ps = ptsOf(c); if (!ps.length) return dbToP(gainOf(c));
  if (srcT <= ps[0][0]) return dbToP(ps[0][1]);
  for (let i = 1; i < ps.length; i++) if (srcT <= ps[i][0]) { const [a, x] = ps[i - 1], [b, y] = ps[i]; return dbToP(x) + (dbToP(y) - dbToP(x)) * (srcT - a) / (b - a); }
  return dbToP(ps[ps.length - 1][1]);
}
function dbAt(c, srcT) { const p = pAt(c, srcT); return p <= 0 ? -60 : Math.max(-60, 20 * Math.log10(p * p * GMAX)); }
function dbToP(db) { return db <= -60 ? 0 : Math.sqrt(Math.pow(10, db / 20) / GMAX); }
function pToDb(p) { if (p <= 0.03) return -60; let db = 20 * Math.log10(p * p * GMAX); if (Math.abs(db) < 0.6) db = 0; return Math.max(-60, Math.min(12, Math.round(db * 10) / 10)); }
function dbText(db) { return db <= -60 ? "무음" : (db > 0 ? "+" : "") + db.toFixed(1) + " dB"; }
function volText(c) { const ps = ptsOf(c); if (!ps.length) return dbText(gainOf(c)); const v = ps.map(x => x[1]); return `점 ${ps.length}개 (${dbText(Math.min(...v))} ~ ${dbText(Math.max(...v))})`; }
function volGeo() { const H = LANE_H.audio - 6, top = 15; return { top, wh: Math.max(10, H - top - 3) }; }
function volHtml(c, w) {
  const [fi, fo] = fadeOf(c), g = volGeo(), bot = g.top + g.wh, Y = t => g.top + (1 - pAt(c, c.src_in + t)) * g.wh;
  const xi = Math.min(t2x(fi), w), xo = Math.max(0, w - t2x(fo)), n = v => v.toFixed(1);
  const inside = ptsOf(c).map((p, i) => [p[0] - c.src_in, p[1], i]).filter(p => p[0] >= 0 && p[0] <= c.dur);
  const yi = Y(Math.min(fi, c.dur)), yo = Y(Math.max(0, c.dur - fo));
  const mid = [[xi, yi], ...inside.map(p => [t2x(p[0]), Y(p[0])]).filter(p => p[0] > xi && p[0] < xo), [Math.max(xi, xo), yo]].map(p => p.map(n).join()).join(" ");
  const line = `${fi ? `0,${bot} ` : ""}${mid}${fo ? ` ${n(w)},${bot}` : ""}`;
  const on = gainOf(c) || inside.length || fi || fo;
  return `<svg class="env${on ? " on" : ""}" width="${w}" height="${bot + 3}"><polyline class="ln0" points="${line}"/><polyline class="ln" points="${line}"/><polyline class="vol" points="${mid}"><title>음량 ${volText(c)} — 위아래로 끌기 · 두 번 누르면 점</title></polyline></svg>
    <div class="fdot l${fi ? " on" : ""}" style="left:${Math.max(0, xi - 5)}px;top:${yi - 5}px" title="페이드 인 ${secsText(fi)} — 좌우로 끌기"></div>
    <div class="fdot r${fo ? " on" : ""}" style="left:${Math.max(0, Math.min(w - 13, xo - 6))}px;top:${yo - 5}px" title="페이드 아웃 ${secsText(fo)} — 좌우로 끌기"></div>` +
    inside.map(([t, db, i]) => `<div class="vpt" data-i="${i}" style="left:${t2x(t) - 5}px;top:${Y(t) - 5}px" title="음량 점 ${dbText(db)} — 끌어서 옮기기 · 오른쪽 클릭으로 지우기"></div>`).join("");
}
// ── 대사·효과음이 날 때 배경음악 낮추기 (중간본 61). 어디가 낮아지는지는 파이썬(nfcore/duck.py)이 계산해 S.v.duck으로 준다
const duckOfClip = id => { if (S.v.duck !== duckOfClip.of) { duckOfClip.of = S.v.duck; duckOfClip.by = {}; for (const m of S.v.duck || []) (duckOfClip.by[m.clip] = duckOfClip.by[m.clip] || []).push(m); } return duckOfClip.by[id] || []; };
function duckH(c, t) {                 // 낮춘 높이 0~1 (duck.curve와 같은 식)
  let h = 1;
  for (const m of duckOfClip(c.id)) if (!m.skip && t > m.a - m.in && t < m.b + m.out) {
    const w = Math.max(0, Math.min(1, (t - m.a + m.in) / m.in, (m.b + m.out - t) / m.out)), low = m.db <= -60 ? 0 : Math.pow(10, m.db / 40);
    h = Math.min(h, 1 + (low - 1) * w);
  }
  return h;
}
function duckHtml(c, w) {
  const ms = duckOfClip(c.id); if (!ms.length) return "";
  const g = volGeo(), H = g.top + g.wh + 3; let out = "", line = "";
  for (const m of ms) {
    const x0 = Math.max(0, t2x(m.a - m.in - c.start)), x1 = Math.min(w, t2x(m.b + m.out - c.start)); if (x1 <= x0) continue;
    const by = findClip(m.by)[1];
    out += `<div class="dkz${m.skip ? " skip" : ""}" style="left:${x0}px;width:${Math.max(2, x1 - x0)}px"></div>`;
    const mid = Math.max(x0, Math.min(x1, (Math.max(0, t2x(m.a - c.start)) + Math.min(w, t2x(m.b - c.start))) / 2));
    if (x1 - x0 > 14) out += `<button class="dkb${m.skip ? " skip" : ""}" data-dk="${S.v.duck.indexOf(m)}" style="left:${mid}px" title="${m.skip ? "여기는 낮추지 않습니다" : `'${esc(by ? by.name : "")}' 소리가 나는 동안 ${m.db} dB 낮춥니다`} — 눌러서 바꾸기">${m.skip ? "그대로" : x1 - x0 > 64 ? `낮춤 ${Math.round(m.db)}` : "↓"}</button>`;
    if (m.skip) continue;
    const ts = [m.a - m.in, m.a, m.b, m.b + m.out, ...ptsOf(c).map(p => p[0] - c.src_in + c.start)].map(t => Math.max(c.start, Math.min(c.start + c.dur, t))).filter(t => t >= m.a - m.in && t <= m.b + m.out).sort((a, b) => a - b);
    line += `<polyline class="dkl" points="${ts.map(t => `${t2x(t - c.start).toFixed(1)},${(g.top + (1 - pAt(c, c.src_in + t - c.start) * duckH(c, t)) * g.wh).toFixed(1)}`).join(" ")}"/>`;
  }
  return out + (line ? `<svg class="dks" width="${w}" height="${H}">${line}</svg>` : "");
}
$("scroller").addEventListener("click", e => { const b = e.target.closest(".dkb"); if (b) duckMenu(e, +b.dataset.dk); });
function duckMenu(e, k) {
  const m = (S.v.duck || [])[k]; if (!m) return;
  showMenu(e.clientX, e.clientY, duckMarkItems(m));
}
function duckMarkItems(m) {
  const by = findClip(m.by)[1], skip = on => doOp("duck_skip", { clip_id: m.by, s0: m.s0, s1: m.s1, skip: on }).then(r => { if (r && r.ok) status(on ? "이 자리는 배경음악을 그대로 둡니다" : "이 자리에서 다시 낮춥니다"); });
  return [m.skip ? ["여기도 다시 낮추기", () => skip(false)] : ["여기는 낮추지 않기", () => skip(true)],
    ["이 음악 클립은 낮추지 않기", () => doOp("set_noduck", { clip_id: m.clip, on: true })],
    [`낮추기 설정 열기 (${by ? by.name : ""})`, () => openSound(by)],
    ["배경음악 낮추기 빼기 (전부)", () => duckOff([m.by])]];
}
function duckItems(c, clientX) {       // 소리 클립 오른쪽 클릭
  const t = tAt(clientX), m = duckOfClip(c.id).find(x => t >= x.a - x.in && t <= x.b + x.out), out = [], ids = selSoundIds();
  if (m) out.push(...duckMarkItems(m), "-");
  if (fxOf(c, "noduck")) out.push(["이 음악 클립도 다시 낮추기", () => doOp("set_noduck", { clip_id: c.id, on: false })], "-");
  out.push(...(fxOf(c, "duck") ? [["배경음악 낮추기 설정 열기", () => openSound(c)], ["배경음악 낮추기 빼기", () => duckOff(ids)]] : [["이 소리가 날 때 배경음악 낮추기", () => duckOn(ids)]]), "-");
  return out;
}
function duckOn(ids, cfg) {
  return api.duck_on(ids, cfg || {}).then(r => {
    if (!r.ok) { renderInspector(); return toast(r.error, { err: true }); }
    apply(r);
    if (cfg && !cfg.find) return;
    if (!r.found) toast("이 소리에서 소리가 나는 곳을 찾지 못했습니다. 오른쪽 칸에서 '클립 내내'로 바꿀 수 있습니다");
    else status(`소리가 나는 ${r.found}곳에서 배경음악을 낮춥니다. 초록 표시를 누르면 그 자리만 그대로 둘 수 있습니다`);
  });
}
function duckOff(ids) { return doOp("set_duck", { clip_ids: ids, p: null }); }
function duckPanel(tr, c) {
  const f = fxOf(c, "duck");
  if (!f) return `<h4>배경음악 낮추기</h4><div class="btnCol"><button data-dkon="${c.id}" title="이 소리가 나는 동안 다른 트랙의 배경음악을 저절로 낮추고, 끝나면 되돌립니다">이 소리가 날 때 배경음악 낮추기</button>${fxOf(c, "noduck") ? `<button data-ndoff="${c.id}">이 음악 클립도 다시 낮추기</button>` : ""}</div>${fxOf(c, "noduck") ? '<div class="note">이 음악 클립은 낮추지 않기로 해 두었습니다.</div>' : ""}`;
  const p = f.p, row = (k, lab, lo, hi, st, v, txt) => `<span class="k">${lab}</span><span class="v"><input type="range" min="${lo}" max="${hi}" step="${st}" value="${v}" data-dkv="${k}" style="width:110px"> <span data-dkt="${k}">${txt}</span></span>`;
  const auds = trackOrder().filter(t => t.kind === "audio" && t.id !== tr.id);
  return `<h4>배경음악 낮추기</h4><div class="prop" data-dkc="${c.id}">
    ${row("db", "낮추는 정도", -36, -3, 1, p.db, `${p.db} dB`)}
    ${row("in", "내려가는 시간", .05, 3, .05, p.in / TPS(), `${(p.in / TPS()).toFixed(2)}초`)}
    ${row("out", "돌아오는 시간", .05, 5, .05, p.out / TPS(), `${(p.out / TPS()).toFixed(2)}초`)}
    <span class="k">낮출 때</span><span class="v"><label><input type="radio" name="dkall" data-dkall="0"${p.all ? "" : " checked"}> 소리가 나는 동안만</label><br><label><input type="radio" name="dkall" data-dkall="1"${p.all ? " checked" : ""}> 클립 내내</label></span>
    <span class="k">낮출 트랙</span><span class="v">${auds.map(t => `<label><input type="checkbox" data-dkto="${t.id}"${(p.to || []).includes(t.id) ? " checked" : ""}> ${esc(t.name)}${t.clips[0] ? ` <span class="dim">${esc(t.clips[0].name.slice(0, 16))}</span>` : ""}</label>`).join("<br>") || "다른 소리 트랙이 없습니다"}</span></div>
    <div class="btnCol"><button data-dkfind="${c.id}" title="소리가 나는 곳을 파형에서 다시 찾습니다 (배경음악 없애기를 한 뒤에 쓰면 더 정확합니다)">소리 나는 곳 다시 찾기</button><button data-dkoff="${c.id}">배경음악 낮추기 빼기</button></div>
    <div class="note">음악 클립의 초록 표시를 누르면 그 자리만 그대로 둘 수 있습니다. 음악에 점을 찍어 직접 맞춘 구간은 건드리지 않습니다.</div>`;
}
document.addEventListener("click", e => {
  const nd = e.target.closest("[data-ndoff]"); if (nd) return doOp("set_noduck", { clip_id: nd.dataset.ndoff, on: false });
  const a = e.target.closest("[data-dkon],[data-dkoff],[data-dkfind]"); if (!a) return;
  const id = a.dataset.dkon || a.dataset.dkoff || a.dataset.dkfind, ids = selSoundIds().includes(id) ? selSoundIds() : [id];
  if (a.dataset.dkon) duckOn(ids); else if (a.dataset.dkoff) duckOff(ids); else duckOn(ids, { find: true });
});
document.addEventListener("input", e => {
  const k = e.target.dataset && e.target.dataset.dkv; if (!k) return;
  document.querySelector(`[data-dkt="${k}"]`).textContent = k === "db" ? `${e.target.value} dB` : `${(+e.target.value).toFixed(2)}초`;
});
document.addEventListener("change", e => {
  const d = e.target.dataset || {}, box = e.target.closest && e.target.closest("[data-dkc]"); if (!box) return;
  const id = box.dataset.dkc;
  if (d.dkv) duckOn([id], { [d.dkv]: d.dkv === "db" ? +e.target.value : Math.round(e.target.value * 100) * TPS() / 100 });
  else if (d.dkall) duckOn([id], { all: d.dkall === "1" });
  else if (d.dkto) duckOn([id], { to: [...box.querySelectorAll("[data-dkto]:checked")].map(x => x.dataset.dkto) });
});
function redrawVol(ids) {              // 끄는 동안 그 클립의 선과 파형만 다시 그린다
  for (const id of ids) {
    const ce = document.querySelector(`.lane > .clip[data-cid="${id}"]`), c = findClip(id)[1]; if (!ce || !c) continue;
    ce.querySelectorAll(".env, .fdot, .vpt, .dkz, .dkb, .dks").forEach(x => x.remove());
    ce.insertAdjacentHTML("beforeend", duckHtml(c, Math.max(2, t2x(c.dur))) + volHtml(c, Math.max(2, t2x(c.dur))));
    const cv = ce.querySelector("canvas.wave"); if (cv) drawWave(cv);
  }
}
function srcAt(c, clientX) { return Math.round(Math.max(0, Math.min(c.dur, tAt(clientX) - c.start)) + c.src_in); }
function volGrab(kind, c, ce, e, i) {
  if (kind === "fade") return {};
  const ps = ptsOf(c), t = srcAt(c, e.clientX), g = volGeo(), y = (e.clientY - ce.getBoundingClientRect().top - g.top) / g.wh;
  const p0 = kind === "vpt" ? dbToP(ps[i][1]) : pAt(c, t);
  let seg = null;                      // 점 사이의 선을 끌면 양쪽 점만 함께 (그 부분만), 점 바깥은 끝 점, Shift는 전체
  if (kind === "vol" && ps.length) { const k = ps.findIndex(p => p[0] >= t); seg = k < 0 ? [ps.length - 1] : k === 0 ? [0] : [k - 1, k]; }
  const many = kind === "vol" ? [...partners(S.sel)].filter(id => id !== c.id).map(findClip).filter(([tr, x]) => tr && tr.kind === "audio" && !tr.lock && x.media).map(([, x]) => x) : [];
  return { ps, p0, off: p0 - (1 - y), seg, keep: kind === "vol" && seg && seg.length === 2 ? guards(ps, seg) : null, many, db0: gainOf(c), ids: [c.id, ...many.map(x => x.id)] };
}
// 점 두 개 사이만 바꾸기: 바깥이 평평하면 0.1초 밖에 원래 크기를 지키는 점을 하나씩 넣는다 (중간본 61)
const GUARD = () => TPS() / 10;
function guards(ps, [i, j]) {
  const [a, x] = ps[i], [b, y] = ps[j], R = GUARD(), pv = ps[i - 1], nx = ps[j + 1], out = [];
  if (a > 0 && (!pv || (Math.abs(pv[1] - x) < .1 && a - pv[0] > R))) out.push([Math.max(0, a - R), x]);
  if (!nx || (Math.abs(nx[1] - y) < .1 && nx[0] - b > R)) out.push([b + R, y]);
  return out;
}
function zoneAt(c, t) {                // 그 자리의 '바탕과 다르게 맞춰 둔 구간' 점 번호들 (지키는 점까지)
  const ps = ptsOf(c); if (ps.length < 3) return null;
  const base = ps[0][1], off = k => ps[k] && Math.abs(ps[k][1] - base) > .1;
  let k = ps.findIndex((p, i) => (off(i) || off(i + 1)) && ps[i + 1] && p[0] <= t && t <= ps[i + 1][0]); if (k < 0) return null;
  if (!off(k)) k++;
  let a = k, b = k; while (off(a - 1)) a--; while (off(b + 1)) b++;
  return a > 0 && b < ps.length - 1 ? [a - 1, b + 1] : null;
}
const lift = (v, d) => v <= -60 ? v : Math.max(-60, Math.min(12, Math.round((v + d) * 100) / 100));    // ops.shift_audio와 같은 규칙
function dragVol(e, d) {
  if (!d.ce.isConnected) d.ce = document.querySelector(`.lane > .clip[data-cid="${d.c.id}"]`) || d.ce;      // 끄는 동안 뒤 작업이 끝나 막대가 새로 그려지면 새 막대로 (옛 막대는 자리가 0이라 무음으로 떨어졌다)
  if (!d.ce.isConnected) return;
  const c = d.c, r = d.ce.getBoundingClientRect(), g = volGeo(), L = {};
  if (d.type === "fade") {
    S.volLive = null;
    const [fi, fo] = fadeOf(c), t = tAt(e.clientX);
    let v = d.side === "l" ? t - c.start : c.start + c.dur - t;
    v = Math.max(0, Math.min(c.dur - (d.side === "l" ? fo : fi), Math.round(v / (TPS() / 100)) * (TPS() / 100)));   // 0.01초 단위
    if (v < TPS() / 50) v = 0;
    L[c.id] = { fade: d.side === "l" ? [v, fo] : [fi, v] };
    d.steps = [["set_audio", { clip_id: c.id, [d.side === "l" ? "fin" : "fout"]: v }]];
    volTip(e, `페이드 ${d.side === "l" ? "인" : "아웃"} ${v ? (v / TPS()).toFixed(2) + "초" : "없음"}`);
  } else {
    const db = pToDb(Math.min(1, Math.max(0, 1 - (e.clientY - r.top - g.top) / g.wh + d.off)));
    const from = d.p0 <= 0 ? -60 : 20 * Math.log10(d.p0 * d.p0 * GMAX), delta = db <= -60 ? -72 : db - from;
    if (d.type === "vpt") {
      const flat = Math.abs(e.clientX - d.x0) >= 4 && Math.abs(e.clientY - d.y0) < 6;       // 옆으로만 끌면 높이는 그대로
      const ps = d.ps.map(p => [...p]), lo = d.i ? ps[d.i - 1][0] + 1 : 0, hi = d.i < ps.length - 1 ? ps[d.i + 1][0] - 1 : Infinity;
      ps[d.i] = [Math.max(lo, Math.min(hi, Math.abs(e.clientX - d.x0) < 4 ? ps[d.i][0] : srcAt(c, e.clientX))), flat ? ps[d.i][1] : db];
      L[c.id] = { pts: ps };
      d.steps = [["set_audio", { clip_id: c.id, pts: ps }]];
    } else if (d.ps.length && !d.many.length) {
      const ps = d.ps.map(([t, v], k) => [t, e.shiftKey || d.seg.includes(k) ? (v <= -60 && delta > 0 ? db : lift(v, delta)) : v]);
      if (d.keep && !e.shiftKey && Math.abs(delta) > .1) ps.push(...d.keep), ps.sort((a, b) => a[0] - b[0]);
      L[c.id] = { pts: ps };
      d.steps = [["set_audio", { clip_id: c.id, pts: ps }]];
    } else {
      const all = [c, ...(d.p0 > 0 ? d.many : [])];
      d.steps = [];
      for (const x of all) {
        const f = fxOf(x, "gain"), b = f ? +f.p.db : 0, ps = (f && f.p.pts) || [];
        if (x === c && !ps.length) { L[x.id] = { db }; d.steps.push(["set_audio", { clip_id: x.id, db }]); }
        else { L[x.id] = { db: lift(b, delta), pts: ps.map(([t, v]) => [t, lift(v, delta)]) }; d.steps.push(["shift_audio", { clip_ids: [x.id], d: delta }]); }
      }
    }
    volTip(e, dbText(db) + (d.many.length && d.p0 > 0 ? ` · 소리 ${d.ids.length}개 함께` : ""));
  }
  S.volLive = L;
  redrawVol(Object.keys(L));
}
function volTip(e, text) {
  let el = $("volTip");
  if (!e) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement("div"); el.id = "volTip"; document.body.appendChild(el); }
  el.textContent = text; $("status").textContent = text;
  el.style.left = Math.min(innerWidth - el.offsetWidth - 8, e.clientX + 14) + "px"; el.style.top = Math.max(4, e.clientY - 30) + "px";
}
function addVolPoint(c, clientX) {
  const t = srcAt(c, clientX), ps = ptsOf(c), db = Math.round(dbAt(c, t) * 10) / 10;
  doOp("set_audio", { clip_id: c.id, pts: [...ps, [t, db]] }).then(r => { if (r.ok) status(ps.length ? "두 점 사이의 노란 선을 위아래로 끌면 그 사이만 작아지거나 커집니다 (바깥은 그대로)" : "점을 넣었습니다. 바꿀 부분의 다른 쪽 끝에도 노란 선을 두 번 눌러 점을 하나 더 넣으세요"); });
}
function volItems(c, i, clientX) {     // 오른쪽 클릭 메뉴
  const ps = ptsOf(c), out = [], z = clientX === undefined ? null : zoneAt(c, srcAt(c, clientX));
  if (z) out.push(["이 구간 원래 크기로", () => doOp("set_audio", { clip_id: c.id, pts: ps.filter((_, k) => k < z[0] || k > z[1]) })]);
  if (i !== undefined && ps[i]) out.push(["이 음량 점 지우기", () => doOp("set_audio", { clip_id: c.id, pts: ps.filter((_, k) => k !== i) })]);
  if (ps.length) out.push(["음량 점 모두 지우기", () => doOp("set_audio", { clip_id: c.id, pts: [] })]);
  const ids = [...partners(S.sel)].filter(id => { const [tr, x] = findClip(id); return tr && tr.kind === "audio" && !tr.lock && x.media && (gainOf(x) || ptsOf(x).length); });
  if (ids.length) out.push([`음량 0 dB로 되돌리기${ids.length > 1 ? ` (소리 ${ids.length}개)` : ""}`, () => api.batch(ids.map(id => ["set_audio", { clip_id: id, db: 0 }]), "음량 되돌리기").then(apply)]);
  return out.length ? [...out, "-"] : [];
}
// 소리 겹쳐 잇기 띠 (사용자가 정한 것만 보인다 — 자르기·컷 연결이 자동으로 거는 짧은 겹침은 숨김)
function xfBandHtml(x) {
  const [, l] = findClip(x.left); if (!l) return "";
  const cut = l.start + l.dur, L = x.p.len, w = Math.max(6, t2x(L));
  return `<div class="trband xf${S.selSeam === x.id ? " sel" : ""}" data-sid="${x.id}" style="left:${t2x(cut - L / 2)}px;width:${w}px"
    title="소리 겹쳐 잇기 · ${secsText(L)}\\n양 끝을 끌어 길이 조절 · 눌러서 고른 뒤 Delete로 풀기"><div class="cut" style="left:${t2x(L / 2)}px"></div>
    <div class="tl">${w > 70 ? "겹쳐 잇기" : ""}</div><div class="bh l"></div><div class="bh r"></div></div>`;
}
function dragXf(e, d) {
  const x = d.seam, [, l] = findClip(x.left), [, r] = findClip(x.right); if (!l || !r) return;
  const cut = l.start + l.dur, t = tAt(e.clientX);
  let L = Math.round(2 * Math.abs(t - cut) / (TPS() / 100)) * (TPS() / 100);
  L = Math.max(TPS() / 100, Math.min(L, 2 * Math.min(l.dur, r.dur)));
  d.len = L;
  const el = document.querySelector(`.trband[data-sid="${x.id}"]`);
  if (el) { el.style.left = t2x(cut - L / 2) + "px"; el.style.width = Math.max(6, t2x(L)) + "px"; const c = el.querySelector(".cut"); if (c) c.style.left = t2x(L / 2) + "px"; }
  $("status").textContent = `소리 겹쳐 잇기 ${(L / TPS()).toFixed(2)}초`;
}
const XF_LENS = [[0.01, "0.01초"], [0.1, "0.1초"], [0.5, "0.5초"], [1, "1초"]];
function xfPair(c, clientX) {                        // 오른쪽 클릭한 자리에서 가까운 쪽 경계의 맞닿은 짝
  const [tr] = findClip(c.id), i = tr.clips.findIndex(x => x.id === c.id), t = tAt(clientX);
  const prev = tr.clips[i - 1], next = tr.clips[i + 1];
  const pa = prev && prev.start + prev.dur === c.start ? [prev, c] : null, pb = next && next.start === c.start + c.dur ? [c, next] : null;
  if (pa && pb) return t - c.start < c.start + c.dur - t ? pa : pb;
  return pa || pb;
}
function xfItems(c, clientX) {
  const pr = xfPair(c, clientX); if (!pr) return [];
  const [a, b] = pr, ex = S.v.seams.find(x => x.kind === "xfade" && x.left === a.id && x.right === b.id && x.p && x.p.len);
  const items = XF_LENS.map(([sec, lab]) => [`소리 겹쳐 잇기 ${lab}${ex && Math.abs(ex.p.len - sec * TPS()) < 2 ? " ✓" : ""}`,
    () => doOp("set_xfade", { left: a.id, right: b.id, length: Math.round(sec * TPS()) }).then(r => { if (r && r.ok) status(`두 소리를 ${lab} 겹쳐 이었습니다 (띠 양 끝을 끌어 길이 조절)`); })]);
  if (ex) items.push(["겹쳐 잇기 풀기", () => doOp("set_xfade", { left: a.id, right: b.id, length: 0 })]);
  return ["-", ...items];
}
function xfTarget(clientX, clientY) {
  const auds = S.v.tracks.filter(t => t.kind === "audio" && t.clips.length > 1 && !t.lock);
  if (!auds.length) return null;
  let tr = null;
  for (const el of document.querySelectorAll('.lane[data-kind="audio"]')) {
    const r = el.getBoundingClientRect();
    if (clientY >= r.top && clientY < r.bottom) tr = auds.find(t => t.id === el.dataset.tid) || null;
  }
  tr = tr || auds[0];
  const t = tAt(clientX); let best = null;
  tr.clips.forEach((c, i) => { const n = tr.clips[i + 1]; if (n && n.start === c.start + c.dur) { const d = Math.abs(c.start + c.dur - t); if (!best || d < best.d) best = { d, at: c.start + c.dur, left: c.id, right: n.id, tid: tr.id }; } });
  return best;
}
function xfGhost(tg) {
  document.querySelectorAll(".trband.ghost").forEach(x => x.remove());
  if (!tg) return;
  const lane = document.querySelector(`.lane[data-tid="${tg.tid}"]`); if (!lane) return;
  const L = TPS() / 2, el = document.createElement("div");
  el.className = "trband xf ghost"; el.style.left = t2x(tg.at - L / 2) + "px"; el.style.width = Math.max(6, t2x(L)) + "px";
  el.innerHTML = `<div class="tl">겹쳐 잇기</div>`; lane.appendChild(el);
}
// 소리 작업 모드 (왼쪽 아래 '소리')
function laneHeights() {
  const h = S.settings.lane_h || {}, snd = S.mode === "sound";
  LANE_H.audio = snd ? h.sound || 96 : h.audio || 60; LANE_H.video = snd ? 44 : 64;
}
$("headList").addEventListener("pointerdown", e => {
  if (!e.target.classList.contains("hz") || e.button !== 0) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const y0 = e.clientY, h0 = LANE_H.audio;
  const mv = x => { LANE_H.audio = Math.max(46, Math.min(260, Math.round(h0 + y0 - x.clientY))); renderTimeline(); $("status").textContent = `소리 트랙 높이 ${LANE_H.audio}`; };
  const up = () => {
    window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up);
    if (LANE_H.audio === h0) return;
    S.settings.lane_h = { ...(S.settings.lane_h || {}), [S.mode === "sound" ? "sound" : "audio"]: LANE_H.audio };
    api.set_setting("lane_h", S.settings.lane_h); renderStatus();
  };
  window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up);
}, true);
function setMode(m) {
  S.mode = m; S.nfcSel = null; S.lv = S.gd = null;
  document.body.classList.toggle("mode-sound", m === "sound");
  laneHeights();
  for (const b of document.querySelectorAll("#nav [data-mode]")) b.classList.toggle("on", b.dataset.mode === m);
  renderTimeline(); renderInspector();
  status(m === "sound" ? "소리 작업: 노란 선을 위아래로 끌어 음량, 양 끝 점을 좌우로 끌어 페이드, 맞닿은 곳을 오른쪽 클릭해 겹쳐 잇기" : "편집");
}
document.addEventListener("click", e => { const b = e.target.closest("#nav [data-mode]"); if (b && !b.disabled) setMode(b.dataset.mode); });
function soundValuesHelp() {
  return `<div class="keys"><span>노란 선 위아래</span><span>음량 (무음 ~ +12 dB)</span><span>노란 선 두 번 누르기</span><span>점 넣기 — 점 두 개 사이의 선을 끌면 그 사이만</span><span>점 있는 선 Shift+끌기</span><span>전체를 함께</span><span>선 양 끝 점</span><span>페이드 인 · 아웃</span>
    <span>맞닿은 곳 오른쪽 클릭</span><span>소리 겹쳐 잇기</span><span>소리 클립 고르고 눈금자 Shift+끌기</span><span>그 트랙만의 구간</span></div>`;
}
function soundValues(tr, c) {
  const [fi, fo] = fadeOf(c), db = gainOf(c);
  const xf = (l, r) => { const x = S.v.seams.find(s => s.kind === "xfade" && s.left === l && s.right === r && s.p && s.p.len); return x ? secsText(x.p.len) : "없음"; };
  const i = tr.clips.findIndex(x => x.id === c.id), prev = tr.clips[i - 1], next = tr.clips[i + 1];
  const pv = prev && prev.start + prev.dur === c.start ? xf(prev.id, c.id) : "—", nx = next && next.start === c.start + c.dur ? xf(c.id, next.id) : "—";
  return `<h4>음량 · 페이드</h4><div class="prop"><span class="k">음량</span><span class="v">${volText(c)}</span>
    <span class="k">페이드 인</span><span class="v">${fi ? secsText(fi) : "없음"}</span><span class="k">페이드 아웃</span><span class="v">${fo ? secsText(fo) : "없음"}</span>
    <span class="k">앞 겹쳐 잇기</span><span class="v">${pv}</span><span class="k">뒤 겹쳐 잇기</span><span class="v">${nx}</span></div>
    <div class="note">클립 안 노란 선을 위아래로 끌면 음량, 바꿀 부분의 양 끝을 두 번씩 눌러 점 두 개를 넣고 그 사이의 선을 끌면 그 사이만 바뀝니다 (바깥은 그대로). 여러 클립을 골라 끌면 함께 바뀝니다. 0 dB로 되돌리기는 오른쪽 클릭 메뉴에 있습니다. 선 양 끝 점을 좌우로 끌면 페이드입니다. 두 소리 클립이 맞닿은 곳을 오른쪽 클릭하거나, 왼쪽 '전환'의 '소리 겹쳐 잇기'를 끌어다 놓으면 겹쳐 잇습니다.</div>`;
}
// ── 내보내기 ─────────────────────────────────────────
function radios(name, opts, val) {
  return `<div class="xopts">${opts.map(([v, label, dis, tip]) => `<label class="xo${dis ? " dis" : ""}" title="${esc(tip || "")}"><input type="radio" name="${name}" value="${v}"${v === val ? " checked" : ""}${dis ? " disabled" : ""}> ${label}</label>`).join("")}</div>`;
}
async function exportAsk() {
  if (!hasClips()) return toast("내보낼 클립이 없습니다");
  if (S.tasks && S.tasks.some(t => t.id === "export")) return toast("이미 내보내는 중입니다");
  const v = S.v, r = S.range && S.range.t1 > S.range.t0 ? S.range : null;
  const html = `<h3>내보내기</h3>
    <div class="xrow"><b>종류</b>${radios("xk", [["video", "영상 (MP4)"], ["wav", "소리만 (WAV)"], ["mp3", "소리만 (MP3)"]], S.xLast || "video")}</div>
    <div class="xrow"><b>범위</b>${radios("xr", [["all", `전체 (${secsText(v.end)})`], ["range", r ? `고른 구간 (${tc(r.t0)} ~ ${tc(r.t1)})` : "고른 구간 (없음)", !r]], r ? "range" : "all")}</div>
    <div class="xrow" id="xsize"><b>해상도</b>${radios("xs", [["orig", `원본 그대로 (${v.size.join("×")})`], ["4k", "4K (3840×2160)"]], "orig")}</div>
    <div class="note" id="x4k" hidden>1080p 영상을 4K로 늘려도 화질이 좋아지지는 않습니다 (원본 수준 그대로). 유튜브처럼 4K로 올리면 더 높은 화질로 압축해 주는 곳에 올릴 때 쓰세요. 내보내는 시간이 3~4배 걸립니다.</div>
    <p class="dim">처리한 조각(컷 연결·전환·이미지·색감)은 원본 화질로 다시 만들어 넣습니다. 내보내는 동안에도 편집할 수 있습니다.</p>`;
  const go = ask(html, [["취소", false], ["내보내기…", true, "primary"]]);
  const sync = () => {
    const k = document.querySelector('input[name="xk"]:checked').value;
    $("xsize").hidden = k !== "video";
    $("x4k").hidden = k !== "video" || document.querySelector('input[name="xs"]:checked').value !== "4k";
  };
  for (const el of document.querySelectorAll('#mBody input[type="radio"]')) el.addEventListener("change", sync);
  const vals = {};
  $("mBody").addEventListener("change", () => { for (const n of ["xk", "xr", "xs"]) { const el = document.querySelector(`input[name="${n}"]:checked`); if (el) vals[n] = el.value; } });
  for (const n of ["xk", "xr", "xs"]) { const el = document.querySelector(`input[name="${n}"]:checked`); if (el) vals[n] = el.value; }
  sync();
  if (!(await go)) return;
  S.xLast = vals.xk;
  const opts = { range: vals.xr === "range" && r ? [r.t0, r.t1] : null, size: vals.xs };
  const res = vals.xk === "video" ? await api.export_start("video", opts) : await api.export_start("audio", Object.assign(opts, { fmt: vals.xk }));
  if (!res.ok) return toast(res.error, { err: true });
  if (res.cancel) return;
  status(`내보내기를 시작했습니다: ${res.path}`);
}
async function clipSaveAsk(c) {
  const m = mediaOf(c.media) || {}, isVid = m.kind === "video";
  const html = `<h3>이 소리 저장</h3><p class="dim">${esc(c.name || "")}</p>
    <div class="xrow"><b>범위</b>${radios("cs", [["file", "원본 파일 전체", false, "NO BGM CAT과 같이 소재 파일 전체의 손질 결과 (배경음악 없애기·구간 채우기·무음 구간)"], ["clip", "타임라인에 쓴 부분만", false, "이 클립 구간만, 음량·페이드까지"]], "file")}</div>
    <div class="xrow"><b>형식</b>${radios("cf", [["mp3", "MP3 (320kbps)"], ["wav", "WAV"], ["video", isVid ? "영상 (소리만 바꿈)" : "영상 (영상이 없는 파일)", !isVid]], "mp3")}</div>
    <p class="dim">원본 파일 전체를 영상으로 저장하면 화면은 다시 압축하지 않습니다. 이름은 NO BGM CAT과 같은 규칙(원본이름_NoBgmCat…)으로 미리 채워 둡니다.</p>`;
  const go = ask(html, [["취소", false], ["저장…", true, "primary"]]);
  const vals = { cs: "file", cf: "mp3" };
  $("mBody").addEventListener("change", () => { for (const n of ["cs", "cf"]) { const el = document.querySelector(`input[name="${n}"]:checked`); if (el) vals[n] = el.value; } });
  if (!(await go)) return;
  const res = await api.save_clip(c.id, vals.cs, vals.cf);
  if (!res.ok) return toast(res.error, { err: true });
  if (!res.cancel) status(`저장을 시작했습니다: ${res.path}`);
}
// ── 기다리는 작업 알림: 노캣 말풍선(영어, 모든 작업, 3초마다 차례로) · 오른쪽 아래 진행 카드(큰 작업만) ─────────
// 말풍선을 누르면 사라지고 카드가 열린다. 다시 보려면 노캣 로고를 누른다. 카드는 오른쪽 속성 칸 아래쪽이라 영상을 가리지 않는다.
function initTasks() {
  if ($("bubble")) return;
  const b = document.createElement("div"); b.id = "bubble"; b.hidden = true; b.title = "누르면 사라집니다 (다시 보려면 노캣 로고를 누르세요)";
  // 카드 칸: 작업마다 카드 한 장, 나중에 시작한 작업이 위, 최대 3장까지 보이고 넘치면 칸 안에서 스크롤, 머리줄로 내려두기
  const c = document.createElement("div"); c.id = "tcards"; c.hidden = true;
  c.innerHTML = `<button class="tchead" data-tc="fold"></button><div class="tclist"></div>`;
  document.body.append(b); $("toasts").appendChild(c);     // 카드 칸은 알림과 같은 세로줄 맨 아래
  b.addEventListener("click", () => { S.bubOff = true; b.hidden = true; renderTasks(); });
  c.addEventListener("click", e => {
    const x = e.target.closest("[data-tc]"); if (!x) return;
    if (x.dataset.tc === "fold") { S.tcFold = !S.tcFold; renderCard(); }
    else if (x.dataset.tc === "close") { S.cardHide.add(x.closest(".tcc").dataset.tid); renderCard(); }
    else api.cancel_task(x.dataset.tc);
  });
  $("logo").addEventListener("click", e => {            // 숨긴 말풍선 다시 보기 (작업이 있을 때만, 노캣 멈춤은 그대로)
    if (S.bubOff && (S.tasks || []).length) { e.stopImmediatePropagation(); e.preventDefault(); S.bubOff = false; S.bubI = 0; renderTasks(); }
  }, true);
  window.addEventListener("resize", placeBubble);
  S.tasks = []; S.bubI = 0;
  setInterval(() => { if (bubbleSeq().length > 1) { S.bubI++; renderBubble(); } }, 3000);
  api.tasks().then(r => { if (r && r.ok) onTasks(r.tasks); });
}
function placeBubble() {
  const b = $("bubble"), l = $("logo"); if (!b || !l) return;
  const r = l.getBoundingClientRect();
  b.style.left = Math.round(r.left + 4) + "px"; b.style.top = Math.round(r.bottom + 9) + "px";
}
function onTasks(list) {
  const was = S.tasks || [];
  S.tasks = list || [];
  if (was.some(t => t.id !== "outfitprep") && !S.tasks.length) {                    // 다 끝남
    clearTimeout(S.doneTimer);
    S.doneUntil = Date.now() + 2000;
    S.doneTimer = setTimeout(() => { S.doneUntil = 0; renderTasks(); }, 2000);
  } else if (S.tasks.length) S.doneUntil = 0;
  renderTasks(); outfitTick();
}
function bubbleSeq() {
  const t = (S.tasks || []).filter(x => x.bubble);               // 말풍선 글이 있는 것만 (컷 연결 카드는 자리마다라 말풍선은 묶음 하나로)
  return t.length > 1 ? [{ bubble: `<b>${t.length}</b> tasks running`, raw: true }, ...t] : t;
}
function renderBubble() {
  const b = $("bubble"); if (!b) return;
  const done = S.doneUntil && Date.now() < S.doneUntil;
  const seq = bubbleSeq();
  if (S.bubOff || (!seq.length && !done) || (S.modal && !S.outfit && !S.order)) { b.hidden = true; return; }
  b.classList.toggle("over", !!(S.outfit || S.order));
  const t = done ? { bubble: "Done!" } : seq[S.bubI % seq.length];
  b.innerHTML = t.raw ? t.bubble : esc(t.bubble).replace(/(\d+%|\d+\/\d+|\(\d+ left\)|\(\+\d+\))/, "<b>$1</b>");
  b.classList.toggle("done", !!done);
  b.hidden = false; placeBubble();
}
S.tcDone = new Map(); S.cardHide = new Set(); S.tcFold = false; S.tcLast = [];
function cardHtml(t, done) {
  const f = done ? 100 : Math.round((t.f || 0) * 100);
  return `<div class="tch"><span class="tct">${esc(done ? "Done!" : t.title)}</span><span>${!done && t.stop ? `<button data-tc="${t.stop}" title="멈추기">${ICON("pause")}</button>` : ""}<button data-tc="close" title="이 카드 닫기">✕</button></span></div>
    <div class="bar"><i style="width:${f}%"></i></div><div class="tcd">${done ? esc(t.end || t.title) : (esc(t.detail || "") || "&nbsp;")}</div>`;
}
function renderCard() {
  const box = $("tcards"); if (!box) return;
  const live = (S.tasks || []).filter(t => t.big);
  const ids = new Set(live.map(t => t.id));
  for (const t of S.tcLast) if (!ids.has(t.id) && !S.tcDone.has(t.id)) {        // 끝난 작업: 2초 동안 Done!
    S.tcDone.set(t.id, { t, until: Date.now() + 2000 });
    setTimeout(() => { S.tcDone.delete(t.id); renderCard(); }, 2000);
  }
  for (const id of ids) S.tcDone.delete(id);
  S.tcLast = live;
  for (const id of [...S.cardHide]) if (!ids.has(id) && !S.tcDone.has(id)) S.cardHide.delete(id);   // 닫은 카드는 끝나도 다시 보이지 않게
  const done = [...S.tcDone.values()].filter(d => Date.now() < d.until).map(d => d.t);
  const shown = [...live.map(t => [t, false]), ...done.map(t => [t, true])].filter(([t]) => !S.cardHide.has(t.id));
  if (!shown.length) {
    box.hidden = true;
    if (!live.length && !done.length) S.tcFold = false;                       // 다 끝나면 다음에는 펼친 채로
    return;
  }
  box.hidden = false;
  const avg = live.length ? Math.round(live.reduce((a, t) => a + (t.f || 0), 0) / live.length * 100) : 100;
  const head = box.querySelector(".tchead");
  head.innerHTML = S.tcFold ? `작업 ${live.length}개 · ${avg}% <span class="tcar">▴</span>` : `작업 ${live.length}개 진행 중 <span class="tcar">▾</span>`;
  head.title = S.tcFold ? "눌러서 카드 펼치기" : "눌러서 카드 내려두기";
  box.classList.toggle("fold", !!S.tcFold);
  const list = box.querySelector(".tclist");
  const keep = new Map([...list.children].map(el => [el.dataset.tid, el]));
  shown.forEach(([t, isDone], k) => {
    let el = keep.get(t.id);
    const sig = isDone ? "done" : `${t.stop || ""}`;
    if (!el || el.dataset.sig !== sig) {                                         // 처음이거나 끝남으로 바뀜 → 새로 그림
      const nel = document.createElement("div"); nel.className = "tcc"; nel.dataset.tid = t.id; nel.dataset.sig = sig;
      nel.innerHTML = cardHtml(t, isDone);
      if (el) el.replaceWith(nel); el = nel;
    } else {                                                                     // 같은 작업: 글과 막대만 (누르는 중에 버튼이 바뀌지 않게)
      el.querySelector(".tct").textContent = t.title;
      el.querySelector(".bar i").style.width = Math.round((t.f || 0) * 100) + "%";
      el.querySelector(".tcd").textContent = t.detail || "\u00a0";
    }
    el.classList.toggle("done", isDone);
    keep.delete(t.id);
    if (list.children[k] !== el) list.insertBefore(el, list.children[k] || null);
  });
  for (const el of keep.values()) el.remove();
}
function renderTasks() { renderBubble(); renderCard(); }

// ── 진단 (5단계) ─────────────────────────────────────────
S.diag = { rows: [], key: "" }; S.diagSel = null; S.diagAskQ = null;
const DIAG_KIND = { flash: "화면", dark: "화면", white: "화면", deform: "화면", gap: "화면", sync: "소리", adrop: "소리", silence: "소리", pop: "소리" };
function onDiag(e) {
  if (S.v) S.v.diag = { count: e.count, busy: e.busy, waiting: e.waiting };
  diagBadge();
  if (S.ptab === "diag") loadDiag();
}
function diagBadge() {
  const d = (S.v && S.v.diag) || {}, el = $("diagCount");
  const n = (d.count || 0) + (S.v && S.v.seam_total ? 1 : 0) + genRows().filter(r => !r.gone).length;
  el.hidden = !n && !d.busy; el.textContent = d.busy && !d.count ? "…" : n;
  el.title = d.busy ? `측정 중 (${d.busy}개)` : "";
}
function diagSync() {
  diagBadge();
  if (S.ptab !== "diag") return;
  const d = S.v.diag || {}, k = `${S.v.rev}|${d.count}|${d.busy}|${S.v.seam_total}|${S.v.seam_pending}`;
  if (k !== S.diag.key) loadDiag();
}
let diagT = 0;
function loadDiag() {
  clearTimeout(diagT);
  diagT = setTimeout(async () => {
    const r = await api.diag_list();
    if (!r || !r.ok) return;
    const d = S.v.diag || {};
    S.diag = { rows: r.rows, key: `${S.v.rev}|${d.count}|${d.busy}|${S.v.seam_total}|${S.v.seam_pending}`, busy: r.busy, settings: r.settings };
    S.aiViews = [];
    for (const pv of ["claude", "openai"]) if (S.settings[pv + "_on"]) { const c = await api.ai_state(pv); if (c && c.ok) S.aiViews.push(c.ai); }
    if (S.diagSel && !r.rows.some(x => x.id === S.diagSel)) S.diagSel = null;
    renderDiag(); renderInspector();
  }, 60);
}
function renderDiag() {
  const rows = S.diag.rows || [], v = S.v;
  let h = "";
  if (v.seam_total) h += `<div class="ditem seamrow" data-seamtable="1" title="컷 연결(이음매 겹침·색감 차이·정지 구간·프레임 정리)은 컷 체크리스트에서 확인합니다">
      <span class="dk">컷</span><div class="dt"><b>컷 연결 ${v.seam_total}곳</b>${v.seam_pending ? ` · 확인 전 ${v.seam_pending}곳` : ""}<span class="dl">컷 체크리스트 열기 ›</span></div></div>`;
  if (hasClips()) h += `<div class="ditem seamrow" data-gdopen="1" title="AI에게 컷을 보여 주고 손·얼굴·사물이 잘못 만들어진 곳을 찾습니다. 버튼을 누를 때만 보냅니다">
      <span class="dk">AI</span><div class="dt"><b>생성 결함 찾기</b>${gdLine()}<span class="dl">열기 ›</span></div></div>`;
  h += rows.map(x => `<div class="ditem${S.diagSel === x.id ? " on" : ""} lv${x.level}" data-did="${x.id}">
      <span class="dk ${x.on}">${DIAG_KIND[x.kind] || (x.on === "audio" ? "소리" : "화면")}</span>
      <div class="dt"><span class="mono dtc">${tc(x.t0)}</span>${esc(x.title)}${x.unsure ? '<span class="unsure">확인 필요</span>' : ""}
      ${x.places > 1 ? `<span class="dl">${x.places}곳</span>` : ""}</div></div>`).join("");
  if (!rows.length) {
    const busy = S.diag.busy || (v.diag && v.diag.busy);
    h += `<div class="dempty">${!hasClips() ? "영상을 불러오면 문제가 될 만한 곳을 찾아 여기에 모아 보여 드립니다."
      : busy ? `살펴보는 중입니다 (${busy}개 남음)…` : (v.diag && v.diag.waiting) ? "불러오기 창에서 진단할 것을 고르면 시작합니다."
      : "화면 깨짐·소리 끊김 같은 문제는 없습니다."}</div>`;
  }
  for (const c of S.aiViews || []) h += `<div class="dnote mute" style="font-size:11px;padding:6px 10px">${esc(c.name)} API · ${esc(clUsage(c))}</div>`;
  if (hasClips()) h += `<div class="dfoot"><button class="small" data-dset="1" title="진단할 것·큰 영상 편집 방식·다음부터 묻지 않기를 바꿉니다">진단 설정…</button></div>`;
  $("diagList").innerHTML = h;
}
$("diagList").addEventListener("click", e => {
  const st = e.target.closest("[data-seamtable]");
  if (st) return openChecklist();
  if (e.target.closest("[data-dset]")) {
    const cfg = S.diag.settings || {};
    return diagAsk({ ids: [], big: S.v.media.some(m => m.kind === "video" && m.size && m.size[1] > 1080), checks: cfg.checks, ask: cfg.ask, heavy: cfg.heavy, manual: true });
  }
  const it = e.target.closest("[data-did]");
  if (!it) return;
  const x = S.diag.rows.find(r => r.id === it.dataset.did);
  if (!x) return;
  S.diagSel = x.id; S.gd = null; S.sel.clear(); S.range = null;
  api.seek(x.t0); S.pos = x.t0; renderPlayhead(); follow();
  renderDiag(); renderTimeline(); renderInspector();
});
function diagInspector(body) {
  const x = S.diag.rows.find(r => r.id === S.diagSel);
  if (!x) { S.diagSel = null; return renderInspector0(); }
  const cmp = S.v.cmp && S.v.cmp.id === x.id ? S.v.cmp.fix : null;
  $("insTitle").textContent = "진단 · " + (DIAG_KIND[x.kind] || "");
  body.innerHTML = `<div class="dhead lv${x.level}"><b>${esc(x.title)}</b></div>
    <div class="prop"><span class="k">위치</span><span class="v mono">${tc(x.t0)} ~ ${tc(x.t1)}</span>
      <span class="k">길이</span><span class="v">${secsText(x.t1 - x.t0)} · ${Math.max(1, Math.round((x.t1 - x.t0) / F()))}프레임</span>
      ${x.name ? `<span class="k">소재</span><span class="v">${esc(x.name)}</span>` : ""}
      ${x.places > 1 ? `<span class="k">나오는 곳</span><span class="v">${x.places}곳 (적용하면 모두 고칩니다)</span>` : ""}</div>
    <div class="note">${esc(x.note)}</div>
    ${x.unsure ? `<div class="note warnNote">확인 필요 · 프로그램이 확신하지 못하는 항목이라 자동으로 고치지 않습니다. 재생해 보고 정해 주세요.</div>` : ""}
    <div class="btnCol">${x.fixes.map(f => `<div class="fixrow">
        <button class="primary" data-dfix="${f.id}" title="${esc(f.note || "")}">적용: ${esc(f.label)}</button>
        <button class="small${cmp === f.id ? " on" : ""}" data-dcmp="${f.id}" title="왼쪽 화면에 지금 편집, 오른쪽 화면에 이 제안 하나만 적용한 모습을 띄웁니다">${cmp === f.id ? "비교 중" : "비교 화면에서 보기"}</button></div>
        ${f.note ? `<div class="dim fnote">${esc(f.note)}</div>` : ""}`).join("")}
      <button data-dign="1">무시 (다시 진단해도 나오지 않음)</button></div>
    <div class="dim">적용은 되돌리기(Ctrl+Z) 한 번으로 되돌릴 수 있습니다.</div>`;
}
$("insBody").addEventListener("click", async e => {
  const fx = e.target.closest("[data-dfix]"), cp = e.target.closest("[data-dcmp]"), ig = e.target.closest("[data-dign]");
  if (!(fx || cp || ig) || !S.diagSel) return;
  const id = S.diagSel;
  if (fx) apply(await api.diag_apply(id, fx.dataset.dfix));
  else if (ig) apply(await api.diag_ignore(id));
  else {
    const on = S.v.cmp && S.v.cmp.id === id && S.v.cmp.fix === cp.dataset.dcmp;
    apply(await api.diag_compare(on ? null : id, on ? null : cp.dataset.dcmp), { quiet: true });
  }
  loadDiag();
});
function cmpIs(mode) { return !!(S.v && S.v.cmp && S.v.cmp.mode === mode); }
async function cmpToggleBa() {
  const r = await api.cmp_mode(cmpIs("ba") ? null : "ba");
  apply(r, { quiet: true }); renderInspector();
  if (r.ok) status(cmpIs("ba") ? "왼쪽 화면: 처리 전 · 오른쪽 화면: 지금 편집 (같이 재생)" : "비교 화면을 껐습니다");
}
S.refs = []; S.refImg = { want: "", label: "" }; S.cmpSig = "";
function baseClipAt(t) {
  const tr = S.v.tracks.find(x => x.kind === "video");
  return tr ? tr.clips.find(c => c.start <= t && t < c.start + c.dur) || null : null;
}
function refOptions(ref) {
  const o = [["prev", "앞 컷 끝"], ["next", "뒤 컷 처음"]];
  if (ref && ref.startsWith("match:")) o.push([ref, "색감 맞춤 기준"]);
  S.refs.forEach((r, i) => o.push([r.id, `저장 ${i + 1} · ${r.label}`]));
  return o.map(([v, l]) => `<option value="${esc(v)}"${v === ref ? " selected" : ""}>${esc(l)}</option>`).join("");
}
function renderCmp() {
  if (S.v.pid !== S.refsPid) {                          // 프로젝트를 새로 만들거나 열면 저장한 기준 목록도 그 프로젝트 것으로
    const first = S.refsPid === undefined;
    S.refsPid = S.v.pid; S.refs = []; S.cmpSig = ""; S.refImg.want = "";
    if (!first && S.v.cmp && S.v.cmp.mode === "ref") loadRefs();
  }
  const c = S.v.cmp, mode = c ? c.mode : "";
  // 왼쪽 = 고치기 전·기준, 오른쪽 = 결과: 전·후와 기준(보기를 고르기 전 포함)은 지금 편집이 오른쪽, 진단 제안은 지금 편집이 왼쪽
  const swap = !!S.settings.compare && mode !== "diag";
  $("viewers").classList.toggle("swap", swap);
  const sig = JSON.stringify([c, S.refs.map(r => r.id), swap]);
  $("cmpEmpty").hidden = !!c;
  $("cmpRefBox").hidden = mode !== "ref";
  if (sig !== S.cmpSig) {
    S.cmpSig = sig;
    let h = `<span class="cmTabs"><button data-cmode="ba" class="${mode === "ba" ? "on" : ""}" title="처리 전 모습을 같이 재생 (컷 연결 처리·색감·선명도 맞춤을 끈 모습)">전·후</button><button data-cmode="ref" class="${mode === "ref" ? "on" : ""}" title="기준 컷 한 장과 나란히">기준</button></span>`;
    if (mode === "diag") h += `<span class="cmLbl" title="${esc(c.title || "")}">진단 제안 · ${esc(c.label)}</span>`;
    else if (mode === "ba") h += `<span class="cmLbl">처리 전 (컷 연결 처리·색감·선명도 맞춤 끔)</span>`;
    else if (mode === "ref") h += `<select id="cmpRef" title="기준 고르기">${refOptions(c.ref)}</select>
        <button data-refsave="1" title="지금 편집 화면에 보이는 장면을 기준으로 저장 (그 순간 모습 그대로 · 30장까지)">＋ 저장</button>
        ${S.refs.some(r => r.id === c.ref) ? `<button data-refdel="${esc(c.ref)}" title="이 저장한 기준 지우기">지우기</button>` : ""}`;
    else h += `<span class="cmLbl">비교 화면</span>`;
    if (mode === "diag" || mode === "ba") {
      const L = swap ? "cmp" : "main", R = swap ? "main" : "cmp";      // 화면 자리에 맞춰 (지금 편집이 오른쪽이면 왼쪽 소리 = 처리 전)
      h += `<span class="ears"><button data-ear="${L}" class="${c.ear === L ? "on" : ""}" title="왼쪽 화면 소리 듣기">왼쪽 소리</button><button data-ear="${R}" class="${c.ear === R ? "on" : ""}" title="오른쪽 화면 소리 듣기">오른쪽 소리</button></span>`;
    }
    if (c) h += `<button data-cmpoff="1" class="cmX" title="비교 끄기">✕</button>`;
    $("cmpCap").innerHTML = h;
  }
  if (mode === "ref") refSync();
}
function refSync(force) {
  const c = S.v && S.v.cmp; if (!c || c.mode !== "ref") return;
  const bc = baseClipAt(S.pos);
  const want = `${S.v.pid}|${c.ref}|${c.ref.startsWith("match:") || !c.ref.match(/^(prev|next)$/) ? "" : (bc ? bc.id : "")}|${S.v.rev}`;
  if (want === S.refImg.want && !force) return;
  S.refImg.want = want;
  clearTimeout(S.refT);
  S.refT = setTimeout(async () => {
    const r = await api.cmp_ref_image(c.ref, S.pos);
    if (!r || !r.ok || S.refImg.want !== want) return;
    S.refImg.label = r.label;
    $("cmpImg").src = r.src || ""; $("cmpImg").hidden = !r.src; placeRef();
    $("cmpRefLbl").textContent = r.src ? (r.label || "") : "";
    const lb = r.label || "";
    $("cmpRefMsg").hidden = !!r.src;
    $("cmpRefMsg").innerHTML = r.src ? "" : lb.includes("앞 컷이 없습니다")
      ? "이 컷은 첫 컷이라 <b>앞 컷이 없습니다</b><br>위 목록에서 '뒤 컷 처음'을 고르거나 재생 위치를 다음 컷으로 옮기세요"
      : lb.includes("뒤 컷이 없습니다")
        ? "이 컷은 마지막 컷이라 <b>뒤 컷이 없습니다</b><br>위 목록에서 '앞 컷 끝'을 고르거나 재생 위치를 앞 컷으로 옮기세요"
        : esc(lb || "보여 줄 기준 장면이 없습니다");
  }, S.playing ? 150 : 30);
}
// 기준 그림도 지금 편집 화면과 같은 크기·자리로 (맞춤 여백·배율·위치 그대로)
function placeRef() {
  const im = $("cmpImg");
  if (!S.v || !im) return;
  const g = viewGeom();
  Object.assign(im.style, { position: "absolute", left: `${g.left + 1}px`, top: `${g.top + 1}px`, width: `${g.vw / g.dpr}px`,
    height: `${g.vh / g.dpr}px`, maxWidth: "none", maxHeight: "none", objectFit: "contain" });
}
async function loadRefs() { const r = await api.cmp_refs(); if (r && r.ok) { S.refs = r.refs; S.cmpSig = ""; renderCmp(); } }
$("cmpCap").addEventListener("click", async e => {
  const ear = e.target.closest("[data-ear]"), off = e.target.closest("[data-cmpoff]"), md = e.target.closest("[data-cmode]");
  const sv = e.target.closest("[data-refsave]"), dl = e.target.closest("[data-refdel]");
  if (ear) apply(await api.cmp_ear(ear.dataset.ear), { quiet: true });
  else if (off) { apply(await api.diag_compare(null), { quiet: true }); renderInspector(); }
  else if (md) {
    const m = md.dataset.cmode, cur = S.v.cmp ? S.v.cmp.mode : "";
    if (m === cur) apply(await api.cmp_mode(null), { quiet: true });
    else { apply(await api.cmp_mode(m, m === "ref" ? "prev" : null), { quiet: true }); if (m === "ref") loadRefs(); }
    renderInspector();
  } else if (sv) {
    const r = await api.cmp_ref_save(S.pos);
    if (r && r.ok) { S.refs = r.refs; apply(r, { quiet: true }); status(`기준으로 저장했습니다 (${r.saved.label}) — 저장한 기준 ${S.refs.length}장`); }
    else if (r) toast(r.error, { err: true });
  } else if (dl) {
    const r = await api.cmp_ref_delete(dl.dataset.refdel);
    if (r && r.ok) { S.refs = r.refs; apply(r, { quiet: true }); }
  }
});
$("cmpCap").addEventListener("change", async e => {
  if (e.target.id !== "cmpRef") return;
  apply(await api.cmp_mode("ref", e.target.value), { quiet: true });
});
// 색감·선명도 맞춤 창이 열리면 그 맞춤의 기준 컷과 나란히 (다른 클립을 골라도 그대로 둔다)
function autoRef(c) {
  if (!c || S.autoRefFor === c.id) return;
  S.autoRefFor = c.id;
  const ref = "match:" + c.id;
  if (S.v.cmp && S.v.cmp.mode === "ref" && S.v.cmp.ref === ref) return;
  api.cmp_mode("ref", ref).then(r => { apply(r, { quiet: true }); loadRefs(); });
}
// 불러오기 질문: 진단할 것 · 큰 영상 편집 방식 · 다음부터 묻지 않기 (한 창에)
async function diagAsk(e) {
  if (/[?&]nodiag\b/.test(location.search) && !e.manual) return api.diag_answer(e.checks || {}, e.heavy, e.ask !== false);   // 시험용: 묻지 않고 그대로
  if (S.modal || S.tableOpen) { S.diagAskQ = e; setTimeout(() => { const q = S.diagAskQ; S.diagAskQ = null; if (q) diagAsk(q); }, 800); return; }
  const c = e.checks || {};
  const cb = (k, label, hint) => `<label class="dchk"><input type="checkbox" data-dck="${k}"${c[k] !== false ? " checked" : ""}> <span>${label}<br><span class="dim">${hint}</span></span></label>`;
  const html = `<h3>불러온 영상 살펴보기</h3>
    <p>문제가 될 만한 곳을 찾아 왼쪽 <b>진단</b> 목록에 모아 둡니다. 찾기만 하고, 고치는 것은 직접 고릅니다.</p>
    <div class="xrow dcol"><b>진단할 것</b>
      ${cb("video", "화면 문제", "흰 번쩍 프레임 · 시작·끝의 거의 빈 어두운 프레임")}
      ${cb("deform", "모양이 갑자기 바뀌는 프레임", "생성 오류 의심 — '확인 필요'로만 표시하고 고치지 않습니다")}
      ${cb("audio", "소리 문제", "컷에서 소리 끊김 · 소리가 뚝 비는 곳 · 짧게 튀는 소리")}</div>
    ${e.big ? `<div class="xrow"><b>큰 영상 (1080 넘음)</b>${radios("dh", [["light", "가벼운 사본으로 편집 (권장 · 재생이 가벼움)"], ["orig", "원본 그대로 편집 (사본을 만들지 않음 · 재생이 무거울 수 있음)"]], e.heavy || "light")}</div>
      <div class="dim">내보내기는 어느 쪽이든 원본 화질로 합니다.</div>` : ""}
    <label class="dchk"><input type="checkbox" id="dnoask"${e.ask === false ? " checked" : ""}> <span>다음부터 묻지 않기 (지금 고른 대로 합니다)</span></label>
    <p class="dim">컷 연결(겹친 동작·색감 차이·정지 구간)은 지금처럼 컷 체크리스트에서 확인합니다.</p>`;
  const go = ask(html, [["확인", true, "primary"]]);
  const read = () => {
    const ck = {};
    for (const el of document.querySelectorAll("#mBody [data-dck]")) ck[el.dataset.dck] = el.checked;
    const h = document.querySelector('input[name="dh"]:checked');
    return { ck, heavy: h ? h.value : null, ask: !$("dnoask").checked };
  };
  let val = read();
  $("mBody").addEventListener("change", () => { val = read(); });
  await go;
  apply(await api.diag_answer(val.ck, val.heavy, val.ask), { quiet: true });
  if (S.ptab === "diag") loadDiag();
}
GX = window.NFCGfxUI({ S, api, $, esc, TPS, F, t2x, fsnap, tc, secsText, findClip, allClips, hasClips, canvasSize, viewGeom, apply, status, toast, renderTimeline, renderInspector, renderStageNow, renderPlayhead,
  updateStage, seek, snapTo, snapTargets, hideSnap, tAt, showMenu, showLane, dropLine, endDropView, visibleImages, isImageClip, CMD });
window.__nfcGX = GX;
window.__nfcState = S;
// ── 옷 색만 맞추기 (중간본 43 · 44) ─────────────────────────
// 창 하나에서 두 단계: ① 기준 옷·바꿀 옷 클릭 → ② 정지 화면으로 기준 | 새 색을 견주며 네 칸·막대로 정한 뒤 적용. 영상은 적용을 눌러야 만든다.
const OUT_POS = [["앞", .08], ["가운데", .5], ["끝", .92]];
function outfitIds(c) {                       // 고른 영상 클립들 (오른쪽 클릭한 것이 고른 것에 들어 있으면 모두)
  const vid = id => { const [tr, x] = findClip(id); return x && tr.kind === "video" && x.media && (mediaOf(x.media) || {}).kind === "video"; };
  const ids = [...S.sel].filter(vid);
  return c && !ids.includes(c.id) ? (vid(c.id) ? [c.id] : []) : ids;
}
function outfitFx(c) { return (c.fx || []).find(x => x.kind === "outfit" && x.on); }
const rgbCss = c => c ? `rgb(${c.rgb.join(",")})` : "transparent";

async function outAgain() {                    // 다시 고치기로 연 창: 그때의 기준 화면과 뺀 자리를 다시 보여 준다
  const O = S.outfit, v = O.ref; O.again = false; v.file = O.refName; v.busy = "그때 고른 옷을 다시 찾는 중…"; v.img = O.refImg;
  $("ofRef").options[0].textContent = "그때 기준: " + O.refName; outFill();
  const r = await api.outfit_ref_fix("show", 0, 0);
  if (S.outfit !== O || O.ref !== v) return;
  v.busy = false; if (r.ok) { v.img = r.img; O.cut = r.cut; O.dst = r.color; }
  outFill();
}
async function openOutfit(ids) {
  if (S.modal) return;
  if (!ids || !ids.length) return toast("옷 색을 바꿀 영상 클립을 고르세요", { err: true });
  const r = await api.outfit_open(ids);
  if (!r.ok) return toast(r.error, { err: true });
  const O = S.outfit = { clips: r.clips, refs: r.refs, warn: r.warn || [], dst: r.dst, src: r.src, vals: r.vals, own: r.own || {}, ai: r.ai || {}, old: r.old, again: r.again, cut: null, rtool: false, refImg: r.refimg || "", cur: r.clips[0].id, refName: r.ref || "", step: 1,
    ref: { id: "", pos: .5, img: "", busy: false }, tgt: { id: r.clips[0].id, pos: .3, img: "", busy: false }, rows: {}, tool: "", n: 0, four: null, peek: false };
  const other = r.refs.find(x => !r.clips.some(c => c.id === x.id));       // 고르지 않은 클립(바로 앞 컷 등)을 기준으로 먼저 보여 준다
  if (!r.dst) O.ref.id = other ? other.id : "";
  S.modal = true; sendLayout();
  $("modal").classList.add("wide", "outfit"); $("modal").hidden = false;
  if (r.again) outStep(2); else { outStep(1); }
}
function closeOutfit() {
  if (!S.outfit) return;
  S.outfit = null; S.modal = false;
  $("modal").hidden = true; $("modal").classList.remove("wide", "outfit"); $("mBody").innerHTML = "";
  sendLayout(); api.outfit_close(); renderTasks();
}
function outStep(n) {
  const O = S.outfit; if (!O) return;
  O.step = n; O.tool = "";
  if (n === 1) { renderOut1(); if (O.again && !O.ref.img && O.refImg) outAgain(); else if (O.ref.id && !O.ref.img) outRef(); if (!O.tgt.img) outTgt(); }
  else { O.rows = {}; renderOut2(); outAll(); }
}
function outBtns(list) {
  $("mBtns").innerHTML = "";
  for (const [label, fn, cls, dis] of list) {
    const b = document.createElement("button"); b.textContent = label; b.className = cls || ""; b.disabled = !!dis; b.onclick = fn; $("mBtns").appendChild(b);
  }
}

// ── ① 옷 고르기 ──
function renderOut1() {
  const O = S.outfit;
  const opt = (list, id) => list.map(x => `<option value="${x.id}"${x.id === id ? " selected" : ""}>${esc(x.name)}</option>`).join("");
  $("mBody").innerHTML = `<h3>옷 색만 맞추기 <span class="dim">${O.clips.length > 1 ? `고른 클립 ${O.clips.length}개` : esc(O.clips[0].name)}</span></h3>
  ${O.warn.length ? `<div class="note warn">이어 붙인 컷의 한쪽만 골랐습니다: <b>${O.warn.map(esc).join(", ")}</b>. 함께 고르지 않으면 그 자리에서 옷 색이 갈립니다.</div>` : ""}
  ${O.old ? `<div class="note">예전 판에서 맞춘 클립입니다. 기준 옷을 다시 클릭하면 새 방식으로 맞춥니다. 취소하면 지금 색 그대로 남습니다.</div>` : ""}
  <div class="of2">
    <div class="ofc"><div class="ofh"><b>① 기준 화면</b><span>원하는 색의 옷을 클릭</span></div>
      <div class="ofr"><select id="ofRef"><option value="">${O.ref.file ? "이미지: " + esc(O.ref.file) : "타임라인에서 고르기"}</option>${opt(O.refs, O.ref.id)}</select><button class="small" id="ofFile">이미지 파일…</button></div>
      <div class="ofi" id="ofRefI" data-k="ref"></div>
      <input type="range" id="ofRefP" min="0" max="1000" value="${O.ref.pos * 1000}" title="장면 옮기기">
      <div class="ofk" id="ofDst"></div><div class="ofcut" id="ofCut"></div></div>
    <div class="ofc"><div class="ofh"><b>② 바꿀 화면</b><span>색을 바꿀 옷을 클릭</span></div>
      <div class="ofr"><select id="ofTgt"${O.clips.length < 2 ? " disabled" : ""}>${opt(O.clips, O.tgt.id)}</select></div>
      <div class="ofi" id="ofTgtI" data-k="tgt"></div>
      <input type="range" id="ofTgtP" min="0" max="1000" value="${O.tgt.pos * 1000}" title="장면 옮기기">
      <div class="ofk" id="ofSrc"></div></div>
  </div>`;
  $("ofRef").onchange = e => { O.ref = { id: e.target.value, pos: O.ref.pos, img: "", busy: false }; O.cut = null; O.rtool = false; outFill(); if (O.ref.id) outRef(); };
  $("ofFile").onclick = async () => {
    const r = await api.outfit_ref_file(); if (!S.outfit || r.cancel) return;
    if (!r.ok) return toast(r.error, { err: true });
    O.ref = { id: "", pos: .5, img: r.img, busy: false, file: r.name }; O.cut = null; O.rtool = false; $("ofRef").options[0].textContent = "이미지: " + r.name; $("ofRef").value = ""; outFill();
  };
  $("ofTgt").onchange = e => { O.tgt.id = e.target.value; O.tgt.img = ""; outFill(); outTgt(); };
  let t1 = 0, t2 = 0;
  $("ofRefP").oninput = e => { O.ref.pos = e.target.value / 1000; clearTimeout(t1); t1 = setTimeout(outRef, 180); };
  $("ofTgtP").oninput = e => { O.tgt.pos = e.target.value / 1000; clearTimeout(t2); t2 = setTimeout(outTgt, 180); };
  $("ofCut").onclick = outCut;
  for (const id of ["ofRefI", "ofTgtI"]) $(id).onclick = e => outPick(e, id === "ofRefI" ? "ref" : "tgt");
  outFill();
}
function outFill() {                          // 그림·고른 색·버튼만 새로 (고르는 칸은 그대로)
  const O = S.outfit; if (!O || O.step !== 1 || !$("ofRefI")) return;
  const one = (el, v, hint) => {
    el.innerHTML = (v.img ? `<img src="${v.img}" draggable="false">` : `<span>${hint}</span>`) + (v.busy ? `<i>${v.busy}</i>` : "");
    el.classList.toggle("has", !!v.img);
  };
  one($("ofRefI"), O.ref, O.ref.id ? "불러오는 중…" : "위에서 클립을 고르거나<br>이미지 파일을 넣으세요");
  one($("ofTgtI"), O.tgt, "불러오는 중…");
  $("ofRefP").disabled = !O.ref.id;
  const chip = (c, a, b) => c ? `<em style="background:${rgbCss(c)}"></em><span>${a} <b>${esc(c.name)}</b></span>` : `<span class="dim">${b}</span>`;
  $("ofDst").innerHTML = chip(O.dst, "고른 색", "화면 속 옷을 한 번 클릭하세요");
  $("ofSrc").innerHTML = chip(O.src, "바꿀 색", "화면 속 옷을 한 번 클릭하세요");
  // 기준 화면에서 뺀 것: 배낭처럼 색이 다른 천은 저절로 빠지고, 놓친 것은 클릭해서 뺀다
  const k = O.cut;
  $("ofRefI").classList.toggle("aim", !!O.rtool);
  $("ofCut").innerHTML = !k ? "" : `<button class="mini${O.rtool ? " on" : ""}" data-ofr="skip" title="기준 옷에 배낭·끈이 섞였으면 누르고 그 자리를 클릭하세요. 뺀 자리는 색을 잴 때 쓰지 않습니다">여기는 빼기</button>
    ${k.outs ? `<button class="mini" data-ofr="undo" title="마지막으로 뺀 곳을 다시 넣습니다">뺀 곳 되돌리기 (${k.outs})</button>` : ""}
    ${k.found || !k.auto ? `<button class="mini" data-ofr="auto" title="색이 다른 천을 저절로 빼는 것을 켜고 끕니다">${k.auto ? "자동으로 뺀 것 되돌리기" : "배낭 자동으로 빼기"}</button>` : ""}
    <span class="dim">${O.rtool ? "뺄 배낭을 기준 화면에서 클릭하세요" : k.found && k.auto ? "색이 다른 천(회색 빗금)은 자동으로 뺐습니다" : k.outs ? "회색 빗금은 뺀 자리입니다" : "노란 자리로 옷 색을 잽니다"}</span>`;
  outBtns([["취소", closeOutfit], ["미리보기", () => outStep(2), "primary", !(O.dst && O.src)]]);
}
async function outRef() {
  const O = S.outfit; if (!O || !O.ref.id) return;
  const v = O.ref, id = v.id, pos = v.pos;
  const r = await api.outfit_ref_clip(id, pos);
  if (S.outfit !== O || O.ref !== v || v.pos !== pos) return;
  if (!r.ok) return toast(r.error, { err: true });
  v.img = r.img; O.cut = null; O.rtool = false; outFill();
}
async function outCut(e) {
  const O = S.outfit, b = e.target.closest("[data-ofr]"); if (!b || O.ref.busy) return;
  if (b.dataset.ofr === "skip") { O.rtool = !O.rtool; return outFill(); }
  outRefCut(b.dataset.ofr, 0, 0);
}
async function outRefCut(tool, x, y) {
  const O = S.outfit, v = O.ref;
  O.rtool = false; v.busy = tool === "skip" ? "빼는 중…" : "다시 재는 중…"; outFill();
  const r = await api.outfit_ref_fix(tool, x, y);
  if (S.outfit !== O || O.ref !== v) return;
  v.busy = false;
  if (!r.ok) toast(r.error, { err: true });
  else { v.img = r.img; O.dst = r.color; O.vals = r.vals; O.cut = r.cut; O.refImg = r.plain || O.refImg; }
  outFill();
}
async function outTgt() {
  const O = S.outfit; if (!O) return;
  const id = O.tgt.id, pos = O.tgt.pos;
  const r = await api.outfit_target(id, pos);
  if (S.outfit !== O || O.tgt.id !== id || O.tgt.pos !== pos) return;
  if (!r.ok) return toast(r.error, { err: true });
  O.tgt.img = r.img; outFill();
}
function outXY(e, el) { const im = el.querySelector("img"); if (!im) return null; const b = im.getBoundingClientRect(); return [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height]; }
async function outPick(e, k) {
  const O = S.outfit, v = O[k], p = outXY(e, e.currentTarget);
  if (!p || v.busy || p[0] < 0 || p[0] > 1 || p[1] < 0 || p[1] > 1) return;
  if (k === "ref" && O.rtool) return outRefCut("skip", p[0], p[1]);
  v.busy = "옷을 찾는 중…"; outFill();
  const r = k === "ref" ? await api.outfit_pick_ref(p[0], p[1]) : await api.outfit_pick_src(O.tgt.id, O.tgt.pos, p[0], p[1]);
  if (S.outfit !== O) return;
  v.busy = false;
  if (!r.ok) toast(r.error, { err: true });
  else { v.img = r.img; O[k === "ref" ? "dst" : "src"] = r.color; if (r.vals) O.vals = r.vals; if (k === "ref") { O.cut = r.cut; O.refName = O.ref.file || (O.refs.find(x => x.id === O.ref.id) || {}).name || ""; O.refImg = r.plain || ""; } }
  outFill();
}

// ── ② 정지 화면으로 견주기 ──
// 위: 기준 | 새 색. 가운데: '원본 색 남기기' 네 칸. 아래: 막대 세 개와 AI 버튼. 왼쪽: 고른 클립들 (값은 모두 함께, '이 클립만 다르게'면 따로).
const OUT_BARS = [
  ["keep", "원본 색 남기기", "기준 색만", "원본 색 많이", 100, "원래 옷의 색을 얼마나 섞어 남길지"],
  ["bright", "옷 밝기", "기준만큼", "원래 밝기", 100, "옷의 밝기만 기준 화면 쪽으로 옮깁니다 (배경과 얼굴은 그대로)"],
  ["mult", "색 진하기", "색 없음", "진하게", 150, "100%가 기준 화면과 같은 진하기"],
  ["tone", "색 기울기", "", "", 25, "기준 색에서 한쪽으로 조금 기울입니다. 가운데가 기준 화면 그대로", -25],
  ["bag", "배낭 색 진하기", "색 없음", "진하게", 150, "100%가 기준 배낭과 같은 진하기 (따로 맞춘 배낭에만)"]];
const toneWords = c => { const h = (((c || {}).hue ?? 90) % 360 + 360) % 360; return h >= 20 && h < 150 ? ["갈색 쪽", "초록 쪽"] : h >= 150 && h < 330 ? ["초록 쪽", "보라 쪽"] : ["보라 쪽", "주황 쪽"]; };
const outNum = (k, v) => k === "tone" ? Math.round(v) : k === "bright" ? Math.round((1 - v) * 100) : Math.round(v * 100);       // 값 → 막대 (밝기는 오른쪽이 원래 밝기)
const outVal = (k, n) => k === "tone" ? n : k === "bright" ? 1 - n / 100 : n / 100;
const outSay = (k, n, c) => k === "tone" ? (n ? `${toneWords(c)[n > 0 ? 1 : 0]} ${Math.abs(n)}` : "그대로") : k === "bright" ? (n >= 100 ? "원래 밝기" : n <= 0 ? "기준만큼" : `기준 쪽 ${100 - n}%`) : n + "%";
const outVals = id => ({ ...S.outfit.vals, ...(S.outfit.own[id] || {}) });
const outUsd = n => n < .01 ? "$0.01 미만" : "약 $" + n.toFixed(2);

function renderOut2() {
  const O = S.outfit, many = O.clips.length > 1, ai = O.ai || {};
  $("mBody").innerHTML = `<h3>미리보기 <span class="dim">아직 영상은 만들지 않았습니다</span></h3>
  <div class="of3${many ? "" : " one"}">
    ${many ? `<div class="ofl" id="ofRows">${O.clips.map(c => `<div class="oft" data-cid="${c.id}"></div>`).join("")}</div>` : ""}
    <div class="ofw">
      <div class="of2 top"><div><div class="ofi${O.refImg ? " has" : ""}" id="ofBase">${O.refImg ? `<img src="${O.refImg}" draggable="false">` : "<span>기준 화면 파일이 없어 색만 기억하고 있습니다</span>"}<s>기준${O.refName ? " · " + esc(O.refName) : ""}</s></div></div>
        <div id="ofNew"></div></div>
      <div class="ofq" id="ofWhere"></div>
      <div class="ofh"><b>원본 색 남기기</b><span>기준과 가장 비슷해 보이는 칸을 클릭하세요</span></div>
      <div class="of4" id="of4"></div>
      <div class="ofb" id="ofBars"></div>
      <div class="ofa"><button class="small" id="ofAiPick">AI 추천</button><button class="small" id="ofAiTune">AI 자동 미세 조정</button><button class="small" id="ofAiCheck">AI 검사</button><button class="small" id="ofAiMany">세 장면 함께 검사</button>
        <span class="dim" id="ofAiTxt">${ai.on ? `추천·검사 ${outUsd(ai.usd)} · 미세 조정 ${outUsd(ai.tune)} · 세 장면 ${outUsd(ai.many)} (한 번에 드는 예상 요금)` : esc(ai.why || "") + " 클립을 고르지 않았을 때 오른쪽에 나오는 'AI API'에서 켤 수 있습니다."}</span></div>
      <div id="ofAiOut"></div>
    </div></div>`;
  if (many) $("ofRows").onclick = e => { const el = e.target.closest(".oft"); if (el && el.dataset.cid !== O.cur) { O.cur = el.dataset.cid; O.tool = ""; outShow(); outNow(); } };
  $("ofNew").onclick = outNewClick; $("ofNew").onpointerdown = outBox;
  $("ofWhere").onclick = outWhere;
  $("ofWhere").onchange = e => { if (e.target.id === "ofPos") outGo(O.cur, e.target.value / 1000); };
  $("of4").onclick = e => { const el = e.target.closest("[data-keep]"); if (el) outSet("keep", +el.dataset.keep, 0); };
  $("ofAiPick").onclick = () => outAi("pick"); $("ofAiCheck").onclick = () => outAi("check"); $("ofAiTune").onclick = () => outAi("tune"); $("ofAiMany").onclick = () => outAi("many");
  $("ofAiOut").onclick = outAiClick;
  outShow();
}
function outOf(id) { const O = S.outfit; return O.rows[id] || (O.rows[id] = { pos: .5, a: "", b: "", state: "", why: "", fix: 0, n: 0, busy: false, four: null, pick: null, check: null, tune: null, ask: "" }); }
function outShow() {                          // 보고 있는 클립의 모든 칸 새로
  const O = S.outfit; if (!O || O.step !== 2 || !$("ofNew")) return;
  outNew(); outFour(); outBars(); outAiShow(); for (const c of O.clips) outThumb(c.id); outFoot();
}
function outThumb(id) {
  const O = S.outfit, el = document.querySelector(`.oft[data-cid="${id}"]`); if (!O || !el) return;
  const c = O.clips.find(x => x.id === id), v = outOf(id), own = Object.keys(O.own[id] || {}).length;
  el.classList.toggle("on", id === O.cur);
  el.innerHTML = `<div class="ofi${v.b ? " has" : ""}">${v.b ? `<img src="${v.b}" draggable="false">` : "<span>…</span>"}${own ? "<u>따로</u>" : ""}</div><b>${esc(c.name)}</b><small class="${v.state}">${v.state === "ok" ? "✓ " : v.state ? "! " : ""}${esc(v.why || "준비하는 중")}</small>`;
}
function outNew() {
  const O = S.outfit, v = outOf(O.cur), c = O.clips.find(x => x.id === O.cur), u = O.peek ? v.a : v.b;
  $("ofNew").innerHTML = `<div class="ofi${u ? " has" : ""}${O.tool ? " aim" : ""}">${u ? `<img src="${u}" draggable="false">` : `<span>${v.state === "err" ? esc(v.why) : "준비하는 중…"}</span>`}${v.busy && u ? `<i>${v.follow ? "배낭을 영상 내내 따라가는 중…" : "다시 그리는 중…"}</i>` : ""}<s>${O.peek ? "원본" : "새 색"} · ${esc(c.name)}</s></div>`;
  $("ofWhere").innerHTML = `<small class="${v.state}">${v.state === "check" || v.state === "none" ? "! " + esc(v.why) : v.say && !O.peek ? `<span class="ofsay${v.say.near ? " near" : ""}" title="기준 옷과 견주어 잰 결과입니다">잰 결과: ${v.bagsay ? "옷 " : ""}${esc(v.say.text)}</span>${v.bagsay ? ` <span class="ofsay${v.bagsay.near ? " near" : ""}">· 배낭 ${esc(v.bagsay.text)}</span>` : ""}` : ""}</small><span class="g"></span>
    ${OUT_POS.map(([n, p]) => `<button class="mini${Math.abs(v.pos - p) < .01 ? " on" : ""}" data-ofp="${p}">${n}</button>`).join("")}
    <input type="range" class="ofpos" id="ofPos" min="0" max="1000" value="${Math.round(v.pos * 1000)}" title="장면 옮기기">
    <button class="mini${O.peek ? " on" : ""}" data-ofpeek="1" title="바꾸기 전 화면과 번갈아 봅니다">원본 보기</button><span class="ofsep"></span>
    <button class="mini${O.tool === "skip" ? " on" : ""}" data-oft="skip" title="색이 잘못 묻은 자리(뺨 등)를 클릭하면 원래 색으로 돌아갑니다">여기는 빼기</button>
    <button class="mini${O.tool === "add" ? " on" : ""}" data-oft="add" title="같은 옷인데 색이 안 바뀐 자리(그늘진 소매 등)를 클릭하면 함께 바꿉니다">여기도 넣기</button>
    <button class="mini${O.tool === "bag" ? " on" : ""}" data-oft="bag" title="배낭을 네모로 끌어 감싸면 옷과 나눠서 기준 화면의 배낭 색으로 맞춥니다. 인물이 움직여도 영상 내내 따라갑니다">배낭 따로 맞추기</button>
    ${v.fix ? `<button class="mini" data-ofu="1" title="마지막으로 고친 것을 되돌립니다">고친 곳 되돌리기 (${v.fix})</button>` : ""}`;
}
function outFour() {
  const O = S.outfit, v = outOf(O.cur), k = outVals(O.cur).keep, say = { 0: "0% · 기준 색만", .2: "20%", .35: "35%", .5: "50%" };
  const old = $("of4").children.length === 4 && v.four;
  if (!old) $("of4").innerHTML = [0, .2, .35, .5].map(q => `<div data-keep="${q}"><div class="ofi"></div><p></p></div>`).join("");
  [...$("of4").children].forEach((el, i) => {
    const q = +el.dataset.keep, im = v.four && v.four[i];
    el.classList.toggle("on", Math.abs(k - q) < .005);
    el.firstChild.innerHTML = im ? `<img src="${im.img}" draggable="false">` : `<span>${v.state === "none" || v.state === "err" ? "" : "…"}</span>`;
    el.lastChild.innerHTML = say[q] + (im && im.say ? `<i class="ofsay${im.say.near ? " near" : ""}">${esc(im.say.text)}</i>` : "");
  });
}
function outBars() {
  const O = S.outfit, id = O.cur, v = outVals(id), own = O.own[id];
  $("ofBars").innerHTML = OUT_BARS.filter(b => b[0] !== "bag" || outOf(id).bags).map(([k, name, a, b, max, tip, min]) => { const n = outNum(k, v[k] ?? 0), t = toneWords(O.dst);
    return `<label title="${tip}"><b>${name}</b><span>${a || t[0]}</span><input type="range" min="${min || 0}" max="${max}" step="1" value="${n}" data-ofbar="${k}"><span>${b || t[1]}</span><output>${outSay(k, n, O.dst)}</output></label>`; }).join("")
    + (O.clips.length > 1 ? `<label class="own"><input type="checkbox" id="ofOwn"${own ? " checked" : ""}> 이 클립만 다르게 <span class="dim">${own ? "다른 클립의 값은 바뀌지 않습니다" : "꺼 두면 막대 값이 고른 클립 모두에 같이 들어갑니다"}</span></label>` : "");
  for (const el of document.querySelectorAll("[data-ofbar]")) el.oninput = () => {
    const k = el.dataset.ofbar; el.parentNode.querySelector("output").textContent = outSay(k, +el.value, O.dst); outSet(k, outVal(k, +el.value), 160);
  };
  if ($("ofOwn")) $("ofOwn").onchange = async e => {
    const on = e.target.checked, r = await api.outfit_vals(on ? outVals(id) : { keep: null, bright: null, mult: null, tone: null, bag: null }, id);
    if (S.outfit !== O || !r.ok) return;
    O.vals = r.vals; O.own = r.own; outBars(); outThumb(id); if (!on) outNow();
  };
}
let outTimer = 0;
function outSet(k, val, wait) {               // 값 하나 바꿈 → 보고 있는 클립부터 다시 그린다
  const O = S.outfit, id = O.cur, own = !!O.own[id];
  if (own) O.own[id][k] = val; else O.vals[k] = val;
  if (k === "keep") for (const el of $("of4").children) el.classList.toggle("on", Math.abs(+el.dataset.keep - val) < .005);
  if (!wait) outBars();
  O.send = { ...(O.send || {}), [k]: val }; clearTimeout(outTimer);
  outTimer = setTimeout(async () => {
    const send = O.send; O.send = null;
    if (S.outfit !== O || O.step !== 2) return;
    const r = await api.outfit_vals(send, own ? id : null);
    if (S.outfit !== O || !r.ok) return;
    if (Object.keys(send).some(x => x !== "keep")) for (const c of O.clips) if (!own || c.id === id) outOf(c.id).stale = true;
    outNow(own);
  }, wait || 0);
}
async function outStill(id, call) {
  const O = S.outfit, v = outOf(id), n = ++v.n;
  v.busy = true; if (id === O.cur) outNew();
  const r = await (call ? call(v) : api.outfit_still(id, v.pos));
  if (S.outfit !== O || O.step !== 2 || O.rows[id] !== v || v.n !== n) return;
  v.busy = false;
  if (!r.ok) { if (!v.b) { v.state = "err"; v.why = r.error; } else toast(r.error, { err: true }); }
  else {
    Object.assign(v, { a: r.a, b: r.b, state: r.state, why: r.why, fix: r.fix, say: r.say, bagsay: r.bagsay });
    const had = v.bags; v.bags = r.bags; if (!had !== !v.bags && id === O.cur) outBars();       // 배낭 막대는 따로 맞춘 배낭이 있을 때만
    if (r.vals && !O.send && r.vals.mult !== O.vals.mult) { O.vals = { ...O.vals, mult: r.vals.mult }; if (id === O.cur) outBars(); }       // 첫 미리보기에서 재어 맞춘 진하기
  }
  if (id === O.cur) { outNew(); outAiShow(); }
  outThumb(id); outFoot();
}
async function outTiles(id) {
  const O = S.outfit, v = outOf(id), pos = v.pos, r = await api.outfit_four(id, pos);
  if (S.outfit !== O || O.step !== 2 || O.rows[id] !== v || v.pos !== pos || !r.ok) return;
  v.four = r.four; v.stale = false; if (id === O.cur) outFour();
}
async function outNow(only) {                 // 보고 있는 클립 → 네 칸 → 나머지 클립. 그사이 또 바꾸면 앞 차례는 그만
  const O = S.outfit, n = ++O.n, id = O.cur, v = outOf(id), go = () => S.outfit === O && O.step === 2 && O.n === n;
  await outStill(id);
  if (go() && (!v.four || v.stale) && v.b) await outTiles(id);
  if (only === true) return;
  for (const c of O.clips) { if (!go()) return; if (c.id !== id) await outStill(c.id); }
}
const outAll = () => outNow();
function outGo(id, pos) {                      // 다른 장면으로
  Object.assign(outOf(id), { pos, a: "", b: "", four: null, pick: null, check: null, tune: null }); outShow(); return outStill(id).then(() => outTiles(id));
}
function outWhere(e) {
  const O = S.outfit, id = O.cur, v = outOf(id), p = e.target.closest("[data-ofp]"), t = e.target.closest("[data-oft]");
  if (p) return outGo(id, +p.dataset.ofp);
  if (e.target.closest("[data-ofpeek]")) { O.peek = !O.peek; O.tool = ""; return outNew(); }
  if (e.target.closest("[data-ofu]")) return outFix(id, "undo", 0, 0);
  if (t) {
    O.tool = O.tool === t.dataset.oft ? "" : t.dataset.oft; O.peek = false; outNew();
    status(O.tool === "skip" ? "새 색 화면에서 잘못 칠해진 자리를 클릭하세요" : O.tool === "add" ? "새 색 화면에서 색이 안 바뀐 옷을 클릭하세요" : O.tool === "bag" ? "새 색 화면에서 배낭을 네모로 끌어 감싸세요" : "");
  }
}
function outNewClick(e) {
  const O = S.outfit, v = outOf(O.cur), el = e.target.closest(".ofi"); if (!el || !v.b || v.busy || O.peek) return;
  if (O.tool === "bag") return;                // 네모는 outBox가 받는다
  if (!O.tool) return status("잘못된 곳이 있으면 아래의 '여기는 빼기'나 '여기도 넣기'를 먼저 누르세요");
  const q = outXY(e, el); if (q) outFix(O.cur, O.tool, q[0], q[1]);
}
function outBox(e) {                           // 배낭을 네모로 끌어 감싸기
  const O = S.outfit, v = outOf(O.cur), el = e.target.closest(".ofi"); if (O.tool !== "bag" || !el || !v.b || v.busy || O.peek || e.button) return;
  const im = el.querySelector("img").getBoundingClientRect(), at = q => [Math.min(1, Math.max(0, (q.clientX - im.left) / im.width)), Math.min(1, Math.max(0, (q.clientY - im.top) / im.height))];
  const a = at(e), box = document.createElement("b"), host = el.getBoundingClientRect(); let b = a;
  e.preventDefault(); box.className = "ofbox"; el.appendChild(box);
  const move = q => { b = at(q); const x = Math.min(a[0], b[0]), y = Math.min(a[1], b[1]);
    Object.assign(box.style, { left: im.left - host.left + x * im.width + "px", top: im.top - host.top + y * im.height + "px", width: Math.abs(a[0] - b[0]) * im.width + "px", height: Math.abs(a[1] - b[1]) * im.height + "px" }); };
  const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); box.remove(); if (S.outfit !== O) return;
    if (Math.abs(a[0] - b[0]) < .02 || Math.abs(a[1] - b[1]) < .03) return status("배낭의 한쪽 모서리를 누른 채 반대쪽 모서리까지 끌어 주세요");
    outBag(O.cur, a, b); };
  addEventListener("pointermove", move); addEventListener("pointerup", up);
}
async function outBag(id, a, b) {             // 네모를 친 화면을 먼저 보여 주고, 이어서 영상 내내 따라간다
  const O = S.outfit, v = outOf(id), n0 = v.fix; O.tool = "";
  await outStill(id, () => api.outfit_fix(id, v.pos, "bag", a[0], a[1], b[0], b[1]));
  if (S.outfit !== O || O.rows[id] !== v || v.fix <= n0) return;
  v.busy = v.follow = true; if (id === O.cur) outNew();
  const r = await api.outfit_follow(id);
  v.busy = v.follow = false; if (S.outfit !== O || O.rows[id] !== v) return;
  if (!r.ok) toast(r.error, { err: true });
  await outStill(id); if (S.outfit === O) await outTiles(id);
}
async function outFix(id, tool, x, y, pos) {   // pos: 다른 장면에서 짚은 곳이면 그 장면을 보며 고친다
  if (pos !== undefined && Math.abs(pos - outOf(id).pos) > .01) Object.assign(outOf(id), { pos, a: "", b: "", four: null, pick: null, tune: null });
  await outStill(id, v => api.outfit_fix(id, v.pos, tool, x, y));
  if (S.outfit) await outTiles(id);
}

// ── AI 추천 · AI 검사 (누를 때만 보낸다. 받아들이기 전에는 아무것도 바뀌지 않는다) ──
async function outAi(kind) {
  const O = S.outfit, id = O.cur, v = outOf(id), pos = v.pos; if (v.ask || !v.b) return;
  v.ask = kind; outAiShow();
  const r = await (kind === "pick" ? api.outfit_ai_pick(id, pos) : kind === "tune" ? api.outfit_ai_tune(id, pos) : api.outfit_ai_check(id, pos, kind === "many"));
  if (S.outfit !== O) return;
  v.ask = "";
  if (!r.ok) toast(r.error, { err: true });
  else if (v.pos === pos) { if (kind === "pick") v.pick = r; else if (kind === "tune") v.tune = { ...r, on: 0 }; else v.check = { ...r, items: r.items.map(x => ({ ...x, done: "" })) }; }
  if (id === O.cur) { outAiShow(); outFour(); }
}
function outAiShow() {
  const O = S.outfit, v = outOf(O.cur), ai = O.ai || {}, el = $("ofAiOut"); if (!el) return;
  for (const [b, k, n] of [["ofAiPick", "pick", "AI 추천"], ["ofAiTune", "tune", "AI 자동 미세 조정"], ["ofAiCheck", "check", "AI 검사"], ["ofAiMany", "many", "세 장면 함께 검사"]]) {
    $(b).disabled = !ai.on || !!v.ask || !v.b || v.state === "none"; $(b).textContent = v.ask === k ? "묻는 중…" : n; $(b).title = ai.on ? "" : ai.why || "";
  }
  const p = v.pick, c = v.check, u = v.tune, skip = r => (r.skip || []).map(t => `<div class="dim">${esc(t)}</div>`).join("");
  const gsay = g => g ? `<div class="ofsay${g.near ? " near" : ""}">${esc(g.text)}</div>` : "";
  el.innerHTML = (p ? `<div class="ofh"><b>AI 추천</b><span>진하기를 기준에 맞춘 후보입니다. 고르기 전에는 바뀌지 않습니다</span></div>
    <div class="ofcards tune pick">${p.cands.map((x, i) => { const who = p.picks.filter(q => q.i === i).map(q => q.who); return `<div class="ofcard${p.on === i ? " on" : ""}" data-ofpick="${i}"><div class="p"><div><img src="${x.img}">${who.length ? `<u>AI 추천${p.picks.length > 1 ? " · " + who.map(esc).join("·") : ""}</u>` : ""}</div></div>
      <div class="t"><b>원본 색 ${Math.round(x.vals.keep * 100)}% · 진하기 ${Math.round(x.vals.mult * 100)}%</b>${p.near === i ? `<em class="ofnear">재어 보니 가장 가까움</em>` : ""}</div>${gsay(x.say)}</div>`; }).join("")}</div>
    <div class="note">${p.picks.map(x => `<div><b>${esc(x.who)}</b> — ${esc(x.why)} <span class="dim">(확신 ${Math.round(x.sure * 100)}%${x.tips.length ? " · 함께: " + esc(x.tips.join(", ")) : ""})</span></div>`).join("")}${skip(p)}</div>` : "")
    + (u ? (u.steps.length > 1 ? `<div class="ofh"><b>AI 자동 미세 조정</b><span>기준과 가장 비슷한 것을 고르세요. 고르기 전에는 바뀌지 않습니다</span></div><div class="ofcards tune">${u.steps.map((x, i) => `<div class="ofcard${u.on === i ? " on" : ""}" data-oftune="${i}"><div class="p"><div><img src="${x.img}"></div></div>
      <div class="t"><b>${i ? i + "번 고침" : "지금 색"}</b><span>${esc(x.say || "")}</span></div>${gsay(x.gauge)}${x.why ? `<div class="dim">${esc(x.why)}</div>` : ""}</div>`).join("")}</div>`
      : `<div class="note">${u.stop ? "" : "AI가 보기에 지금 색이 기준과 가장 비슷해서 바꿀 것이 없었습니다."}${u.steps[0].gauge ? ` 잰 결과: ${esc(u.steps[0].gauge.text)}` : ""}</div>`) + (u.stop ? `<div class="note">${esc(u.stop)}</div>` : "") + skip(u) : "")
    + (c && c.color ? `<div class="note ofscene"><b>장면마다 옷 색</b>${c.color.rows.map(x => `<div>${esc(x.label)} <span class="ofsay${x.say && x.say.near ? " near" : ""}">${x.say ? esc(x.say.text) : "옷이 작아 재지 못했습니다"}</span></div>`).join("")}${c.color.text ? `<div>${esc(c.color.text)}</div>` : ""}</div>` : "")
    + (c ? (c.items.length ? `<div class="ofcards">${c.items.map((x, i) => `<div class="ofcard ${x.done}"><div class="p"><div><img src="${x.a}"><s>지금</s></div><div><img src="${x.b}"><s>고친 모습</s></div></div>
      <div class="t"><b>${x.tool === "skip" ? "색이 잘못 묻은 곳" : "색이 안 바뀐 옷"}</b><span>${x.label ? `<b>${x.label} 장면</b> · ` : ""}${esc(x.where)} · ${esc(x.who)}</span></div>
      <div class="b">${x.done ? `<span class="dim">${x.done === "yes" ? "✓ 고쳤습니다" : "그대로 두었습니다"}</span>` : `<button class="small primary" data-ofyes="${i}">받아들이기</button><button class="small" data-ofno="${i}">그대로 두기</button>`}</div></div>`).join("")}</div>`
      : `<div class="note">${c.raw ? "AI가 짚은 곳을 확인해 보니 고칠 것이 없었습니다." : "잘못 칠해진 곳을 찾지 못했습니다."} ${c.scenes > 1 ? `클립의 장면 ${c.scenes}개를 본 결과입니다.` : "이 장면만 본 결과입니다."}</div>`) + skip(c) : "");
}
function outAiClick(e) {
  const O = S.outfit, v = outOf(O.cur), y = e.target.closest("[data-ofyes]"), n = e.target.closest("[data-ofno]"), t = e.target.closest("[data-oftune]");
  const k = e.target.closest("[data-ofpick]");
  if (k && v.pick && !v.busy) { v.pick.on = +k.dataset.ofpick; outAiShow(); return outTune(v.pick.cands[v.pick.on].vals); }
  if (t && v.tune && !v.busy) { v.tune.on = +t.dataset.oftune; outAiShow(); return outTune(v.tune.steps[v.tune.on].vals); }
  if (!v.check || v.busy) return;
  if (n) { v.check.items[+n.dataset.ofno].done = "no"; return outAiShow(); }
  if (y) { const x = v.check.items[+y.dataset.ofyes]; x.done = "yes"; outAiShow(); outFix(O.cur, x.tool, x.x, x.y, x.pos); }
}
async function outTune(vals) {                // 고른 모습의 막대 값을 그대로 (이 클립만 다르게면 이 클립만)
  const O = S.outfit, id = O.cur, own = !!O.own[id], r = await api.outfit_vals(vals, own ? id : null);
  if (S.outfit !== O || !r.ok) return;
  O.vals = r.vals; O.own = r.own; outBars(); for (const c of O.clips) if (!own || c.id === id) outOf(c.id).stale = true;
  outNow(own);
}
function outFoot() {
  const O = S.outfit; if (!O || O.step !== 2) return;
  const good = O.clips.filter(c => ["ok", "check"].includes((O.rows[c.id] || {}).state)), wait = O.clips.some(c => !(O.rows[c.id] || {}).state);
  const left = O.clips.length - good.length;
  outBtns([["옷 다시 고르기", () => outStep(1)], ["취소", closeOutfit],
    [wait ? "준비하는 중…" : `${good.length}개 클립에 적용${left ? ` (못 찾은 ${left}개 제외)` : ""}`, outApply, "primary", wait || !good.length]]);
}
async function outApply() {
  const O = S.outfit, skip = O.clips.filter(c => !["ok", "check"].includes((O.rows[c.id] || {}).state)).map(c => c.id);
  outBtns([["적용하는 중…", () => {}, "primary", true]]);
  const r = await api.outfit_apply(skip);
  if (!r.ok) { outFoot(); return toast(r.error, { err: true }); }
  closeOutfit(); apply(r);
  status(`옷 색 맞추기를 시작했습니다 — 끝난 클립부터 새 색으로 바뀝니다`);
}

// ── 타임라인 표시와 오른쪽 칸 ──
function outfitBadge(c) {
  const st = (S.v.outfits || {})[c.id]; if (!st) return "";
  const run = (S.tasks || []).some(t => t.id === "outfit" && (t.clips || []).includes(c.id));
  const [t, k] = st === "done" ? ["✓ 옷 색", "done"] : st === "fail" ? ["! 옷 색", "error"] : run ? ["옷 색 만드는 중", "busy"] : ["옷 색 기다리는 중", "wait"];
  return `<span class="obadge ${k}" data-ob="${c.id}" title="${st === "done" ? "옷 색만 맞추기가 적용된 클립입니다" : st === "fail" ? "옷 색 화면을 만들지 못했습니다 (기록 폴더의 editor.log)" : "뒤에서 만드는 동안은 원래 색으로 보입니다"}">${t}</span>`;
}
let outRunKey = "";
function outfitTick() {                       // 만드는 클립이 바뀌면 표시만 새로
  const t = (S.tasks || []).find(x => x.id === "outfit"), k = t ? (t.clips || []).join() : "";
  if (k === outRunKey || !S.v) return;
  outRunKey = k;
  for (const el of document.querySelectorAll(".obadge")) { const [, c] = findClip(el.dataset.ob); if (c) el.outerHTML = outfitBadge(c); }
}
function outfitHtml(c) {
  const x = outfitFx(c); if (!x) return "";
  const p = x.p, st = (S.v.outfits || {})[c.id];
  const n = (p.adds || []).length + (p.skips || []).length, bg = (p.bags || []).length;
  return `<h4>옷 색만 맞추기</h4><div class="prop"><span class="k">기준</span><span class="v">${esc(p.ref || "")}</span>
    <span class="k">색</span><span class="v ofbar"><em style="background:${rgbCss(p.src)}"></em>→<em style="background:${rgbCss(p.dst)}"></em></span>
    ${bg ? `<span class="k">배낭</span><span class="v ofbar">따로 맞춤 <em style="background:${rgbCss(p.bagdst)}"></em></span>` : ""}
    ${OUT_BARS.filter(b => b[0] === "bag" ? bg : p.v || b[0] === "mult").map(([k, name, , , max, tip, min]) => { const m = outNum(k, p[k] ?? (k === "tone" ? 0 : 1));
      return `<span class="k" title="${tip}">${name}</span><span class="v"><input type="range" min="${min || 0}" max="${max}" step="1" value="${m}" data-ofset="${k}" data-cid="${c.id}" style="width:112px"> <output>${outSay(k, m, p.dst)}</output></span>`; }).join("")}
    ${n ? `<span class="k">고친 곳</span><span class="v">${n}군데</span>` : ""}</div>
    ${p.v ? "" : `<div class="note">예전 판에서 맞춘 클립입니다. 밝기와 원본 색 남기기는 '미리보기에서 다시 고치기'에서 새 방식으로 맞추면 나옵니다.</div>`}
    ${st === "done" ? "" : `<div class="note">${st === "fail" ? "화면을 만들지 못했습니다. 다시 고쳐 적용해 보세요." : "뒤에서 만드는 중입니다. 끝나면 새 색으로 바뀝니다."}</div>`}
    <div class="btnCol"><button data-ofedit="${c.id}">미리보기에서 다시 고치기</button><button data-ofdel="${c.id}">옷 색 맞춤 지우기</button></div>`;
}
document.addEventListener("input", e => { const el = e.target.closest("[data-ofset]"); if (el) el.parentNode.querySelector("output").textContent = outSay(el.dataset.ofset, +el.value, ((outfitFx(findClip(el.dataset.cid)[1]) || {}).p || {}).dst); });
document.addEventListener("change", e => { const el = e.target.closest("[data-ofset]"); if (el) api.outfit_set(el.dataset.cid, { [el.dataset.ofset]: outVal(el.dataset.ofset, +el.value) }).then(apply); });
document.addEventListener("click", e => {
  const a = e.target.closest("[data-ofedit]"), d = e.target.closest("[data-ofdel]");
  if (a) openOutfit([a.dataset.ofedit]);
  if (d) api.outfit_clear([d.dataset.ofdel]).then(r => { apply(r); if (r.ok) status("옷 색 맞춤을 지웠습니다"); });
});

// ── 펀치 인 (중간본 48) ─────────────────────────────────────
// 화면을 확대하는 효과. 값은 fx "punch" {z0, z1, x, y, a, b, ease} — 계산은 nfcore/punch.py. 끄는 동안은 api.punch_try로 재생 화면에서 바로 보고, 놓으면 기록한다.
const punchOf = c => (S.piTry && S.piTry.id === c.id ? S.piTry.p : (fxOf(c, "punch_in") || {}).p) || null;
const piMode = p => Math.abs(p.z0 - p.z1) < 1e-4 ? "hold" : p.z1 > p.z0 ? "in" : "out";
const piPct = z => Math.round(z * 100);
const piSay = p => piMode(p) === "hold" ? `${piPct(p.z0)}%` : `${piPct(p.z0)}→${piPct(p.z1)}%`;
const isVideoClip = c => !!(c && c.media && (mediaOf(c.media) || {}).kind === "video" && (findClip(c.id)[0] || {}).kind === "video");
function punchIds(c) {                       // 고른 영상 클립들 (c를 주면 c가 든 고른 것들)
  const ids = c && !S.sel.has(c.id) ? [c.id] : [...partners(S.sel)];
  return ids.filter(i => isVideoClip(findClip(i)[1]));
}
function punchBadge(c, w) {
  const f = fxOf(c, "punch_in"); if (!f) return "";
  return `<span class="pbadge" style="left:${w > 130 ? 50 : 4}px" title="펀치 인 — 화면을 확대한 클립입니다">🔍 ${piSay(f.p)}</span>`;
}
function punchAdd(ids, mode, z, at) {
  if (!ids.length) return toast("확대할 영상 클립을 고르세요", { err: true });
  status("얼굴 자리를 찾아 확대할 곳을 정하는 중…");
  return api.punch_add(ids, mode, z || 1.2, at || "here").then(r => {
    apply(r); $("insBody").scrollTop = 0;
    if (r.ok) status(mode === "hold" ? `화면을 ${piPct(z || 1.2)}%로 확대했습니다 · 오른쪽 칸에서 크기와 자리를 바꿀 수 있습니다` : "클립 길이에 맞춰 천천히 움직입니다 · 오른쪽 칸에서 바꿀 수 있습니다");
    return r;
  });
}
function punchCut(c) {
  c = c || [...partners(S.sel)].map(i => findClip(i)[1]).find(x => isVideoClip(x) && x.start < S.pos && S.pos < x.start + x.dur)
    || allClips().map(([, x]) => x).find(x => isVideoClip(x) && x.start < S.pos && S.pos < x.start + x.dur);
  if (!c) return toast("재생 위치를 영상 클립 안에 두세요", { err: true });
  const at = S.pos;
  return api.punch_cut(c.id, at, 1.2).then(r => {
    apply(r); if (!r.ok) return;
    const n = allClips().map(([, x]) => x).find(x => isVideoClip(x) && x.start === at && fxOf(x, "punch_in"));
    if (n) { S.sel = new Set([n.id]); renderTimeline(); renderInspector(); }
    status("재생 위치에서 나누고 뒤 조각을 확대했습니다");
  });
}
function punchMenu(c) {                      // 오른쪽 클릭 메뉴
  const ids = punchIds(c), many = ids.length > 1 ? ` (고른 클립 ${ids.length}개)` : "", has = ids.filter(i => fxOf(findClip(i)[1], "punch_in"));
  return [
    [`펀치 인: 120% 확대${many}`, () => punchAdd(ids, "hold")],
    [`펀치 인: 서서히 당겨 들어가기${many}`, () => punchAdd(ids, "in")],
    [`펀치 인: 서서히 물러나기${many}`, () => punchAdd(ids, "out")],
    ...(c.start < S.pos && S.pos < c.start + c.dur ? [["재생 위치에서 나누고 뒤를 확대", () => punchCut(c)]] : []),
    ...(has.length ? [[`펀치 인 지우기${many}`, () => punchDel(has)]] : []), "-"];
}
function punchManyHtml() {
  const ids = punchIds(); if (!ids.length) return "";
  const has = ids.some(i => fxOf(findClip(i)[1], "punch_in"));
  return `<h4>펀치 인 (화면 확대) · 영상 ${ids.length}개</h4><div class="piModes"><button data-pim="hold">확대</button><button data-pim="in">당겨 들어가기</button><button data-pim="out">물러나기</button></div>
    ${has ? '<div class="btnCol"><button data-pim="del">펀치 인 지우기</button></div>' : ""}`;
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-pim]"); if (!b) return;
  const ids = punchIds();
  if (b.dataset.pim === "del") punchDel(ids.filter(i => fxOf(findClip(i)[1], "punch_in"))); else punchAdd(ids, b.dataset.pim);
});
function punchDel(ids) {
  S.piTry = null;
  return api.batch(ids.map(i => ["del_fx", { clip_id: i, fx_id: "punch" }]), "펀치 인 지우기").then(r => { apply(r); if (r.ok) status("펀치 인을 지웠습니다"); });
}
function punchHtml(c) {
  if (!isVideoClip(c)) return "";
  const p = punchOf(c), inside = c.start < S.pos && S.pos < c.start + c.dur;
  const cut = `<button data-pi="cut" title="재생 위치에서 나누고 뒤 조각만 120%로 확대합니다">재생 위치에서 나누고 뒤를 확대</button>`;
  if (!p) return `<h4>펀치 인 (화면 확대)</h4><div class="piModes"><button data-pi="hold">확대</button><button data-pi="in">당겨 들어가기</button><button data-pi="out">물러나기</button></div>
    <div class="btnCol">${cut}</div>`;
  const md = piMode(p), m = mediaOf(c.media) || {}, W = S.v.size[0], max = m.size ? Math.floor(m.size[0] / W * 100) : 100, top = Math.max(p.z0, p.z1);
  const bar = (k, name, z) => `<span class="k">${name}</span><span class="v"><input type="range" min="100" max="200" step="1" value="${piPct(z)}" data-pibar="${k}" style="width:118px"> <output>${piPct(z)}%</output></span>`;
  const off = md !== "hold" && (p.a !== c.src_in || p.b !== c.src_in + c.dur);
  return `<h4>펀치 인 (화면 확대)</h4>
    <div class="piModes">${[["hold", "확대"], ["in", "당겨 들어가기"], ["out", "물러나기"]].map(([k, n]) => `<button data-pi="${k}" class="${md === k ? "on" : ""}">${n}</button>`).join("")}</div>
    <div class="piBox" data-cid="${c.id}" style="aspect-ratio:${S.v.size.join("/")}">${S.piImg && S.piImg.id === c.id ? `<img src="${S.piImg.src}" draggable="false">` : ""}${piFrames(p)}</div>
    <div class="prop">${md === "hold" ? bar("z", "크기", p.z0) : bar("z0", "처음", p.z0) + bar("z1", "끝", p.z1)}</div>
    ${md === "hold" ? "" : `<label class="piEase"><input type="checkbox" data-piease ${p.ease ? "checked" : ""}> 천천히 시작하고 천천히 멈추기</label>`}
    <div class="btnCol"><button data-pi="face">얼굴을 기준으로</button>
    ${off ? '<button data-pi="refit" title="클립을 자르거나 늘여서 움직임이 클립 길이와 달라졌습니다">움직임을 지금 클립 길이에 맞추기</button>' : ""}
    ${inside ? cut : ""}<button data-pi="del">펀치 인 지우기</button></div>
    <div class="note">노란 틀을 끌면 보일 자리가 바뀝니다${md === "hold" ? "" : " (점선은 다른 쪽 끝의 틀)"}. ${m.size ? (top * 100 <= max + 1 ? `원본이 ${m.size.join("×")}라서 ${max}%까지는 선명함이 그대로입니다.` : `원본이 ${m.size.join("×")}라서 확대한 만큼 조금 부드러워집니다.`) : ""}</div>`;
}
function piRect(z, p) { return { l: p.x * (1 - 1 / z), t: p.y * (1 - 1 / z), s: 1 / z }; }
function piFrames(p) {
  const css = r => `left:${r.l * 100}%;top:${r.t * 100}%;width:${r.s * 100}%;height:${r.s * 100}%`;
  const big = Math.max(p.z0, p.z1), small = Math.min(p.z0, p.z1);
  return (piMode(p) !== "hold" && small > 1.0001 ? `<i class="fr dash" style="${css(piRect(small, p))}"></i>` : "") +
    `<i class="fr main" style="${css(piRect(big, p))}"><b></b></i>`;
}
function piLoad(c) {                         // 틀 뒤에 깔 확대 전 화면 (재생 위치의 장면, 클립 밖이면 가운데)
  if (!c || !isVideoClip(c) || !punchOf(c)) return;
  const inside = c.start <= S.pos && S.pos < c.start + c.dur, key = [c.id, c.src_in, c.dur, inside ? S.pos - c.start : -1, JSON.stringify(c.fx.filter(f => f.kind !== "punch_in"))].join();
  if (S.piKey === key || S.playing) return;
  S.piKey = key;
  api.punch_still(c.id, inside ? S.pos : null).then(r => {
    if (!r.ok || S.piKey !== key || !r.src) return;
    S.piImg = { id: c.id, src: r.src };
    const b = document.querySelector(`.piBox[data-cid="${c.id}"]`); if (!b) return;
    const im = b.querySelector("img"); if (im) im.src = r.src; else b.insertAdjacentHTML("afterbegin", `<img src="${r.src}" draggable="false">`);
  });
}
function piPreview(c, p) {                   // 끄는 동안: 기록하지 않고 재생 화면에서만 (한 번에 하나씩, 마지막 값만)
  S.piTry = { id: c.id, p };
  const b = document.querySelector(`.piBox[data-cid="${c.id}"]`);
  if (b) { b.querySelectorAll(".fr").forEach(x => x.remove()); b.insertAdjacentHTML("beforeend", piFrames(p)); }
  if (S.piBusy) { S.piMore = true; return; }
  S.piBusy = true;
  const { z0, z1, x, y, ease } = p;
  S.piN = Math.max(Date.now(), (S.piN || 0) + 1);      // 차례 번호: 놓은 뒤에 늦게 도착한 것은 버려진다
  api.punch_try(c.id, { z0, z1, x, y, ease }, S.piN).then(() => { S.piBusy = false; if (S.piMore && S.piTry) { S.piMore = false; piPreview(findClip(S.piTry.id)[1], S.piTry.p); } S.piMore = false; });
}
function piCommit(c, vals) {
  S.piTry = null; S.piMore = false;
  return api.punch_set(c.id, vals, S.piN || 0).then(r => { apply(r); if (!r.ok) renderInspector(); return r; });
}
const piClip = () => { const b = document.querySelector(".piBox"); return b ? findClip(b.dataset.cid)[1] : [...S.sel].map(i => findClip(i)[1]).find(isVideoClip); };
document.addEventListener("click", e => {
  const b = e.target.closest("[data-pi]"); if (!b) return;
  const k = b.dataset.pi, c = piClip(); if (!c) return;
  const p = punchOf(c);
  if (k === "cut") return punchCut(c);
  if (k === "del") return punchDel([c.id]);
  if (k === "refit") return piCommit(c, { refit: true });
  if (k === "face") return status("얼굴을 찾는 중…"), api.punch_face(c.id, S.pos).then(r => {
    if (!r.ok) return toast(r.error, { err: true });
    if (!r.face) return toast("이 장면에서 얼굴을 찾지 못했습니다. 틀을 끌어 자리를 정할 수 있습니다");
    piCommit(c, { x: r.face[0], y: r.face[1] }).then(() => status("얼굴을 기준으로 확대합니다"));
  });
  if (!p) return punchAdd([c.id], k);
  if (piMode(p) !== k) piCommit(c, { mode: k, z: Math.max(p.z0, p.z1) });
});
document.addEventListener("input", e => {
  const el = e.target.closest("[data-pibar]"); if (!el) return;
  const c = piClip(), p = c && punchOf(c); if (!p) return;
  el.parentNode.querySelector("output").textContent = el.value + "%";
  const z = el.value / 100, k = el.dataset.pibar;
  piPreview(c, { ...p, ...(k === "z" ? { z0: z, z1: z } : { [k]: z }) });
});
document.addEventListener("change", e => {
  const el = e.target.closest("[data-pibar]"), ck = e.target.closest("[data-piease]"), c = (el || ck) && piClip(); if (!c) return;
  if (ck) return piCommit(c, { ease: ck.checked });
  const z = el.value / 100, k = el.dataset.pibar;
  piCommit(c, k === "z" ? { z0: z, z1: z } : { [k]: z });
});
document.addEventListener("pointerdown", e => {
  const box = e.target.closest(".piBox"); if (!box || e.button !== 0) return;
  const c = findClip(box.dataset.cid)[1], p0 = c && punchOf(c); if (!p0) return;
  e.preventDefault();
  const r = box.getBoundingClientRect(), z = Math.max(p0.z0, p0.z1), room = 1 - 1 / z; let p = p0, moved = false;
  const inFrame = e.target.closest(".fr.main"), s = piRect(z, p0);
  const gx = inFrame ? (e.clientX - r.left) / r.width - s.l : 1 / z / 2, gy = inFrame ? (e.clientY - r.top) / r.height - s.t : 1 / z / 2;   // 틀 밖을 누르면 그 자리로
  const mv = x => {
    if (inFrame && !moved && Math.hypot(x.clientX - e.clientX, x.clientY - e.clientY) < 3) return;
    moved = true;
    const at = (v, g) => Math.max(0, Math.min(1, (v - g) / Math.max(1e-6, room)));
    p = { ...p, x: at((x.clientX - r.left) / r.width, gx), y: at((x.clientY - r.top) / r.height, gy) };
    piPreview(c, p);
  };
  const up = () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); if (moved) piCommit(c, { x: p.x, y: p.y }); };
  window.addEventListener("pointermove", mv); window.addEventListener("pointerup", up);
  if (!inFrame) mv(e);
});

// ── 트림 화면 (중간본 49) ─────────────────────────────────────
// 컷 앞뒤 화면을 나란히 두고 한 프레임씩. 누를 때마다 바로 반영되고 (되돌리기 한 번씩), 뒤는 모두 함께 당겨지거나 밀린다.
const TRIM_BACK = 8, TRIM_FWD = 4;           // 필름 줄: 쓰는 쪽 9장 · 잘린 쪽 4장
const trimShown = () => !!(S.trim && !S.trim.play);
function videoCuts() {                       // 영상 클립이 맞닿은 자리들 (시간 순)
  const out = [];
  for (const tr of S.v.tracks) if (tr.kind === "video" && !tr.hide) tr.clips.forEach((c, i) => {
    const n = tr.clips[i + 1];
    if (n && c.start + c.dur === n.start && isVideoClip(c) && isVideoClip(n)) out.push([c, n]);
  });
  return out.sort((a, b) => a[1].start - b[1].start);
}
const trimCut = () => S.trim && videoCuts().find(([a, b]) => a.id === S.trim.left && b.id === S.trim.right);
function openTrim(pair) {
  const cuts = videoCuts();
  if (!cuts.length) return toast("영상 클립 두 개가 맞닿은 자리가 없습니다");
  if (!pair && S.nfcSel) pair = [S.nfcSel.left, S.nfcSel.right];
  const cut = (pair && cuts.find(([a, b]) => a.id === pair[0] && b.id === pair[1]))
    || cuts.reduce((m, x) => Math.abs(x[1].start - S.pos) < Math.abs(m[1].start - S.pos) ? x : m);
  if (S.playing) api.play(false);
  S.trim = { left: cut[0].id, right: cut[1].id, side: (S.trim && S.trim.side) || "a", img: (S.trim && S.trim.img) || {}, ask: {} };
  S.sel.clear(); S.stage = null; $("stage").hidden = true;
  seek(cut[1].start, true); follow(); renderTimeline(); renderTrim(); sendLayout();
}
function closeTrim() {
  S.trim = null; $("trim").hidden = true; $("trim").innerHTML = ""; sendLayout(); updateStage();
}
function trimMenu(c) {
  const cs = videoCuts(), a = cs.find(x => x[1].id === c.id), b = cs.find(x => x[0].id === c.id);
  return [...(a ? [["트림 화면: 이 클립의 앞쪽 컷", () => openTrim([a[0].id, a[1].id])]] : []), ...(b ? [["트림 화면: 이 클립의 뒤쪽 컷", () => openTrim([b[0].id, b[1].id])]] : [])];
}
const trimKeyOf = c => c.media + JSON.stringify(c.fx.filter(f => f.kind !== "fade"));    // 색을 바꾸면 화면도 새로
function trimEdges([a, b]) {
  const f = F(), top = m => Math.floor(((mediaOf(m) || {}).dur || 0) / f);
  return { a: { c: a, at: (a.src_in + a.dur) / f, lo: a.src_in / f + 1, hi: top(a.media) }, b: { c: b, at: b.src_in / f, lo: 0, hi: (b.src_in + b.dur) / f - 1 } };
}
function trimImg(c, i, w) { return ((S.trim.img[trimKeyOf(c)] || {})[w] || {})[i]; }
function trimPull(c, first, n, w) {          // 없는 화면만 한 번에 받아 온다 (자리마다 하나씩만, 받는 동안 바뀌면 마지막 것만)
  const T = S.trim, slot = c.id + w;
  if (T.ask[slot]) { T.ask[slot].next = [c, first, n, w]; return; }
  const top = Math.floor(((mediaOf(c.media) || {}).dur || 0) / F());
  let a = Math.max(0, first), b = Math.min(first + n, top);
  while (a < b && trimImg(c, a, w)) a++;
  while (b > a && trimImg(c, b - 1, w)) b--;
  if (a >= b) return;
  const job = T.ask[slot] = {}, key = trimKeyOf(c);
  api.trim_frames(c.id, a, b - a, w).then(r => {
    delete T.ask[slot];
    if (S.trim !== T) { if (S.trim) S.trim.img = T.img; else return; }
    if (r && r.ok) { const m = ((T.img[key] = T.img[key] || {})[w] = T.img[key][w] || {}); Object.assign(m, r.frames); if (Object.keys(m).length > 300) T.img[key][w] = r.frames; }
    if (S.trim === T && job.next) { const q = job.next; if (findClip(q[0].id)[1]) trimPull(...q); }
    if (S.trim) paintTrim();
  });
}
function renderTrim() {
  const el = $("trim"); if (!S.trim) return;
  const cut = trimCut(); if (!cut) return closeTrim();
  if (S.trim.play) return;
  const cuts = videoCuts(), n = cuts.findIndex(x => x[0].id === cut[0].id && x[1].id === cut[1].id), e = trimEdges(cut), f = F();
  const s = S.v.seams.find(x => x.kind === "nfc" && x.left === cut[0].id && x.right === cut[1].id);
  const off = s && (s.pre || s.post) && (s.p.a_end !== e.a.at * f || s.p.b_start !== e.b.at * f);
  const side = (k, name, more, less) => {
    const x = e[k], room = k === "a" ? x.hi - x.at : x.at;
    return `<div class="tmS ${k}${S.trim.side === k ? " on" : ""}" data-tms="${k}"><div class="tmCap"><b>${name}</b><span>${esc(x.c.name)}</span></div>
      <div class="tmImg"><img data-tmbig="${k}" draggable="false" alt=""></div><div class="tmStrip" data-tmstrip="${k}"></div>
      <div class="tmBtns"><button data-tm="${k}" data-d="-5" title="5프레임 줄이기">−5</button><button data-tm="${k}" data-d="-1" title="1프레임 줄이기">−1</button>
        <span>길이 ${(x.c.dur / TPS()).toFixed(2)}초 <i>${room ? `${room}프레임 더 늘릴 수 있음` : "더 늘릴 수 없음"}</i></span>
        <button data-tm="${k}" data-d="1" title="1프레임 늘리기"${room ? "" : " disabled"}>+1</button><button data-tm="${k}" data-d="5" title="5프레임 늘리기"${room ? "" : " disabled"}>+5</button></div></div>`;
  };
  el.innerHTML = `<div class="tmTop"><b>트림 화면</b><button data-tmgo="-1"${n > 0 ? "" : " disabled"} title="앞 컷으로 (↑)">◀</button><span>컷 ${n + 1} / ${cuts.length}</span><button data-tmgo="1"${n < cuts.length - 1 ? "" : " disabled"} title="다음 컷으로 (↓)">▶</button>
      <span class="tmTip">아래 필름을 누르면 그 자리에서 자릅니다 · ←→ 한 프레임 · Tab 앞뒤 바꾸기</span><button class="tmX" data-tmx title="닫기 (Esc)">닫기</button></div>
    <div class="tmPair">${side("a", "앞 컷 마지막")}${side("b", "뒤 컷 처음")}</div>
    <div class="tmBot"><span class="tmRoll">컷 자리만 옮기기 <button data-tmroll="-1" title="앞 컷을 줄이고 뒤 컷을 늘립니다 (전체 길이 그대로)">◀ 1프레임</button><button data-tmroll="1" title="앞 컷을 늘리고 뒤 컷을 줄입니다 (전체 길이 그대로)">1프레임 ▶</button></span>
      <button class="primary" data-tmplay title="컷 앞뒤 1초를 이어서 재생 (Space)">▶ 이어서 보기</button>
      ${off ? `<span class="tmOff">자리를 옮겨 ${esc(NFC_METHOD[s.p.method] || "컷 연결")} 처리가 꺼졌습니다 <button data-tmre>이 자리에서 다시 이어 붙이기</button></span>` : `<span class="tmOff ok">${s && (s.pre || s.post) ? `${esc(NFC_METHOD[s.p.method] || "")} 처리 전 화면입니다` : ""}</span>`}</div>`;
  el.hidden = false;
  paintTrim();
  trimPull(e.a.c, e.a.at - 1, 1, 1280); trimPull(e.b.c, e.b.at, 1, 1280);
  trimPull(e.a.c, e.a.at - 1 - TRIM_BACK, TRIM_BACK + 1 + TRIM_FWD, 200); trimPull(e.b.c, e.b.at - TRIM_FWD, TRIM_BACK + 1 + TRIM_FWD, 200);
}
function paintTrim() {
  const cut = trimShown() && trimCut(); if (!cut || $("trim").hidden) return;
  const e = trimEdges(cut);
  for (const k of ["a", "b"]) {
    const x = e[k], cur = k === "a" ? x.at - 1 : x.at, img = document.querySelector(`[data-tmbig="${k}"]`), src = trimImg(x.c, cur, 1280) || trimImg(x.c, cur, 200);
    if (src && img.src !== src) img.src = src;
    const i0 = k === "a" ? cur - TRIM_BACK : cur - TRIM_FWD;
    document.querySelector(`[data-tmstrip="${k}"]`).innerHTML = Array.from({ length: TRIM_BACK + 1 + TRIM_FWD }, (_, j) => {
      const i = i0 + j, used = k === "a" ? i <= cur : i >= cur, th = trimImg(x.c, i, 200), can = k === "a" ? i + 1 >= x.lo && i < x.hi : i >= 0 && i <= x.hi;
      return `<i class="${used ? "" : "out"}${i === cur ? " cur" : ""}${can ? "" : " no"}"${can ? ` data-tmf="${i}" title="${k === "a" ? "앞 컷을 이 화면까지" : "뒤 컷을 이 화면부터"}"` : ""}${th ? ` style="background-image:url(${th})"` : ""}></i>`;
    }).join("");
  }
}
function trimDo(da, db) {                    // da: 앞 컷 끝을 옮길 프레임 수, db: 뒤 컷 시작을 옮길 프레임 수 (+는 뒤로)
  const cut = trimCut(); if (!cut || S.trim.wait) return;
  const e = trimEdges(cut), f = F(), T = S.trim;
  T.wait = true;
  return api.do("trim_cut", { left: cut[0].id, right: cut[1].id, a_end: da ? (e.a.at + da) * f : null, b_start: db ? (e.b.at + db) * f : null }).then(r => {
    T.wait = false; const v0 = S.v.rev; apply(r);
    if (r.ok && S.v.rev === v0) status("더 갈 수 없습니다");
    const c = trimCut(); if (c) { S.pos = c[1].start; seek(S.pos, true); }
  });
}
function trimGo(d) {
  const cs = videoCuts(), i = cs.findIndex(x => x[0].id === S.trim.left && x[1].id === S.trim.right) + d;
  if (cs[i]) openTrim([cs[i][0].id, cs[i][1].id]);
}
function trimPlay() {
  const c = trimCut(); if (!c) return;
  S.trim.play = { end: Math.min(S.v.end, c[1].start + TPS()), on: false }; $("trim").hidden = true;
  seek(Math.max(0, c[1].start - TPS()), true); sendLayout();
  api.play(true).then(r => { if (r && r.ok) { S.playing = r.playing; renderPlayhead(); } if (!r || !r.ok || !r.playing) trimStop(); });
}
function trimStop() {
  if (!S.trim || !S.trim.play) return;
  S.trim.play = null; S.playing = false;
  const c = trimCut(); if (c) S.pos = c[1].start;
  api.play(false).then(() => { if (c && S.trim) seek(c[1].start, true); });      // 멈춘 뒤에 옮긴다 (멈추면서 온 자리가 덮지 않게)
  renderPlayhead(); renderTrim(); sendLayout();
}
function trimPlayback(e) {                   // 이어서 보기: 컷 뒤 1초에서 멈추고 트림 화면으로 돌아온다
  const p = S.trim && S.trim.play; if (!p) return;
  if (e.type === "play") { if (e.playing) p.on = true; else if (p.on) trimStop(); }
  else if (e.t >= p.end) trimStop();
}
function trimKey(k) {
  const T = S.trim, st = (n) => T.side === "a" ? trimDo(n, 0) : trimDo(0, n);
  const map = { Left: () => st(-1), Right: () => st(1), "Shift+Left": () => st(-5), "Shift+Right": () => st(5), Up: () => trimGo(-1), Down: () => trimGo(1),
    Tab: () => { T.side = T.side === "a" ? "b" : "a"; renderTrim(); }, Space: trimPlay, Escape: closeTrim };
  if (!map[k]) return false;
  map[k](); return true;
}
$("trim").addEventListener("click", ev => {
  const t = ev.target, q = s => t.closest(s); if (!S.trim) return;
  const sd = q("[data-tms]"); if (sd) S.trim.side = sd.dataset.tms;
  let b;
  if ((b = q("[data-tm]"))) return b.dataset.tm === "a" ? trimDo(+b.dataset.d, 0) : trimDo(0, -b.dataset.d);
  if ((b = q("[data-tmf]"))) { const e = trimEdges(trimCut()), k = S.trim.side, i = +b.dataset.tmf; return k === "a" ? trimDo(i + 1 - e.a.at, 0) : trimDo(0, i - e.b.at); }
  if ((b = q("[data-tmroll]"))) return trimDo(+b.dataset.tmroll, +b.dataset.tmroll);
  if (q("[data-tmplay]")) return trimPlay();
  if ((b = q("[data-tmgo]"))) return trimGo(+b.dataset.tmgo);
  if (q("[data-tmx]")) return closeTrim();
  if (q("[data-tmre]")) return api.seam_reanalyze(S.trim.left, S.trim.right).then(r => { apply(r); if (r.ok) status("지금 자리를 기준으로 다시 분석해 잇습니다. 다 되면 한 번에 바뀝니다"); });
  if (sd) renderTrim();
});

// ── 소리 잇기 (중간본 49): 소리가 바뀌는 자리를 화면 컷과 다르게 ───────────────
// 앞 소리를 뒤 컷까지 이어 가거나(+) 뒤 소리를 먼저 들려준다(-). 남은 소리가 없으면 화면을 줄여서 넘길 수 있다.
function playAround(t, sec = 1.5) {
  S.around = Math.min(S.v.end, t + sec * TPS());
  seek(Math.max(0, t - sec * TPS()), true);
  api.play(true).then(r => { if (r && r.ok) { S.playing = r.playing; renderPlayhead(); } });
}
function aroundPlayback(e) {
  if (S.around && e.type === "pos" && e.t >= S.around) { S.around = null; api.play(false); S.playing = false; renderPlayhead(); }
  else if (S.around && e.type === "play" && !e.playing) S.around = null;
}
function sjHtml(l, r) {
  const k = [l, r, S.v.rev].join();
  if (!S.sj || S.sj.k !== k) api.sound_join(l, r).then(j => { if (!j.ok) return; S.sj = { k, l, r, off: j.off, room: j.room }; const b = $("sjBox"); if (b && b.dataset.k === k) b.innerHTML = sjBody(S.sj); });
  const now = S.sj && S.sj.l === l && S.sj.r === r ? sjBody(S.sj) : "";
  return `<div id="sjBox" data-k="${k}">${now}</div>`;
}
const sjSec = t => (Math.abs(t) / TPS()).toFixed(2).replace(/0$/, "") + "초";
function sjBody(j) {
  if (!j.room) return `<h4>소리 잇기</h4><div class="note">영상과 연결된 두 소리가 맞닿아 있을 때 쓸 수 있습니다.</div>`;
  const [early, late] = j.room, md = S.sjWant && S.sjWant.k === j.l + j.r ? S.sjWant.md : j.off > 0 ? "late" : j.off < 0 ? "early" : "with", top = md === "late" ? late : early, val = md === "late" ? Math.max(0, j.off) : Math.max(0, -j.off);
  const body = md === "with" ? "" : top >= F() ? `<div class="prop"><span class="k">길이</span><span class="v"><input type="range" data-sjbar="${md}" min="0" max="${Math.round(top / F())}" step="1" value="${Math.round(val / F())}" style="width:118px"> <output>${sjSec(val)}</output></span></div>
      <div class="note">${md === "late" ? "화면이 뒤 컷으로 바뀐 뒤에도 앞 소리가 이만큼 더 들립니다." : "화면이 바뀌기 전에 뒤 컷의 소리가 이만큼 먼저 들립니다."} 최대 ${sjSec(top)} (남아 있는 소리만큼)</div>` : "";
  const less = md !== "with" && top < TPS() * .3 ? `<div class="note">${md === "late" ? "앞 영상을 끝까지 써서 더 이어 갈 소리가 " + (top >= F() ? "거의 " : "") + "없습니다. 앞 화면을 조금 먼저 넘기면 앞 소리는 끝까지 들립니다." : "뒤 영상을 처음부터 써서 먼저 들려줄 소리가 " + (top >= F() ? "거의 " : "") + "없습니다. 뒤 화면을 조금 늦게 시작하면 뒤 소리는 처음부터 들립니다."}</div>
      <div class="sjPull">${[.3, .5, 1].map(v => `<button data-sjpull="${md === "late" ? v : -v}">${md === "late" ? "앞 화면 " + v + "초 먼저 넘기기" : "뒤 화면 " + v + "초 늦게 시작"}</button>`).join("")}</div><div class="note">전체 길이가 그만큼 짧아지고, 뒤 클립은 모두 함께 당겨집니다.</div>` : "";
  return `<h4>소리 잇기</h4><div class="piModes">${[["late", "앞 소리 이어 가기"], ["with", "컷과 같이"], ["early", "뒤 소리 먼저"]].map(([k, n]) => `<button data-sj="${k}" class="${md === k ? "on" : ""}">${n}</button>`).join("")}</div>${body}${less}
    <div class="btnCol"><button data-sjplay title="컷 앞뒤 1.5초를 들어 봅니다">▶ 이어서 들어 보기</button></div>`;
}
function sjInspector(body) {
  const { left, right } = S.nfcSel, a = findClip(left)[1], b = findClip(right)[1];
  if (!a || !b) { S.nfcSel = null; return renderInspector0(); }
  $("insTitle").textContent = "소리 잇기";
  body.innerHTML = `<div class="prop"><span class="k">앞 영상</span><span class="v">${esc(a.name)}</span><span class="k">뒤 영상</span><span class="v">${esc(b.name)}</span></div>${sjHtml(left, right)}`;
}
function openSj(l, r) { S.lv = S.gd = null; S.sel.clear(); S.range = null; S.selSeam = null; S.nfcSel = { left: l, right: r, snd: true }; renderTimeline(); renderInspector(); }
function sjItems(c) {                        // 소리 클립 오른쪽 클릭 메뉴
  const v = allClips().find(([tr, x]) => tr.kind === "video" && c.link && x.link === c.link); if (!v) return [];
  const cs = videoCuts(), a = cs.find(x => x[1].id === v[1].id), b = cs.find(x => x[0].id === v[1].id);
  const out = [...(a ? [["소리 잇기: 앞쪽 컷…", () => openSj(a[0].id, a[1].id)]] : []), ...(b ? [["소리 잇기: 뒤쪽 컷…", () => openSj(b[0].id, b[1].id)]] : [])];
  return [...(out.length ? ["-", ...out] : []), "-", [selSoundIds().length > 1 ? `고른 소리 ${selSoundIds().length}개의 음량 고르게 맞추기…` : "컷마다 다른 음량 고르게 맞추기…", () => lvOpen(selSoundIds().length > 1 ? selSoundIds() : [])]];
}
document.addEventListener("click", e => {
  const j = S.sj, q = s => e.target.closest(s); if (!j || !q("#sjBox")) return;
  const run = (op, kw, say) => doOp(op, { left: j.l, right: j.r, ...kw }).then(r => { if (r && r.ok && say) status(say); return r; });
  let b;
  if ((b = q("[data-sj]"))) {
    const md = b.dataset.sj, [early, late] = j.room, half = Math.round(TPS() / 2 / F()) * F(), top = md === "late" ? late : early;
    S.sjWant = md === "with" ? null : { k: j.l + j.r, md };
    if (md === "with") return j.off ? run("sound_cut", { off: 0 }, "소리와 화면이 함께 바뀝니다") : renderInspector();
    if (top >= F() && (md === "late" ? j.off <= 0 : j.off >= 0)) return run("sound_cut", { off: (md === "late" ? 1 : -1) * Math.min(half, top) }, md === "late" ? "앞 소리를 뒤 컷까지 이어 갑니다" : "뒤 소리를 먼저 들려줍니다");
    return renderInspector();
  }
  if ((b = q("[data-sjpull]"))) { const d = Math.round(+b.dataset.sjpull * TPS() / F()) * F(); return run("sound_pull", { d }, d > 0 ? "앞 화면을 먼저 넘기고 앞 소리는 끝까지 들립니다" : "뒤 화면을 늦게 시작하고 뒤 소리는 처음부터 들립니다"); }
  if (q("[data-sjplay]")) { const c = findClip(j.r)[1]; if (c) playAround(c.start); }
});
document.addEventListener("input", e => { const el = e.target.closest("[data-sjbar]"); if (el) el.parentNode.querySelector("output").textContent = sjSec(el.value * F()); });
document.addEventListener("change", e => {
  const el = e.target.closest("[data-sjbar]"); if (!el || !S.sj) return;
  doOp("sound_cut", { left: S.sj.l, right: S.sj.r, off: (el.dataset.sjbar === "late" ? 1 : -1) * el.value * F() });
});

// ── 컷마다 다른 음량 고르게 ────────────────────────────────
function lvOpen(ids = []) {
  S.sel.clear(); S.range = null; S.nfcSel = S.gd = null; S.selSeam = null;
  S.lv = { ids, rows: null, skip: new Set(), ref: null, kinds: {}, rev: -1 };
  renderTimeline(); renderInspector();
}
function lvLoad() {
  const L = S.lv; L.rev = S.v.rev;
  api.levels(L.ids, L.ref, L.kinds).then(r => { if (S.lv !== L) return; if (!r.ok) { S.lv = null; toast(r.error, { err: true }); } else L.rows = r.rows; renderInspector(); });
}
const LV_KIND = { act: "대사·효과음", amb: "배경 소리", none: "소리 없음" };
function lvInspector(body) {
  const L = S.lv; $("insTitle").textContent = "음량 고르게 맞추기";
  if (L.rev !== S.v.rev) lvLoad();
  if (!L.rows) { body.innerHTML = '<div class="note">컷마다 소리 크기를 재는 중입니다…</div>'; return; }
  const go = L.rows.filter(r => r.d && !L.skip.has(r.id)), lo = Math.min(-50, ...L.rows.map(r => r.lufs)), w = v => Math.max(2, Math.min(100, (v - lo) / (-8 - lo) * 100));
  const row = r => `<div class="lvR${r.d ? "" : " ok"}"><label><input type="checkbox" data-lv="${r.id}" ${r.d && !L.skip.has(r.id) ? "checked" : ""}${r.d ? "" : " disabled"}></label>
      <button class="lvN" data-lvgo="${r.start}" title="${esc(r.name)} — 눌러서 이 자리로">${esc(r.name)}</button><b class="${r.d > 0 ? "up" : r.d < 0 ? "dn" : ""}">${r.d ? (r.d > 0 ? "+" : "") + r.d.toFixed(1) + " dB" : r.kind === "none" ? "—" : "알맞음"}</b>
      <span class="lvB"><i style="width:${w(r.lufs)}%"></i>${r.d ? `<u style="left:${w(r.lufs + r.d)}%"></u>` : ""}</span>
      ${r.kind === "none" ? "" : `<button class="mini" data-lvkind="${r.id}" title="무리를 잘못 봤으면 눌러서 바꿉니다">${LV_KIND[r.kind]}</button><button class="mini${L.ref === r.id ? " on" : ""}" data-lvref="${r.id}" title="같은 무리를 이 컷의 크기에 맞춥니다">기준</button>`}</div>`;
  const part = k => { const g = L.rows.filter(r => r.kind === k); return g.length ? `<h4>${LV_KIND[k]} · ${g.length}개</h4>${g.map(row).join("")}` : ""; };
  body.innerHTML = `<div class="note">막대가 지금 크기, 노란 선이 맞춘 뒤 크기입니다. 대사가 있는 컷과 배경 소리만 있는 컷은 따로 맞춥니다.</div>${part("act")}${part("amb")}${part("none")}
    <div class="btnCol" style="margin-top:10px"><button class="primary" data-lvapply ${go.length ? "" : "disabled"}>${go.length ? `고른 ${go.length}개에 적용` : "고칠 것이 없습니다"}</button><button data-lvclose>닫기</button></div>
    <div class="note">적용한 뒤 들어 보고, 되돌리려면 Ctrl+Z를 누르면 됩니다. 1 dB보다 작은 차이는 그대로 둡니다.</div>`;
}
document.addEventListener("click", e => {
  const q = s => e.target.closest(s); if (q("[data-lvopen]")) return lvOpen();
  const L = S.lv; if (!L || !L.rows || !q("#insBody")) return; let b;
  if ((b = q("[data-lvgo]"))) { seek(+b.dataset.lvgo, true); follow(); }
  else if ((b = q("[data-lvkind]"))) { const r = L.rows.find(x => x.id === b.dataset.lvkind); L.kinds[r.id] = r.kind === "act" ? "amb" : "act"; lvLoad(); }
  else if ((b = q("[data-lvref]"))) { L.ref = L.ref === b.dataset.lvref ? null : b.dataset.lvref; lvLoad(); }
  else if (q("[data-lvclose]")) { S.lv = null; renderInspector(); }
  else if (q("[data-lvapply]")) {
    const go = L.rows.filter(r => r.d && !L.skip.has(r.id));
    api.batch(go.map(r => ["shift_audio", { clip_ids: [r.id], d: r.d }]), "음량 고르게").then(r => { apply(r); if (r.ok) status(`소리 ${go.length}개의 음량을 맞췄습니다`); });
  }
});
document.addEventListener("change", e => { const b = e.target.closest("[data-lv]"); if (!b || !S.lv) return; b.checked ? S.lv.skip.delete(b.dataset.lv) : S.lv.skip.add(b.dataset.lv); renderInspector(); });

// ── 생성 결함 찾기 (중간본 50) ─────────────────────────────
// 버튼을 누를 때만 보낸다. 찾은 것은 때와 자리만 알려 주고 아무것도 자동으로 고치지 않는다.
function genRows() { return (S.v && S.v.gen && S.v.gen.rows) || []; }
function gdLine() {
  const g = S.v.gen || {}, r = g.run, n = genRows().filter(x => !x.gone).length;
  return r && r.busy ? ` · 찾는 중 ${r.done} / ${r.n}` : g.seen ? ` · ${n ? `찾은 곳 ${n}` : "찾은 결함 없음"} (본 컷 ${g.seen} / ${g.cuts})` : "";
}
function gdOpen(ids = [], on = null) {
  S.sel.clear(); S.range = null; S.nfcSel = null; S.selSeam = null; S.lv = null; S.diagSel = null;
  S.gd = { ids, mode: ids.length ? "some" : "all", info: null, again: false, pics: (S.gd && S.gd.pics) || {}, on, rev: "" };
  renderTimeline(); renderInspector();
}
function gdLoad() {
  const G = S.gd; G.rev = `${S.v.rev}|${(S.v.gen || {}).rev}`;
  api.gen_info(G.ids).then(r => { if (S.gd !== G) return; if (r.ok) G.info = r; else toast(r.error, { err: true }); renderInspector(); });
}
function gdPic(id) {
  const G = S.gd; if (G.pics[id] !== undefined) return;
  G.pics[id] = ""; api.gen_picture(id).then(r => { G.pics[id] = (r.ok && r.src) || ""; if (S.gd === G) { const el = document.querySelector(`[data-gdpic="${CSS.escape(id)}"]`); if (el && G.pics[id]) el.innerHTML = `<img src="${G.pics[id]}">`; } });
}
function onGen(e) {
  if (!S.v) return;
  S.v.gen = e.gen; renderTimeline(); if (S.ptab === "diag") renderDiag(); diagBadge(); if (S.gd) renderInspector();
  const r = e.gen.run; if (!r) return;
  if (r.err && !r.busy && S.gdErr !== r.err + r.n) { S.gdErr = r.err + r.n; toast(`생성 결함 찾기를 멈췄습니다 — ${r.err}`, { err: true }); }
  if (e.end) { if (S.ptab === "diag") loadDiag(); const n = genRows().filter(x => !x.gone).length; toast(`생성 결함 찾기 끝 — 본 컷 ${r.done}개 · ${n ? `찾은 곳 ${n}` : "찾은 결함 없음"} (약 $${r.usd.toFixed(2)})`); }
}
const usd = v => v < .01 ? "$0.01 미만" : `$${v.toFixed(2)}`;
function gdInspector(body) {
  const G = S.gd, g = S.v.gen || {}, r = g.run, I = G.info; $("insTitle").textContent = "생성 결함 찾기";
  if (G.rev !== `${S.v.rev}|${g.rev}`) gdLoad();
  if (!I) { body.innerHTML = '<div class="note">컷을 세는 중입니다…</div>'; return; }
  const busy = r && r.busy, p = I[G.mode], n = G.again ? p.n : p.new, cost = G.again ? p.usd_all : p.usd, rows = genRows(), live = rows.filter(x => !x.gone), gone = rows.length - live.length;
  live.slice(0, 40).forEach(x => gdPic(x.id));
  const top = busy ? `<div class="gdProg"><i style="width:${r.n ? r.done / r.n * 100 : 0}%"></i></div><div class="note">${r.n}컷 가운데 ${r.done}컷을 봤습니다 · 지금까지 약 ${usd(r.usd)}. 편집을 계속하셔도 됩니다.</div><div class="btnCol"><button data-gdstop>그만 찾기</button></div>`
    : `<div class="piModes"><button data-gdmode="all" class="${G.mode === "all" ? "on" : ""}">전체 ${I.all.n}컷</button><button data-gdmode="some" class="${G.mode === "some" ? "on" : ""}" ${I.some.n ? "" : "disabled"} title="타임라인에서 컷을 고르고 우클릭해서 '생성 결함 찾기'를 누르면 고른 컷만 봅니다">고른 ${I.some.n}컷</button></div>
      <div class="gdSum">${n ? `볼 컷 <b>${n}개</b>${I.why ? "" : ` · 예상 비용 <b>약 ${usd(cost)}</b>`}` : "이 컷은 모두 이미 봤습니다"}${!G.again && p.n > p.new && p.new ? `<br><span class="dim">이미 본 ${p.n - p.new}컷은 다시 보지 않습니다</span>` : ""}</div>
      ${p.n > p.new ? `<label class="gdAgain"><input type="checkbox" data-gdagain ${G.again ? "checked" : ""}> 이미 본 컷도 다시 보기 (AI 모델을 바꿨을 때)</label>` : ""}
      ${I.why ? `<div class="note warnNote">${esc(I.why)}</div>` : ""}
      <div class="btnCol"><button class="primary" data-gdstart ${n && !I.why ? "" : "disabled"}>찾기 시작</button></div>`;
  const card = x => `<div class="gdC lv${x.severity}${G.on === x.id ? " on" : ""}" data-gdcard="${esc(x.id)}">
      <button class="gdP" data-gdgo="${esc(x.id)}" title="눌러서 이 자리로" ><span data-gdpic="${esc(x.id)}">${G.pics[x.id] ? `<img src="${G.pics[x.id]}">` : "화면 준비 중…"}</span></button>
      <div class="gdT"><b class="mono">${tc(x.t0)}</b><span class="gdK">${esc(x.name)}</span>${x.split ? '<span class="unsure">확인 필요</span>' : ""}</div>
      <div class="gdW">${esc(x.what)}</div>${x.split ? '<div class="dim">두 AI의 판단이 다릅니다. 직접 보고 정하시면 됩니다.</div>' : ""}
      <div class="gdB">${x.hide ? `<button class="small" data-gdhide="${esc(x.id)}" title="이 컷 전체를 결함이 화면 밖으로 나갈 만큼만 확대합니다 (되돌리기 한 번)">확대해서 가리기 (${Math.round(x.hide[0] * 100)}%)</button>` : ""}<button class="small" data-gdorder="${esc(x.clip)}" title="첨부 파일과 프롬프트를 준비합니다">이 컷 다시 만들기…</button><button class="small" data-gdskip="${esc(x.id)}" title="이 결함을 목록에서 뺍니다">무시</button></div></div>`;
  const none = !live.length && g.seen && !busy;
  body.innerHTML = `<div class="note">AI에게 컷의 정지 화면을 보여 주고 손·얼굴·사물이 잘못 만들어진 곳을 찾습니다. 찾기만 하고 고치지 않습니다.</div>${top}
    ${live.length ? `<h4>찾은 곳 ${live.length}</h4>${live.map(card).join("")}` : ""}
    ${none ? `<div class="gdNone">본 컷 ${g.seen}개에서 찾은 결함이 없습니다.</div>` : ""}
    ${r && r.bad ? `<div class="note warnNote">${r.bad}컷은 화면이나 답을 읽지 못해 보지 못했습니다. 다시 누르면 그 컷만 봅니다.</div>` : ""}
    ${gone ? `<div class="note">확대해서 화면 밖으로 나간 결함 ${gone}곳은 뺐습니다.</div>` : ""}
    <div class="note">AI가 아주 작은 결함은 놓칠 수 있습니다. ${g.seen ? '<button class="mini" data-gdunskip>무시한 것 다시 보이기</button>' : ""}</div>
    <div class="btnCol"><button data-gdclose>닫기</button></div>`;
}
function gdTake(r) { if (!r.ok) return toast(r.error, { err: true }); S.v.gen = r.gen; renderTimeline(); renderInspector(); if (S.ptab === "diag") renderDiag(); diagBadge(); }
document.addEventListener("click", e => {
  const q = s => e.target.closest(s); let b;
  if (q("[data-gdopen]")) return gdOpen();
  if ((b = q("[data-gdgo]"))) {
    const x = genRows().find(y => y.id === b.dataset.gdgo); if (!x) return;
    if (!S.gd) gdOpen([], x.id); S.gd.on = x.id; seek(x.t0, true); follow(); renderTimeline(); renderInspector();
    const el = document.querySelector(`[data-gdcard="${CSS.escape(x.id)}"]`); if (el && !b.closest("[data-gdcard]")) el.scrollIntoView({ block: "nearest" });
    return;
  }
  const G = S.gd; if (!G || !q("#insBody")) return;
  if ((b = q("[data-gdmode]"))) { G.mode = b.dataset.gdmode; renderInspector(); }
  else if (q("[data-gdstart]")) { const ids = G.mode === "some" ? G.ids : null, again = G.again; G.again = false; api.gen_start(ids, again).then(gdTake); }
  else if (q("[data-gdstop]")) api.gen_stop().then(gdTake);
  else if ((b = q("[data-gdorder]"))) openOrder("redo", [b.dataset.gdorder]);
  else if ((b = q("[data-gdskip]"))) api.gen_skip(b.dataset.gdskip).then(gdTake);
  else if (q("[data-gdunskip]")) api.gen_skip(null).then(gdTake);
  else if ((b = q("[data-gdhide]"))) { b.disabled = true; api.gen_cover(b.dataset.gdhide).then(r => { apply(r); if (r.ok) status(`이 컷을 ${Math.round(r.z * 100)}%로 확대해 가렸습니다 (되돌리기: Ctrl+Z)`); }); }
  else if (q("[data-gdclose]")) { S.gd = null; renderTimeline(); renderInspector(); }
});
document.addEventListener("change", e => { const b = e.target.closest("[data-gdagain]"); if (b && S.gd) { S.gd.again = b.checked; renderInspector(); } });

// ── 연결 컷 생성 (중간본 53~55) ───────────────────────────────
// 창 하나에 세 걸음: ① 첨부·설정 → ② 프롬프트 → ③ 새 영상 확인. '완료'를 누를 때만 타임라인이 바뀐다.
const odNext = c => { const [tr] = findClip(c.id); const n = tr && tr.clips.find(x => Math.abs(x.start - c.start - c.dur) < F()); return n && n.media && (mediaOf(n.media) || {}).kind === "video" ? n : null; };
function odMenu(c) {
  const n = odNext(c);
  return [...(n ? [["연결 컷 생성… (다음 컷과의 사이)", () => openOrder("link", [c.id, n.id])]] : []), ["이 컷 다시 만들기…", () => openOrder("redo", [c.id])],
    ...((mediaOf(c.media) || {}).draft ? [["초안을 고화질로 완성…", () => openOrder("redo", [c.id], { step: 3, final: true })]] : [])];
}
async function openOrder(kind, ids, opt = {}) {
  if (S.modal) return;
  status("화면을 준비하는 중…");
  const r = await api.order_open(kind, ids);
  if (!r.ok) return toast(r.error, { err: true });
  const v = r.order;
  S.order = { v, step: opt.step || (v.takes.some(t => t.st === "run") || v.takes.length && !v.takes.some(t => t.placed) ? 3 : v.text ? 2 : 1), pics: {}, busy: "", made: null, view: "", say: "", plays: {}, count: 1 };
  S.modal = true; sendLayout();
  $("modal").classList.add("wide", "outfit", "order"); $("modal").hidden = false;
  odRender(); odLooks(); if (kind === "link" || v.kind === "link") odJoined();
  const d = opt.final && v.takes.find(t => t.placed && t.draft && !t.hd); if (d) odFinal(d.id, "1080p");
}
async function closeOrder() {
  if (!S.order) return;
  await odFlush(); if (!S.order) return;
  for (const p of Object.values(S.order.plays)) if (p.url) URL.revokeObjectURL(p.url);
  S.order = null; S.modal = false;
  $("modal").hidden = true; $("modal").classList.remove("wide", "outfit", "order"); $("mBody").innerHTML = "";
  sendLayout(); api.order_close(); renderTasks();
}
let odT = 0, odWait = null;
function odLater(vals) {                       // 글 칸: 잠깐 쉬면 저장하고 검사만 새로 그린다 (쓰던 자리는 그대로)
  const was = odWait || {};
  for (const k of ["add", "answer"]) if (vals[k]) vals = { ...vals, [k]: [...(was[k] || []), ...vals[k]] };      // 여러 칸을 잇달아 고쳐도 모두 남게
  odWait = { ...was, ...vals }; clearTimeout(odT); odT = setTimeout(odFlush, 500);
}
async function odFlush() {
  clearTimeout(odT); const w = odWait, O = S.order; odWait = null; if (!w || !O) return;
  const r = await api.order_set(w); if (S.order !== O) return;
  if (r.ok) { O.v = r.order; if (O.step === 2) { odCheck(); const d = document.querySelector(".odDn"), a = $("odAi"); if (d && !O.v.denied) d.remove(); if (a && w.must !== undefined && !O.busy) a.textContent = odAiLabel(O.v); } }
}
async function odDo(call, busy = "") {         // 부르고 창을 새로 그린다
  const O = S.order; if (!O || O.busy) return null;
  await odFlush(); if (S.order !== O) return null;
  O.busy = busy || "…"; if (busy) odRender();
  const r = await call(); if (S.order !== O) return null;
  O.busy = "";
  if (!r.ok) toast(r.error, { err: true }); else if (r.order) O.v = r.order;
  odRender(); return r.ok ? r : null;
}
const odSet = vals => odDo(() => api.order_set(vals));
const odSeg = (k, opts, val, dis = "") => `<span class="odSeg">${opts.map(([v, t, tip]) => `<button data-od="${k}" data-v="${esc(String(v))}" class="${String(v) === String(val) ? "on" : ""}" ${dis} title="${esc(tip || "")}">${esc(t)}</button>`).join("")}</span>`;
function odRender() {
  const O = S.order; if (!O) return;
  const v = O.v, step = O.step, tab = (n, t) => `<button data-odstep="${n}" class="${step === n ? "on" : ""}">${"①②③"[n - 1]} ${t}</button>`;
  if (O.view === "dict") return;                // 프롬프트 사전 창이 위에 있다
  if (O.view) return O.view === "hf" ? odHfDraw() : odGenDraw();
  const y = document.querySelector("#mBody .odScroll"), top = y && O.drawn === step ? y.scrollTop : 0;
  const vd = $("tkV"), going = vd && !vd.paused && !vd.ended;
  $("mBody").innerHTML = `<h3>${v.kind === "link" ? "연결 컷 생성" : "연결 컷 생성 · 이 컷 다시 만들기"} <span class="dim">${esc(v.name)}</span></h3>
    <div class="odTabs">${tab(1, "첨부와 설정")}${tab(2, "프롬프트")}${tab(3, "새 영상 확인")}</div>
    <div class="odScroll">${step === 1 ? odStep1(v) : step === 2 ? odStep2(v) : odStep3(v)}</div><div class="odBar" id="odBar" role="alert" hidden></div>`;
  odBar(); O.drawn = step; const el = document.querySelector("#mBody .odScroll"); if (el) el.scrollTop = top;
  if (step === 1 || step === 2 && v.scan.length) for (const x of v.items) odPic(x);
  if (step === 2) odCheck();
  if (step === 3) odPlayer(vd, going);
  outBtns([["닫기", closeOrder], ...(step === 2 ? [["‹ 이전", () => odGo(1)]] : step === 3 ? [["‹ 프롬프트 고치기", () => odGo(2)]] : []),
    ...(step === 1 ? [["다음: 프롬프트 ›", () => odGo(2), "primary"]] : step === 2 ? [["새 영상 확인 ›", () => odGo(3)], ["영상 생성…", odGen, "primary", !v.text.trim() || !!O.busy]] : [[O.busy === "done" ? "넣는 중…" : v.new ? `완료 · ${(v.takes.find(t => t.id === v.pick) || {}).n}번을 타임라인에 넣기` : "완료 · 타임라인에 넣기", odDone, "primary", !v.new || !!O.busy]])]);
}
async function odDone() {
  const O = S.order; if (!O || O.busy || !O.v.new) return;
  await odFlush(); O.busy = "done"; odRender();
  const r = await api.order_done(); if (S.order !== O) return;
  O.busy = "";
  if (!r.ok) { toast(r.error, { err: true }); return odRender(); }
  await closeOrder(); apply(r); S.sel = new Set([r.clip]); renderTimeline(); renderInspector(); seek(r.at, true); follow();
  toast(r.say.join(". ") + ".", { long: true });
}
// ── 영상 생성: 비용 확인 → 만들기 (중간본 55) ──
const cr = n => (Math.round(n * 100) / 100).toLocaleString("ko-KR") + "크레딧";
async function odAskCost(call, retry) {
  const O = S.order; if (!O || O.busy) return;
  await odFlush(); if (S.order !== O) return;
  O.warn = null; O.view = "gen"; O.q = null; O.busy = "quote"; O.say = "Higgsfield 연결 확인하는 중"; O.retry = retry; odRender();
  const r = await call(); if (S.order !== O) return;
  O.busy = "";
  if (r.ok) { O.q = r.quote; O.count = Math.min(O.count, O.q.max); return odRender(); }
  if (["none", "login", "workspace"].includes(r.code)) { O.view = "hf"; O.hf = null; odRender(); return odHfLoad(); }
  O.view = ""; O.warn = { t: r.error, k: O.v.items.some(x => x.empty && !x.off) ? "void" : O.v.text.includes(OD_GONE) ? "gone" : "" };
  if (!O.fin && O.warn.k) O.step = O.warn.k === "void" ? 1 : 2;
  odRender(); odPoint();
}
// 영상 생성을 막은 까닭: 창 안, 누른 단추 바로 위에. 고치면 저절로 없어진다 (중간본 60-3)
const OD_GONE = "[뺀 레퍼런스:";
function odBar() {
  const O = S.order, el = $("odBar"); if (!O || !el) return;
  const w = O.warn, t = $("odText") ? $("odText").value : O.v.text;
  if (w && (w.k === "void" && !O.v.items.some(x => x.empty && !x.off) || w.k === "gone" && !t.includes(OD_GONE))) O.warn = null;
  const say = { void: "빈 칸 보기", gone: "그 문장 보기" };
  el.hidden = !O.warn;
  el.innerHTML = O.warn ? `<i>!</i><span>${esc(O.warn.t)}</span>${say[O.warn.k] ? `<button class="small" data-odbar="go">${say[O.warn.k]}</button>` : ""}<button class="x" data-odbar="x" aria-label="닫기" title="닫기">×</button>` : "";
}
function odPoint() {                            // 고칠 곳으로 데려간다
  const O = S.order, w = O && O.warn; if (!w || !w.k) return;
  const to = w.k === "void" ? 1 : 2; if (O.step !== to) { O.step = to; odRender(); }
  if (w.k === "void") { const x = O.v.items.find(q => q.empty && !q.off), r = x && document.querySelector(`[data-refkey="${x.key}"]`); if (r) { r.scrollIntoView({ block: "center" }); r.classList.add("hit"); } return; }
  const el = $("odText"); if (!el) return;
  const i = el.value.indexOf(OD_GONE), j = el.value.indexOf("]", i) + 1; if (i < 0) return;
  el.scrollIntoView({ block: "nearest" }); el.focus({ preventScroll: true }); el.setSelectionRange(i, j || i + OD_GONE.length);
  el.scrollTop = Math.max(0, el.scrollHeight * i / el.value.length - el.clientHeight / 2);
}
const odGen = () => { S.order.fin = null; return odAskCost(() => api.hf_quote(), odGen); };
const odFinal = (id, res) => { S.order.fin = { id, res }; return odAskCost(() => api.hf_quote_final(id, res), () => odFinal(id, res)); };
function odGenDraw() {
  const O = S.order, q = O.q, n = O.count, sum = q ? q.each * n : 0, poor = q && q.balance != null && q.balance < sum, back = () => { O.view = ""; O.fin = null; odRender(); };
  $("mBody").innerHTML = `<h3>${O.fin ? "초안을 고화질로 완성" : "영상 생성"} <span class="dim">${esc(O.v.name)}</span></h3>` + (!q ? `<div class="hfWait"><i class="spin"></i><b id="odSay">${esc(O.say)}</b><span class="dim">아직 크레딧은 들지 않습니다</span></div>`
    : `<div class="hfQ">
      <div class="odR"><span>내용</span><b>${esc(q.model)} · ${q.sec}초 · ${esc(q.res === "480p" ? "480p 초안" : q.res)}</b></div>
      ${O.fin ? `<div class="odR"><span>화질</span>${odSeg("fin", [["1080p", "1080p"], ["4k", "4K"]], O.fin.res, O.busy ? "disabled" : "")}</div><div class="odP dim">${q.n ? `${q.n}번 초안과 ` : "초안과 "}움직임까지 같은 영상으로 완성합니다. 새로 만드는 것이 아닙니다.</div>`
        : `<div class="odR"><span>개수</span>${odSeg("count", [1, 2, 3, 4].map(k => [k, k + "개"]), n, O.busy ? "disabled" : "")}</div>`}
      <div class="hfC"><div><span>비용</span><b>${n > 1 ? `${cr(q.each)} × ${n} = ` : ""}<em>${cr(sum)}</em></b></div>
      ${q.balance != null ? `<div><span>남은 크레딧</span><b>${cr(Math.floor(q.balance))} → <em class="${poor ? "bad" : ""}">${poor ? "모자람" : cr(Math.floor(q.balance - sum))}</em></b></div>` : ""}</div>
      ${q.bad.length ? `<div class="note warnNote"><b>고쳐야 할 것이 ${q.bad.length}가지 남아 있습니다.</b> 이대로 만들면 크레딧만 쓰고 원하는 영상이 나오지 않을 수 있습니다.<ul>${q.bad.slice(0, 4).map(t => `<li>${esc(t)}</li>`).join("")}</ul></div>` : ""}
      <div class="note">요금제의 크레딧이 나갑니다. Higgsfield 웹사이트의 무제한 혜택은 여기에 적용되지 않습니다. 만드는 동안 창을 닫고 편집하셔도 됩니다.</div>
      ${O.busy ? `<div class="hfWait sm"><i class="spin"></i><b id="odSay">${esc(O.say)}</b></div>` : ""}</div>`);
  outBtns([["취소", back, "", O.busy === "start"], ...(q ? [[O.busy === "start" ? "요청하는 중…" : O.fin ? `${cr(sum)}으로 완성하기` : `${cr(sum)}으로 ${n}개 만들기`, () => odStart(n, sum), "primary", poor || !!O.busy]] : [])]);
}
async function odStart(n, sum) {
  const O = S.order; if (!O || O.busy) return;
  O.busy = "start"; O.say = "요청 보내는 중"; odRender();
  const r = await api.hf_start(n, sum); if (S.order !== O) return;
  O.busy = "";
  if (!r.ok) { toast(r.error, { err: true, long: true }); if (["none", "login", "workspace"].includes(r.code)) { O.view = "hf"; odHfLoad(); } else O.view = r.code === "bad" ? "gen" : ""; return odRender(); }
  O.view = ""; O.fin = null; O.v = r.order; O.step = 3; odRender();
  if (r.made) toast(`새 영상 ${r.made}개를 만들고 있습니다. 창을 닫고 편집하셔도 됩니다`); if (r.made < r.want) toast(`${r.want}개 가운데 ${r.made}개만 요청했습니다. ${r.why}`, { err: true, long: true });
}
// 연결 안내: 설치 → 로그인 → (작업 공간) — 창 안에서도, 프로젝트 칸의 '연결 설정'에서도 같은 그림
const HF_CMD = "npm install -g @higgsfield/cli";
function hfHtml(h) {
  if (!h) return `<div class="hfWait"><i class="spin"></i><b>연결 상태를 확인하는 중</b></div>`;
  const cli = h.st !== "none", inn = !["none", "login"].includes(h.st), done = h.st === "ok";
  const step = (n, ok, now, t, body) => `<div class="hfS ${ok ? "ok" : now ? "now" : ""}"><i>${ok ? "✓" : n}</i><div><b>${t}</b>${ok || !now ? "" : body}</div></div>`;
  return `<div class="hfL">
    ${step(1, cli || h.node, !cli && !h.node, "Node.js 설치", `<p>아래 단추로 열리는 곳에서 <b>Windows 설치 프로그램</b>을 받아, 모두 '다음'으로 설치합니다.</p><button data-hf="node">Node.js 받는 곳 열기</button>`)}
    ${step(2, cli, !cli && h.node, "Higgsfield CLI 설치", `<p>① 키보드의 <kbd>Windows</kbd> 키를 누르고 <b>cmd</b>를 친 뒤 <kbd>Enter</kbd>를 누르면 검은 창(명령 프롬프트)이 열립니다.<br>② 아래 줄을 복사해 붙여 넣고 <kbd>Enter</kbd>를 누릅니다.</p><div class="hfCmd"><code>${HF_CMD}</code><button class="small" data-hf="copy">복사</button></div><p>③ 글자가 멈추면 이 창에서 '다시 확인'을 누릅니다.</p>`)}
    ${step(3, inn, h.st === "login", "로그인", h.logging ? `<p>열린 브라우저에서 Higgsfield에 로그인하고 허용을 눌러 주세요. 끝나면 이 창이 저절로 바뀝니다.</p>` : `<p>브라우저가 열리면 평소처럼 로그인합니다. NFC는 비밀번호를 받지도 보지도 않습니다.</p><button class="primary" data-hf="login">브라우저에서 로그인</button>`)}
    ${h.st === "workspace" ? step(4, false, true, "쓸 작업 공간 고르기", `<p>크레딧을 쓸 곳을 고릅니다.</p>${h.spaces.map(w => `<button data-hfspace="${esc(w.id)}">${esc(w.name)}</button>`).join(" ") || "<p>작업 공간을 읽지 못했습니다. '다시 확인'을 눌러 주세요.</p>"}`) : ""}
    ${done ? `<div class="hfOk">연결되었습니다${h.credits != null ? ` · 남은 크레딧 ${Math.round(h.credits).toLocaleString("ko-KR")}` : ""}</div>${h.hist ? `<div class="hfHi">오래된 생성 기록 보기: 로그인됨 <button class="small" data-hf="hist">로그아웃</button></div>` : ""}` : ["net", "busy", "bad"].includes(h.st) ? `<div class="note warnNote">${esc(h.why)}</div>` : ""}</div>`;
}
function odHfDraw() {
  const O = S.order;
  $("mBody").innerHTML = `<h3>Higgsfield 연결 <span class="dim">NFC에서 바로 영상을 만들려면 처음 한 번만 하시면 됩니다</span></h3>${hfHtml(O.hf)}<div class="note">연결하지 않아도 '폴더에 모으기'로 웹사이트에서 만드실 수 있습니다.</div>`;
  const ok = O.hf && O.hf.st === "ok";
  const back = () => { const s = O.seek && ok; O.view = ""; O.seek = false; odRender(); if (s) odDo(() => api.order_seek()); };
  outBtns([["돌아가기", back], ["다시 확인", odHfLoad, "", !O.hf], ...(ok ? [O.seek ? ["원래 프롬프트 찾기 ›", back, "primary"] : ["영상 생성 계속 ›", () => (O.retry || odGen)(), "primary"]] : [])]);
}
async function hfLoad() { const r = await api.hf_state(); if (r.ok) S.hf = r.hf; return r.ok ? r.hf : { st: "bad", why: r.error, spaces: [], node: true }; }
async function odHfLoad() { const O = S.order; if (!O) return; O.hf = null; if (O.view === "hf") odRender(); const h = await hfLoad(); if (S.order === O) { O.hf = h; if (O.view === "hf") odRender(); } }
async function hfDialog() {
  const box = h => `<h3>Higgsfield 연결</h3><div id="hfBox">${hfHtml(h)}</div>`, paint = h => { const b = $("hfBox"); if (b) b.innerHTML = hfHtml(h); };
  const load = async () => { paint(null); paint(await hfLoad()); };
  const pr = ask(box(null), [["닫기", (b, done) => done(null)], ["다시 확인", () => load()]]);
  S.hfDlg = load; load(); await pr; S.hfDlg = null; renderInspector();
}
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-hf],[data-hfspace]"); if (!b) return;
  const show = h => { S.hf = h; if (S.order && S.order.view === "hf") { S.order.hf = h; odRender(); } else if ($("hfBox")) $("hfBox").innerHTML = hfHtml(h); };
  if (b.dataset.hfspace) { b.disabled = true; const r = await api.hf_space(b.dataset.hfspace); return r.ok ? show(r.hf) : toast(r.error, { err: true }); }
  const k = b.dataset.hf;
  if (k === "set") hfDialog(); else if (k === "node") api.open_link("node"); else if (k === "copy") toast(await copyText(HF_CMD) ? "복사했습니다. 명령 프롬프트에 붙여 넣으세요" : "복사하지 못했습니다. 글을 직접 골라 복사해 주세요");
  else if (k === "hist") { const r = await api.hist_out(); r.ok ? show({ ...(S.hf || {}), hist: r.hist }) : toast(r.error, { err: true }); }
  else if (k === "login") { const r = await api.hf_login(); r.ok ? show({ ...(S.hf || { spaces: [], node: true }), ...r.hf, st: "login", logging: true }) : toast(r.error, { err: true }); }
});
function onTakes(e) {                          // 만드는 일의 알림
  const O = S.order;
  if (e.busy) { if (O) O.say = e.busy; const t = $("odSay"); if (t) t.textContent = e.busy; return; }
  if (e.login) { if (O && O.view === "hf") odHfLoad(); else if (S.hfDlg) S.hfDlg(); if (e.text) toast(e.text, { err: true, long: true, buttons: [{ label: "다시 로그인", fn: () => S.modal ? null : hfDialog() }] }); return; }
  if (O && !O.busy) odReload();
  if (e.text) { if (O) toast(e.text, { err: e.err }); else toast(e.text, { err: e.err, buttons: e.open ? [{ label: "보기", fn: () => openOrder(e.open[0], e.open[1], { step: 3 }) }] : [] }); }
}
async function odReload() { const O = S.order, r = await api.order_view(); if (!r.ok || S.order !== O || O.busy) return; O.v = r.order; if (!O.view && O.step === 3) odRender(); odLooks(); }
async function odLooks() {                     // 완성된 영상마다 앞뒤 컷과 맞는지 하나씩 잰다
  const O = S.order; if (!O || O.looking) return; O.looking = true;
  O.noLook = O.noLook || new Set();
  for (;;) {
    if (S.order !== O) return;
    const t = O.v.takes.find(x => x.st === "done" && !x.look && !O.noLook.has(x.id)); if (!t || O.step !== 3) break;
    const r = await api.take_look(t.id); if (S.order !== O) return;
    if (!r.ok) { O.noLook.add(t.id); continue; }
    O.v = r.order; if (!O.view && !O.busy) odRender();
  }
  O.looking = false;
  const ok = O.v.takes.filter(x => x.st === "done"); if (O.step === 3 && !O.v.pick && ok.length === 1 && O.v.takes.length === 1 && !O.view && !O.busy) odPick(ok[0].id);
}
async function odPick(id) {
  const O = S.order; if (!O || O.busy || O.v.pick === id) return;
  const r = await odDo(() => api.take_pick(id), "pick"); if (!r || S.order !== O) return;
  odPlayLoad(id);
}
async function odPlayLoad(id) {
  const O = S.order; if (O.plays[id]) return odRender();
  O.plays[id] = { wait: true }; odRender();
  const r = await api.take_play(id); if (S.order !== O) return;
  if (r.ok) { const [h, d] = r.src.split(","), bin = atob(d), a = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i); O.plays[id] = { url: URL.createObjectURL(new Blob([a], { type: h.slice(5).split(";")[0] })), at: r.at, dur: r.dur, first: r.first }; }
  else O.plays[id] = { err: r.error };
  if (O.v.pick === id) odRender();
}
function odPlayer(old, going) {                // 다른 영상이 완성돼 창을 새로 그려도 보던 영상은 그대로 둔다
  const O = S.order, p = O.plays[O.v.pick], box = $("tkBox"); if (!box) return;
  if (!p) { if (O.v.pick) odPlayLoad(O.v.pick); return; }
  if (!p.url) return;
  let vd = old && old.dataset.id === O.v.pick ? old : null;
  if (!vd) { vd = document.createElement("video"); vd.id = "tkV"; vd.dataset.id = O.v.pick; vd.controls = true; vd.src = p.url; vd.disablePictureInPicture = true; vd.setAttribute("controlslist", "nodownload noplaybackrate"); going = true;
    vd.onerror = () => { const m = $("tkMsg"); if (m) m.hidden = false; }; vd.ontimeupdate = () => { const k = $("tkNow"); if (k && vd.duration) k.style.left = Math.min(100, vd.currentTime / vd.duration * 100) + "%"; }; }
  box.prepend(vd); if (vd !== old && O.v.takes.length > 4) box.scrollIntoView({ block: "nearest" }); if (going) vd.play().catch(() => {});
}
async function odGo(n) { const O = S.order; if (!O || O.busy) return; await odFlush(); O.step = n; odRender(); if (n === 3) odLooks(); }
// 이미지 번호가 아니라 '무엇인지'로 그림을 기억한다 (설정에 따라 번호가 바뀌므로)
function odPic(x) {
  const O = S.order, k = `${x.id}|${x.note || ""}|${O.v.cut}`, el = document.querySelector(`[data-odpic="${x.id}"]`); if (!el) return;
  const put = s => { const e = document.querySelector(`[data-odpic="${x.id}"]`); if (e && S.order === O) e.innerHTML = x.kind === "audio" ? `<span class="odSnd">♪ ${x.len ? x.len.toFixed(1) + "초" : "소리"}</span>` : s ? `<img src="${s}">` : x.empty ? "파일 없음" : x.type === "orig" ? "Higgsfield에<br>올라가 있음" : "그림을 열지 못했습니다"; };
  if (O.pics[k] !== undefined) return put(O.pics[k]);
  api.order_picture(x.id).then(r => { O.pics[k] = r.ok ? r.src : ""; put(O.pics[k]); });
}
// ── 애매한 이음새: 후보를 영상으로 보고 고르기 (중간본 57) ──
let askEl = null;
function askToast(pairs) {                     // 여러 곳이어도 알림은 하나
  if (askEl) askEl.remove();
  toast(`골라 주실 이음새가 ${pairs.length}곳 있습니다. 후보를 짧은 영상으로 이어 보고 더 자연스러운 쪽을 고르시면 됩니다.`, { sticky: true, tag: "ask", buttons: [{ label: "이어 보고 고르기", fn: () => openPick(pairs) }, { label: "나중에", fn: () => {} }] });
  askEl = document.querySelector('.toast[data-still="ask"]');
}
async function openPick(pairs) {
  if (S.modal || !pairs.length) return;
  if (askEl) { askEl.remove(); askEl = null; }
  const [left, right] = pairs[0], r = await api.seam_picks(left, right);
  if (!r.ok) { toast(r.error, { err: true }); return pairs.length > 1 ? openPick(pairs.slice(1)) : null; }
  if (S.playing) api.play(false).then(q => { if (q.ok) S.playing = q.playing; renderPlayhead(); });
  const v = r.picks, k = Math.max(0, v.items.findIndex(x => x.now));
  S.pick = { v, rest: pairs.slice(1), on: v.items[v.items.some(x => x.now) ? k : 0].vi, src: {}, slow: false, busy: false };
  S.modal = true; sendLayout(); $("modal").classList.add("wide", "pickm"); $("modal").hidden = false;
  pkRender();
  for (const x of v.items) { const P = S.pick, c = await api.seam_clip(left, right, x.vi); if (S.pick !== P) return; P.src[x.vi] = c.ok ? b64url(c.src) : ""; pkLoad(x); }
}
const b64url = src => { const [h, d] = src.split(","), bin = atob(d), a = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i); return URL.createObjectURL(new Blob([a], { type: h.slice(5).split(";")[0] })); };
function closePick() {
  const P = S.pick; if (!P) return;
  for (const u of Object.values(P.src)) if (u) URL.revokeObjectURL(u);
  S.pick = null; S.modal = false; $("modal").hidden = true; $("modal").classList.remove("wide", "pickm"); $("mBody").innerHTML = ""; sendLayout();
}
const pkNow = () => S.pick.v.items.find(x => x.vi === S.pick.on);
function pkRender() {
  const P = S.pick, v = P.v;
  $("mBody").innerHTML = `<h3>어느 쪽이 더 자연스러운가요? <span class="dim">${esc(v.names[0])} → ${esc(v.names[1])}</span></h3><div class="pkSay">${esc(v.say)}</div>
    <div class="pkBox" id="pkBox"><div class="pkWait">후보 영상을 여는 중…</div><b class="pkAbc" id="pkAbc"></b></div>
    <div class="pkBar"><div class="pkLine"><i id="pkCut"></i><u id="pkPos"></u></div><button class="mini" id="pkSlow">느리게 보기</button></div>
    <div class="pkList">${v.items.map(x => `<button data-pk="${x.vi}"><span class="l">${x.id}</span><span class="t"><b>${esc(x.name)}${x.rec ? '<em>추천</em>' : ""}${x.now ? '<em class="n">지금</em>' : ""}</b><i>${esc(x.where)}</i><i>${esc(x.note)}</i></span></button>`).join("")}</div>
    <div class="note">A·B·C 키로도 바뀝니다.${v.noting ? " 고르신 것은 다음에 더 잘 고르기 위해 이 PC에만 기록합니다 (파일 메뉴의 기록 관리에서 보고 끌 수 있습니다)." : ""}</div>`;
  for (const b of document.querySelectorAll("[data-pk]")) b.onclick = () => pkShow(+b.dataset.pk);
  $("pkSlow").onclick = () => { P.slow = !P.slow; pkSync(); };
  pkSync();
}
function pkLoad(x) {                            // 다 만들어 두고 보이는 것만 바꾼다 (바꿔도 같은 순간부터 이어 보이게)
  const P = S.pick, box = $("pkBox"); if (!box) return;
  if (!P.src[x.vi]) { if (P.on === x.vi) box.querySelector(".pkWait").textContent = "이 후보 영상을 열지 못했습니다"; return; }
  const d = document.createElement("video"); d.dataset.v = x.vi; d.src = P.src[x.vi]; d.loop = d.muted = d.playsInline = true; d.disablePictureInPicture = true;
  d.ontimeupdate = () => { if (S.pick === P && P.on === x.vi && d.duration) $("pkPos").style.left = d.currentTime / d.duration * 100 + "%"; };
  d.onloadedmetadata = () => { if (S.pick === P) pkSync(); };
  box.prepend(d); if (P.on === x.vi) box.querySelector(".pkWait").textContent = ""; pkSync();
}
function pkShow(vi) {
  const P = S.pick; if (!P || P.busy || P.on === vi) return;
  const was = P.v.items.find(x => x.vi === P.on), now = P.v.items.find(x => x.vi === vi), a = document.querySelector(`#pkBox video[data-v="${was.vi}"]`), b = document.querySelector(`#pkBox video[data-v="${vi}"]`);
  P.on = vi; if (a && b) b.currentTime = Math.max(0, Math.min((b.duration || 9) - .05, a.currentTime - was.at + now.at));
  pkSync();
}
function pkSync() {
  const P = S.pick; if (!P || !$("pkBox")) return; const x = pkNow();
  for (const d of document.querySelectorAll("#pkBox video")) { const on = +d.dataset.v === P.on; d.classList.toggle("on", on); d.playbackRate = P.slow ? .25 : 1; if (on) { d.play().catch(() => {}); if (d.duration) $("pkCut").style.left = x.at / d.duration * 100 + "%"; } else d.pause(); }
  for (const b of document.querySelectorAll("[data-pk]")) b.classList.toggle("on", +b.dataset.pk === P.on);
  $("pkAbc").textContent = x.id; $("pkSlow").classList.toggle("on", P.slow);
  const n = P.rest.length;
  outBtns([["나중에", closePick], ["지금 그대로 두기", () => pkDo(null), "", P.busy], [P.busy ? "바꾸는 중…" : x.now ? `${x.id} 그대로 쓰기${n ? " · 다음 자리" : ""}` : `${x.id}로 하기${n ? " · 다음 자리" : ""}`, () => pkDo(P.on), "primary", P.busy]]);
}
async function pkDo(vi) {
  const P = S.pick; if (!P || P.busy) return;
  P.busy = true; pkSync();
  const r = await api.seam_pick(P.v.left, P.v.right, vi); if (S.pick !== P) return;
  P.busy = false;
  if (!r.ok) { toast(r.error, { err: true }); return pkSync(); }
  const rest = P.rest, x = P.v.items.find(i => i.vi === vi); closePick(); apply(r); if (S.nfcSel) loadNfc();
  status(r.kept || !x ? "지금 그대로 둡니다" : `${x.name}(으)로 바꿉니다. 처리 화면이 다 되면 한 번에 바뀝니다`);
  if (rest.length) openPick(rest);
}
// ── 기록 관리 (중간본 58): 이음새 기록 · 이음새 화면 · 성공한 프롬프트를 한 창에서 보고 · 끄고 · 지우고 · 꺼낸다 ──
const RC_ST = { as: ["추천 그대로", "as"], change: ["바꿈", "change"], undo: ["되돌림", "undo"] };
const rcSize = n => n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`;
const rcTime = t => { const m = /^(\d{4})-?(\d\d)-?(\d\d)[- ](\d\d):?(\d\d)/.exec(t || ""); return m ? `${+m[2]}월 ${+m[3]}일 ${m[4]}:${m[5]}` : t || ""; };
async function openRec() {
  if (S.modal) return;
  const r = await api.notes_view(); if (!r.ok) return toast(r.error, { err: true });
  S.rec = { page: "home", v: r.notes, what: "", rows: [], st: "", n: 40, open: "", vids: [] };
  S.modal = true; sendLayout(); $("modal").classList.add("recm"); $("modal").hidden = false; rcRender();
}
function closeRec() { rcFree(); S.rec = null; S.modal = false; $("modal").hidden = true; $("modal").classList.remove("recm"); $("mBody").innerHTML = ""; sendLayout(); }
function rcFree() { if (S.rec) { for (const v of S.rec.vids) if (v.url) URL.revokeObjectURL(v.url); S.rec.vids = []; } }
async function rcGo(page, what, more = {}) {
  const R = S.rec; rcFree(); let rows = R.rows, text = "";
  if (page === "list" && !more.keep) { const r = await api.notes_list(what); if (S.rec !== R) return; if (!r.ok) return toast(r.error, { err: true }); rows = r.rows; Object.assign(R, { st: "", n: 40, open: "" }); }
  if (page === "pack") { const r = await api.notes_text(what); if (S.rec !== R) return; if (!r.ok) return toast(r.error, { err: true }); text = r.text; }
  Object.assign(R, { page, what, rows, text, full: false }, more); rcRender(); $("mBody").scrollTop = 0;
}
const rcHomeHtml = v => {
  const sw = (k, t) => `<button class="rcSw" role="switch" aria-checked="${v[k].on}" data-rcsw="${k}" aria-label="${t}" title="${v[k].on ? "끄면 앞으로는 기록하지 않습니다. 쌓인 것은 그대로 둡니다" : "켜면 다시 기록합니다"}"></button>`;
  const bt = (k, n) => `<div class="rcB"><button class="small" data-rcgo="list|${k}" ${n ? "" : "disabled"}>기록 보기</button><button class="small" data-rcgo="pack|${k}" ${n ? "" : "disabled"}>파일로 꺼내기</button><button class="small" data-rcgo="del|${k}" ${n ? "" : "disabled"}>지우기</button></div>`;
  const s = v.seam, pc = k => s.n ? s[k] / s.n * 100 : 0;
  return `<h3>기록 관리</h3>
    <div class="rcS"><div class="rcH"><b>이음새 기록</b>${sw("seam", "이음새 기록")}</div>
      <div class="rcN">${s.n}곳 <span>${rcSize(s.size)}</span></div>
      ${s.n ? `<div class="rcBar">${["as", "change", "undo"].map(k => `<i class="${k}" style="width:${pc(k)}%"></i>`).join("")}</div><div class="rcL">${["as", "change", "undo"].map(k => `<span class="${k}">${RC_ST[k][0]} ${s[k]}</span>`).join("")}</div>` : '<div class="note">영상을 내보내거나 이음새 방법을 바꾸면 여기에 쌓입니다.</div>'}
      ${bt("seam", s.n)}</div>
    <div class="rcS"><div class="rcH"><b>이음새 화면도 함께 보관</b>${sw("clips", "이음새 화면 보관")}</div>
      <div class="rcN">${v.clips.n}곳 <span>${rcSize(v.clips.size)}</span></div>
      <div class="note">고르거나 바꾸거나 되돌리신 자리의 짧은 영상입니다. ${v.clips.max}곳까지 두고 오래된 것부터 지웁니다.</div>
      <div class="rcB"><button class="small" data-rcgo="del|clips" ${v.clips.n ? "" : "disabled"}>화면만 지우기</button></div></div>
    <div class="rcS"><div class="rcH"><b>성공한 프롬프트</b>${sw("prompt", "성공한 프롬프트 기록")}</div>
      <div class="rcN">${v.prompt.n}개 <span>${rcSize(v.prompt.size)}</span></div>${v.prompt.tries ? `<div class="note">넣지 않았거나 거부된 영상의 프롬프트 ${v.prompt.tries}개도 함께 보관합니다. 파일로 꺼내기에는 들어가지 않고, 모두 지우면 함께 지워집니다.</div>` : ""}${bt("prompt", v.prompt.n)}${!v.prompt.n && v.prompt.tries ? `<div class="rcB"><button class="small" data-rcgo="del|prompt">모두 지우기</button></div>` : ""}</div>
    <div class="note">모두 이 PC에만 있습니다. 밖으로 보내지 않습니다.</div>`;
};
function rcListHtml(R) {
  if (R.what === "prompt") return `<h3>성공한 프롬프트 <span class="dim">${R.rows.length}개</span></h3><div class="rcList">${R.rows.slice(0, R.n).map(x => `<div class="rcI"><div class="rcH"><b>${rcTime(x.t)}</b><span class="dim">${x.kind === "link" ? "두 컷 사이 연결 컷" : "다시 만든 컷"}</span></div>
      <div class="rcT">${esc(x.model)} · ${x.sec}초 · ${esc(x.res)}</div><div class="rcP${R.open === x.key ? " on" : ""}">${esc(x.text)}</div>
      <div class="rcB"><button class="small" data-rcopen="${esc(x.key)}">${R.open === x.key ? "접기" : "모두 보기"}</button><button class="small" data-rcdel="${esc(x.key)}">이 기록 지우기</button></div></div>`).join("") || '<div class="note">남은 기록이 없습니다.</div>'}</div>`;
  const all = R.rows, xs = all.filter(x => !R.st || x.st === R.st);
  return `<h3>이음새 기록 <span class="dim">${all.length}곳</span></h3>
    <div class="rcF">${[["", "모두", all.length], ...Object.entries(RC_ST).map(([k, [t]]) => [k, t, all.filter(x => x.st === k).length])].map(([k, t, n]) => `<button class="small" aria-pressed="${R.st === k}" data-rcst="${k}">${t} ${n}</button>`).join("")}</div>
    <div class="rcList">${xs.slice(0, R.n).map(x => `<div class="rcI"><div class="rcH"><b>${rcTime(x.t)}</b><span class="rcSt ${x.st}">${RC_ST[x.st][0]}</span></div>
      <div class="rcT dim">${esc(x.names[0])} → ${esc(x.names[1])}</div><div class="rcT">${rcSay(x)}</div>
      ${R.open === x.key ? `<div class="rcV">${R.vids.map(v => `<div>${v.url ? `<video src="${v.url}" autoplay loop muted playsinline disablepictureinpicture></video>` : '<div class="note">열지 못했습니다</div>'}<span>${esc(v.name)}${v.rec ? '<em>추천</em>' : ""}${v.now ? '<em class="n">쓴 것</em>' : ""}</span></div>`).join("") || '<div class="note">여는 중…</div>'}</div>` : ""}
      <div class="rcB">${x.clips ? `<button class="small" data-rcclip="${x.key}">${R.open === x.key ? "화면 접기" : "화면 보기"}</button>` : ""}<button class="small" data-rcdel="${x.key}">이 기록 지우기</button></div></div>`).join("") || '<div class="note">여기에 해당하는 이음새가 없습니다.</div>'}</div>
    ${xs.length > R.n ? `<button class="small" data-rcmore="1">더 보기 (${xs.length - R.n}곳 남음)</button>` : ""}`;
}
function rcSay(x) {
  const feel = x.feel ? ` · ${x.feel === "good" ? "자연스럽다고 하심" : "어색하다고 하심"}` : "";
  if (x.st === "undo") return `추천: ${esc(x.rec || "없음")} → 연결을 되돌림` + feel;
  if (x.st === "as") return esc(x.now) + feel;
  if (x.hand) return `추천: ${esc(x.rec || "없음")} → 자르는 자리를 직접 옮김` + feel;
  return `추천: ${esc(x.rec || "없음")} → 쓴 것: ${esc(x.now || "직접 고친 값")}${x.same ? " (자르는 자리가 다름)" : ""}` + feel;
}
const RC_IN = { seam: ["이음새마다 잰 숫자 · 추천한 방법과 쓴 방법 · 장면 성격(움직임·밝기·말소리 여부) · 컷 연결 판 번호 · 기록 묶음을 구별하는 무작위 번호", "파일 이름 · 폴더 위치 · 화면 · 소리 · 대사 · 날짜"],
  prompt: ["프롬프트 글 · 직접 적으신 설명과 답 · 모델과 길이 · 첨부의 종류와 이름표 · 넣은 날짜", "영상과 첨부의 파일 이름 · 폴더 위치 · 화면 · 소리"] };
function rcRender() {
  const R = S.rec; if (!R) return; const n = R.what && R.v[R.what] ? R.v[R.what].n : 0, unit = R.what === "prompt" ? "개" : "곳";
  if (R.page === "home") { $("mBody").innerHTML = rcHomeHtml(R.v); outBtns([["닫기", closeRec]]); }
  else if (R.page === "list") { $("mBody").innerHTML = rcListHtml(R); outBtns([["뒤로", () => rcGo("home", "")]]); }
  else if (R.page === "pack") {
    $("mBody").innerHTML = `<h3>파일로 꺼내기 <span class="dim">${R.what === "prompt" ? "성공한 프롬프트" : "이음새 기록"}</span></h3>
      <div class="rcS"><b class="rcIn">들어가는 것</b><p>${RC_IN[R.what][0]}</p></div><div class="rcS"><b class="rcOut">빠지는 것</b><p>${RC_IN[R.what][1]}</p></div>
      ${R.what === "prompt" ? '<div class="note">프롬프트에는 작품 내용이 담겨 있습니다. 다른 분께 드리기 전에 내용을 한 번 확인해 주세요.</div>' : ""}
      <button class="small" id="rcFull">${R.full ? "접기" : "내용 그대로 보기"}</button>${R.full ? `<pre class="rcPre" tabindex="0">${esc(R.text)}</pre>` : ""}`;
    $("rcFull").onclick = () => { R.full = !R.full; rcRender(); };
    outBtns([["뒤로", () => rcGo("home", "")], [`${n}${unit} 꺼내기`, async () => { const r = await api.notes_save(R.what); if (S.rec !== R || r.cancel) return; if (!r.ok) return toast(r.error, { err: true }); rcGo("home", ""); toast(`${r.n}${unit}의 기록을 파일로 저장했습니다`, { buttons: [{ label: "폴더 열기", fn: () => api.reveal_path(r.path) }] }); }, "primary"]]);
  } else {
    const t = { seam: ["이음새 기록을 모두 지울까요?", `${n}곳의 기록과 함께 보관한 화면이 모두 없어집니다.`], clips: ["이음새 화면만 지울까요?", `${n}곳의 짧은 영상이 없어집니다. 숫자 기록은 그대로 둡니다.`], prompt: ["성공한 프롬프트를 모두 지울까요?", `${n}개의 프롬프트 기록이 없어집니다. 타임라인의 컷은 그대로입니다.`] }[R.what];
    $("mBody").innerHTML = `<h3>${t[0]}</h3><p class="rcAsk">${t[1]} 되돌릴 수 없습니다.</p>`;
    outBtns([["그만두기", () => rcGo("home", "")], ["지우기", async () => { const r = await api.notes_delete(R.what); if (S.rec !== R) return; if (!r.ok) return toast(r.error, { err: true }); R.v = r.notes; rcGo("home", ""); }, "primary"]]);
  }
  const q = (sel, f) => { for (const b of $("mBody").querySelectorAll(sel)) b.onclick = () => f(b); };
  q("[data-rcgo]", b => rcGo(...b.dataset.rcgo.split("|")));
  q("[data-rcsw]", async b => { const k = b.dataset.rcsw, r = await api.notes_set(k, !R.v[k].on); if (S.rec !== R) return; if (!r.ok) return toast(r.error, { err: true }); R.v = r.notes; rcRender(); const x = document.querySelector(`[data-rcsw="${k}"]`); if (x) x.focus(); });
  q("[data-rcst]", b => { rcFree(); R.open = ""; R.st = b.dataset.rcst; R.n = 40; rcRender(); });
  q("[data-rcmore]", () => { R.n += 40; rcRender(); });
  q("[data-rcopen]", b => { R.open = R.open === b.dataset.rcopen ? "" : b.dataset.rcopen; rcRender(); });
  q("[data-rcclip]", async b => {
    const k = b.dataset.rcclip; rcFree(); if (R.open === k) { R.open = ""; return rcRender(); }
    R.open = k; rcRender(); const r = await api.notes_clips(k); if (S.rec !== R || R.open !== k) return;
    if (!r.ok) { R.open = ""; rcRender(); return toast(r.error, { err: true }); }
    R.vids = r.clips.map(c => ({ ...c, src: "", url: b64url(c.src) })); rcRender();
  });
  q("[data-rcdel]", async b => {                // 한 건은 두 번 눌러 지운다
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "정말 지우기"; b.classList.add("rcSure"); return; }
    const k = b.dataset.rcdel, r = await api.notes_delete(R.what, k); if (S.rec !== R) return; if (!r.ok) return toast(r.error, { err: true });
    if (R.open === k) { rcFree(); R.open = ""; } R.v = r.notes; R.rows = R.rows.filter(x => x.key !== k); rcRender();
  });
}
// ── 프롬프트 사전 (중간본 59): 켜고 끄기 · 읽을 곳 · 사전 팩 넣기와 만들기 ──
async function openDict(back, src) {                // back: 연결 컷 생성 창에서 열었으면 닫을 때 그 창으로 돌아간다
  if (S.modal && !back) return;
  if (back) await odFlush();
  if (back) { S.order.view = "dict"; $("modal").classList.remove("order"); }
  S.dic = { v: null, back, busy: "", scope: "full", ver: "", add: src !== undefined, les: { good: false, word: "", what: "", how: "", src: src || "" } }; S.modal = true; sendLayout(); $("modal").classList.add("recm"); $("modal").hidden = false;
  $("mBody").innerHTML = '<h3>프롬프트 사전</h3><div class="note">사전을 여는 중…</div>'; outBtns([["닫기", closeDict]]);
  const D = S.dic, r = await api.dict_view(); if (S.dic !== D) return; if (!r.ok) { toast(r.error, { err: true }); return closeDict(); }
  D.v = r.dict; D.ver = r.dict.today || ""; dicRender(); if (D.add) { const el = $("lsWord"); if (el) { el.scrollIntoView({ block: "center" }); el.focus(); } }
}
async function closeDict() {
  const back = S.dic && S.dic.back; S.dic = null; $("modal").classList.remove("recm");
  if (back && S.order) { $("modal").classList.add("order"); S.order.view = ""; return odReload().then(() => odRender()); }
  S.modal = false; $("modal").hidden = true; $("mBody").innerHTML = ""; sendLayout();
}
async function dicDo(busy, call, done) {
  const D = S.dic; if (!D || D.busy) return; D.busy = busy; dicRender();
  const r = await call(); if (S.dic !== D) return; D.busy = "";
  if (!r.ok) toast(r.error, { err: true }); else if (!r.cancel) { D.v = r.dict; if (done) done(r); } dicRender();
}
function dicLessons(D, dis) {                  // 내 교훈 (중간본 59-2): 사전 원본은 그대로 두고 따로 적는다
  const v = D.v, L = D.les, inp = (k, t, ph, n) => `<label>${t}<input type="text" id="ls${k[0].toUpperCase() + k.slice(1)}" data-ls="${k}" value="${esc(L[k])}" maxlength="${n}" placeholder="${esc(ph)}" ${dis}></label>`;
  return `<div class="rcS"><div class="rcH"><b>내 교훈 <span class="dim">${v.lessons.length}개</span></b>${D.add ? "" : `<button class="small" id="lsOpen" ${dis}>교훈 적기</button>`}</div>
    ${D.add ? `<div class="lsF"><div class="rcF dicF"><button class="small" data-lsgood="0" aria-pressed="${!L.good}" ${dis}>피할 것</button><button class="small" data-lsgood="1" aria-pressed="${L.good}" ${dis}>잘 된 것</button></div>
      ${inp("word", "어떤 말이나 상황", L.good ? "예: 피가 뺨을 따라 흐름" : "예: rises fast, 빠른 상승", 80)}${inp("what", "무슨 일이 있었나", L.good ? "예: 세 번 모두 자연스럽게 나옴" : "예: 카메라가 오르지 않고 화면만 넓어짐", 200)}
      ${inp("how", L.good ? "쓴 문장" : "대신 쓸 방법", L.good ? "예: a thin line of blood runs down his left cheek" : "예: 몇 초에 화면에 무엇이 보이는지로 쓰기", 240)}${inp("src", "어느 컷에서", "예: scene10 컷2-1", 60)}
      <div class="rcB"><button class="small" id="lsAdd" ${dis}>${D.busy === "les" ? "저장하는 중…" : "교훈 더하기"}</button><button class="small" id="lsNo" ${dis}>취소</button></div></div>` : ""}
    ${v.cands.length ? `<div class="lsC"><div class="rcH"><b>교훈 후보 <span class="dim">${v.cands.length}개</span></b>${v.cands.length > 1 ? `<button class="small" data-lsall="1" ${dis}>모두 추가</button><button class="small" data-lsall="0" ${dis}>모두 버리기</button>` : ""}</div><div class="lsCs">${v.cands.map(x => D.edit === x.id ? `<div class="lsF">${[["word", "어떤 말이나 상황", 120], ["what", "무슨 일이 있었나", 260], ["how", "대신 쓸 방법", 420]].map(([k, t, n]) => `<label>${t}<input type="text" data-lsed="${k}" value="${esc(D.ed[k])}" maxlength="${n}" ${dis}></label>`).join("")}<div class="rcB"><button class="small" data-lsyes="${x.id}" ${dis}>추가</button><button class="small" data-lsedit="" ${dis}>취소</button></div></div>`
      : `<div class="lsI cand"><div><u>${esc(x.word)}</u> ${esc(x.what)}${x.how ? ` → ${esc(x.how)}` : ""} <em>${x.st === "file" ? esc(x.cuts[0]) : `${x.n}번 되풀이됨${x.ok ? ` · 고친 뒤 성공 ${x.ok}번` : ""}${x.cuts.length ? " · " + esc(x.cuts.slice(0, 3).join(", ")) : ""}`}</em></div><div class="lsB"><button class="mini" data-lsyes="${x.id}" ${dis}>추가</button><button class="mini" data-lsedit="${x.id}" ${dis}>고쳐서</button><button class="mini" data-lsno="${x.id}" ${dis}>버리기</button></div></div>`).join("")}</div></div>` : ""}
    ${v.lessons.map(x => `<div class="lsI"><b class="${x.good ? "ok" : "no"}">${x.good ? "잘 됨" : "피함"}</b><div><u>${esc(x.word)}</u> ${esc(x.what)}${x.how ? ` → ${esc(x.how)}` : ""}${x.src ? ` <em>${esc(x.src)}</em>` : ""}${v.doubts[x.key] ? `<span class="lsD">더하신 뒤에도 같은 일이 ${v.doubts[x.key]}번 더 있었습니다. 빼거나 고치시는 것이 나을 수 있습니다.</span>` : ""}</div><button class="mini" data-lsdrop="${x.key}" title="이 교훈을 파일에서 지웁니다" ${dis}>✕</button></div>`).join("")}
    <div class="dicT">적으신 교훈은 다음 프롬프트부터 사전보다 먼저 따르고, 검사에도 쓰입니다. 사전 원본은 바꾸지 않고 <span title="${esc(v.lesson_at)}">NFC_교훈.txt</span>에만 더합니다. 새 영상에서 고르신 이유가 같은 일로 ${v.need}번 되풀이되면 여기에 후보로 올라오고, 추가하신 것만 씁니다.</div>
    ${v.old ? `<div class="rcB"><button class="small" id="lsBring" title="사전 폴더 옆 '실패사례' 폴더의 교훈_모음.txt를 읽어 후보로 보여 드립니다. 원본은 바꾸지 않습니다" ${dis}>${D.busy === "bring" ? "읽는 중…" : "정리해 두신 교훈 가져오기"}</button></div>` : ""}</div>`;
}
function dicRender() {
  const D = S.dic, v = D.v, b = D.busy, dis = b ? "disabled" : "", pk = v.packs[0], n = x => Number(x).toLocaleString();
  const now = v.on && !v.why ? `<div class="rcN">${n(v.count)}개 항목 <span>${v.src === "folder" ? "txt 폴더에서 바로 읽음" : `사전 팩 ${esc(v.version)}`}</span></div>${v.fell ? `<div class="note">${esc(v.fell)}</div>` : ""}` : `<div class="note">${esc(v.why || "")}</div>`;
  const pack = pk ? `<div class="rcN">${esc(pk.version || pk.name)} <span>${n(pk.count)}개 항목${pk.made ? " · " + esc(pk.made) : ""}${pk.scope === "short" ? " · 요점만" : ""}</span></div>` : '<div class="note">넣은 사전 팩이 없습니다.</div>';
  $("mBody").innerHTML = `<h3>프롬프트 사전</h3>
    <div class="rcS"><div class="rcH"><b>프롬프트를 쓸 때 사전 참고</b><button class="rcSw" role="switch" id="dicSw" aria-checked="${v.on}" aria-label="사전 참고" ${dis}></button></div>${now}
      <div class="dicT">이 PC에서 찾고, 이번 컷에 맞는 항목 몇 개만 AI에게 보냅니다.</div></div>
    ${dicLessons(D, dis)}
    ${v.owner ? `<div class="rcS"><div class="rcH"><b>읽을 곳</b></div><div class="rcF dicF"><button class="small" data-dicsrc="folder" aria-pressed="${v.src === "folder"}" ${dis}>txt 폴더</button><button class="small" data-dicsrc="pack" aria-pressed="${v.src === "pack"}" ${dis}>사전 팩</button></div>
      ${v.src === "folder" ? `<div class="rcT dim">${esc(v.folder || "고른 폴더가 없습니다")}</div><div class="rcB"><button class="small" id="dicFolder" ${dis}>${b === "folder" ? "읽는 중…" : "폴더 고르기…"}</button></div>` : '<div class="dicT">다른 사용자와 같은 상태로 시험할 때 씁니다.</div>'}</div>` : ""}
    <div class="rcS"><div class="rcH"><b>사전 팩</b></div>${pack}<div class="rcB"><button class="small" id="dicPack" ${dis}>${b === "pack" ? "확인하는 중…" : pk ? "새 팩으로 바꾸기…" : "사전 팩 넣기…"}</button></div>
      <div class="dicT">받으신 .nfcdict 파일을 창에 끌어다 놓으셔도 됩니다.</div></div>
    ${v.owner ? `<div class="rcS"><div class="rcH"><b>배포할 팩 만들기</b></div><div class="dicM"><label>담을 범위<select id="dicScope" ${dis}>${v.scopes.map(([k, t]) => `<option value="${k}" ${D.scope === k ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label><label>판 이름<input type="text" id="dicVer" value="${esc(D.ver)}" maxlength="40" ${dis}></label></div>
      <div class="rcB"><button class="small" id="dicMake" ${v.folder && !b ? "" : "disabled"}>${b === "make" ? "만드는 중…" : "팩 만들기…"}</button></div>
      <div class="dicT">암호를 걸어 파일 하나로 만듭니다. 여는 열쇠는 이 PC의 자료 폴더에만 있습니다${v.key ? "" : " (처음 만들 때 생깁니다)"}. 다른 사용자용 프로그램을 만들 때 필요하니 지우지 마세요.</div></div>` : ""}`;
  outBtns([[D.back ? "돌아가기" : "닫기", closeDict]]);
  const L = D.les, act = (id, f) => { if ($(id)) $(id).onclick = f; };
  act("lsOpen", () => { D.add = true; dicRender(); $("lsWord").focus(); }); act("lsNo", () => { D.add = false; Object.assign(L, { word: "", what: "", how: "" }); dicRender(); });
  act("lsAdd", () => dicDo("les", () => api.lesson_add(L.word, L.what, L.how, L.src, L.good), () => { D.add = false; Object.assign(L, { word: "", what: "", how: "" }); status("교훈을 더했습니다. 다음 프롬프트부터 씁니다"); }));
  const each = (k, f) => { for (const x of $("mBody").querySelectorAll(`[data-${k}]`)) f(x, x.dataset[k]); };
  act("lsBring", () => dicDo("bring", () => api.lesson_bring(), r => toast(r.n ? `교훈 ${r.n}개를 후보로 가져왔습니다${r.skip ? ` (진행 방식·해결 못 한 것·이미 있는 것 ${r.skip}개는 뺐습니다)` : ""}` : "새로 가져올 교훈이 없습니다")));
  each("lsyes", (x, id) => { x.onclick = () => { const e = D.edit === id ? D.ed : {}; dicDo("les", () => api.lesson_cand(id, true, e.word, e.what, e.how), () => { D.edit = ""; status("교훈을 더했습니다. 다음 프롬프트부터 씁니다"); }); }; });
  each("lsno", (x, id) => { x.onclick = () => dicDo("les", () => api.lesson_cand(id, false)); });
  each("lsedit", (x, id) => { x.onclick = () => { D.edit = id; const c = v.cands.find(q => q.id === id); D.ed = c ? { word: c.word, what: c.what, how: c.how } : {}; dicRender(); }; });
  each("lsed", (x, k) => { x.oninput = () => { D.ed[k] = x.value; }; });
  each("lsall", (x, k) => { x.onclick = () => dicDo("les", () => api.lesson_all(k === "1"), r => toast(k === "1" ? `교훈 ${r.n}개를 더했습니다` : `후보 ${r.n}개를 버렸습니다`)); });
  for (const x of $("mBody").querySelectorAll("[data-ls]")) x.oninput = () => { L[x.dataset.ls] = x.value; };
  for (const x of $("mBody").querySelectorAll("[data-lsgood]")) x.onclick = () => { L.good = x.dataset.lsgood === "1"; dicRender(); };
  for (const x of $("mBody").querySelectorAll("[data-lsdrop]")) x.onclick = () => dicDo("les", () => api.lesson_drop(x.dataset.lsdrop));
  $("dicSw").onclick = () => dicDo("set", () => api.dict_set(!v.on));
  for (const x of $("mBody").querySelectorAll("[data-dicsrc]")) x.onclick = () => x.dataset.dicsrc !== v.src && dicDo("set", () => api.dict_set(null, x.dataset.dicsrc));
  if ($("dicFolder")) $("dicFolder").onclick = () => dicDo("folder", () => api.dict_folder(), r => status(`사전을 읽었습니다 (${n(r.dict.count)}개 항목)`));
  $("dicPack").onclick = () => dicDo("pack", () => api.dict_install(), r => status(`사전 팩 ${r.version}을 넣었습니다 (${n(r.count)}개 항목)`));
  if ($("dicMake")) {
    $("dicScope").onchange = e => { D.scope = e.target.value; }; $("dicVer").oninput = e => { D.ver = e.target.value; };
    $("dicMake").onclick = () => dicDo("make", () => api.dict_make(D.ver, D.scope), r => toast(`사전 팩을 만들었습니다 (${n(r.count)}개 항목 · ${rcSize(r.size)})`, { buttons: [{ label: "폴더 열기", fn: () => api.reveal_path(r.path) }] }));
  }
}
// ── 만들기 전에 확인할 것 (중간본 56) ──
async function odJoined() {                    // 두 컷이 이미 이어져 있는지는 창이 열린 뒤에 잰다
  const O = S.order, r = await api.order_look(); if (S.order !== O || !r.ok) return;
  O.v.pre = r.order.pre; const el = $("odPre"); if (el && !O.view) el.innerHTML = odPre(O.v);
}
function odPre(v) {                            // 프로그램이 직접 잰 것: 대사가 잘림 · 이미 이어진 컷
  return v.pre.map(x => `<div class="odX ${x.lv}"><div class="q"><i>${x.lv === "bad" ? "!" : "?"}</i><div><b>${esc(x.say)}</b><p>${esc(x.bad)}</p></div></div><div class="a">${x.opts.map(([k, t], i) => `<button class="${i ? "" : "best"}" data-odpre="${x.id}" data-act="${k}">${esc(t)}</button>`).join("")}</div></div>`).join("");
}
const odFar = v => v.apart && !v.apart.pick;
function odApart(v) {                          // 두 화면이 한 컷으로 이어지기 무리일 때 (중간본 59-2). 단추는 모두 실제로 바뀌는 것만
  const a = v.apart, b = S.order.busy; if (!a) return "";
  const one = (k, t, tip) => `<button data-odfar="${k}" class="${a.pick === k ? "on" : ""}" aria-pressed="${a.pick === k}" ${b ? "disabled" : ""} title="${esc(tip)}">${a.pick === k ? "✓ " : ""}${t}</button>`;
  const say = { shot: "끝 화면을 첨부하지 않습니다. 새 영상이 끝나면 뒤 컷으로 장면이 바뀝니다.", sec: `새 영상을 ${S.order.v.sec}초로 만듭니다. 시작과 끝 화면은 그대로 씁니다.`, ok: "두 화면과 길이를 그대로 씁니다. 중간이 빠르게 지나가거나 모양이 변할 수 있습니다." }[a.pick];
  return `<div class="odDn"><b>이 두 화면은 ${a.now}초 한 컷으로 잇기 무리일 수 있습니다</b><p>${esc(a.why)}</p><div class="odB">
    ${a.shot ? one("shot", "끝 화면 없이 만들기", "① 첨부와 설정의 '뒤 컷과'를 '다른 장면'으로 바꿉니다") : ""}${a.sec ? one("sec", `길이를 ${a.sec}초로`, "생성 길이를 늘립니다. 비용도 늘어납니다") : ""}${one("ok", "그대로 만들기", "두 화면과 길이를 그대로 씁니다")}</div>
    <p class="pk">${say ? `${say} 다른 것을 누르면 바뀝니다.` : "하나를 골라 주세요. 고른 뒤에도 바꾸실 수 있습니다."}</p></div>`;
}
const odScanOpen = v => (v.scan.length || v.apart) && (S.order.reopenScan || !v.text || v.check.some(c => c.again));      // 다 쓰고 나면 접어서 프롬프트가 바로 보이게
function odScan(v) {                           // AI가 두 화면을 견주어 찾은 것과 해결 방법
  if (!v.scan.length && !v.apart) return v.looked ? '<div class="odOk"><i>✓</i>앞 컷의 끝과 뒤 컷의 처음을 견주었고, 문제가 될 차이는 찾지 못했습니다.</div>' : "";
  if (!odScanOpen(v)) return `<div class="odXd"><div class="ofh"><b>만들기 전에 정한 것</b><span>프롬프트에 들어갔습니다</span><button class="mini" id="odRescan">바꾸기</button></div>${v.apart ? `<div><b>두 화면 잇기</b>${{ shot: "끝 화면 없이 만들기", sec: `길이를 ${v.sec}초로`, ok: "그대로 만들기" }[v.apart.pick] || ""}</div>` : ""}${v.scan.map(x => { const own = x.pick === "own", f = own ? null : x.fixes[x.pick]; return `<div><b>${esc(x.name)}</b>${esc(f ? f.do : own && x.own ? x.own : "그대로 두기")}</div>`; }).join("")}</div>`;
  const b = S.order.busy, at = x => v.items.find(q => q.id === x), pic = [[at("prev") || at("prevlast") ? "앞 컷의 끝" : "지금 컷의 처음", at("prev") || at("prevlast") || at("first")], ["뒤 컷의 처음", at("nextfirst")]].filter(p => p[1]), off = (v.apart || {}).off || [], total = v.scan.length + off.length + (v.apart ? 1 : 0);
  return `<div class="odXs"><div class="ofh"><b>만들기 전에 확인할 것 ${total}가지</b><span>고르신 방법은 프롬프트에 문장으로 들어갑니다. 첨부 화면 자체는 바뀌지 않습니다</span></div>
    <div class="odX2">${pic.map(([t, x]) => `<div><div class="ofi" data-odpic="${x.id}">화면 준비 중…</div><span>${t}</span></div>`).join("")}${(v.apart || {}).pick === "shot" ? '<div><div class="ofi">첨부하지 않음</div><span>뒤 컷의 처음</span></div>' : ""}</div>
    ${odApart(v)}${off.map(t => `<div class="odX off"><div class="q"><i>–</i><div><b>${esc(t)}</b><p>끝 화면을 쓰지 않아 해당하지 않습니다.</p></div></div></div>`).join("")}
    ${v.scan.map((x, i) => { const f = x.pick === "own" ? null : x.fixes[x.pick], opt = (k, t, tip) => `<button class="${String(x.pick) === String(k) ? "on" : ""}" data-odfix="${i}" data-k="${k}" title="${esc(tip || "")}" ${b ? "disabled" : ""}>${esc(t)}</button>`;
      return `<div class="odX warn"><div class="q"><i>!</i><div><b>${esc(x.say)}</b><p>${esc(x.bad)}${x.fixes.length ? "" : " 프롬프트만으로 풀 방법을 찾지 못했습니다."}</p></div></div><div class="a">${x.fixes.map((q, k) => opt(k, q.label, q.do)).join("")}${opt("own", "직접 적기")}${opt(-1, "그대로 두기")}</div>
        ${x.pick === "own" ? `<input data-odown="${i}" value="${esc(x.own)}" maxlength="300" placeholder="예: 마이크는 처음부터 화면에 없다">` : f ? `<div class="r">→ ${esc(f.do)}</div>` : ""}</div>`; }).join("")}
    <button class="primary" id="odWrite" ${b || !v.ai.on || odFar(v) ? "disabled" : ""}>${b === "ai" ? `<i class="spin"></i> <span id="odSay">${esc(S.order.say)}</span>…` : `${v.text ? "고른 대로 다시 쓰기" : "고른 대로 프롬프트 쓰기"}${v.ai.on ? ` (약 ${usd(v.ai.usd)})` : ""}`}</button></div>`;
}
async function odAiWrite(go) {                   // 견주기 → (찾은 것이 있으면 멈춰서 고르게) → 쓰기 → 다시 읽기
  const O = S.order; if (!O || O.busy) return; O.made = null;
  if (O.v.pre.some(x => x.lv === "bad")) return toast("먼저 맨 위의 '잘려 나가는 자리'를 정해 주세요. 그에 따라 시작과 끝 화면이 달라집니다", { err: true, long: true });
  await odFlush(); if (S.order !== O) return;
  if (O.v.idle && go !== true) { O.ask = true; odRender(); const el = document.querySelector("#mBody .odScroll"); if (el) el.scrollTop = 0; return; }      // 무엇을 고칠지 모르면 쓰기 전에 묻는다 (중간본 60-2)
  let spent = 0;
  if (O.v.ai.scan) {
    O.say = "두 컷을 견주는 중"; const r = await odDo(() => api.order_scan(), "ai"); if (!r || S.order !== O) return; spent = r.usd;
    if (O.v.scan.length || O.v.apart) { const el = document.querySelector("#mBody .odScroll"); if (el) el.scrollTop = 0; return status(`두 컷에서 확인할 것 ${O.v.scan.length + (O.v.apart ? 1 : 0)}가지를 찾았습니다 (약 ${usd(spent)})`); }
  }
  O.say = "프롬프트를 쓰는 중"; const r = await odDo(() => api.order_ai(), "ai"); if (r && S.order === O) { O.reopenScan = false; odRender(); } if (r) status(`${r.order && r.order.mend && r.order.mend.take === "orig" ? "원래 프롬프트에서 바꿀 것만 고쳤습니다" : "AI가 프롬프트를 쓰고 다시 읽어 확인했습니다"} (약 ${usd(spent + r.usd)})`);
}
function odRoom(v) {                           // 넣을 자리: 말보다 그림으로
  const [a, b] = v.keep, no = !(a || b), one = (k, on, t, bar, say, dis) => `<button data-od="room" data-v="${k}" class="${on ? "on" : ""}" ${dis ? "disabled" : ""}><b>${t}</b><span class="bar ${k}">${bar}</span><em>${say}</em></button>`;
  const n = `<i class="n">새 영상 ${v.sec}초</i>`;
  return `<div class="odRm">${one("add", v.room === "add" || no, "사이에 끼우기", `<i>앞 컷 전체</i>${n}<i>뒤 컷 전체</i>`, `두 컷은 그대로 · 영화가 ${v.sec}초 길어집니다`)}
    ${one("keep", v.room === "keep" && !no, "전체 길이 유지", `<i>앞 컷</i>${n}<i>뒤 컷</i>`, no ? "컷이 짧아 자를 수 없습니다" : `앞 컷의 끝 ${a.toFixed(1)}초와 뒤 컷의 처음 ${b.toFixed(1)}초를 잘라 냅니다`, no)}</div>
    ${v.room_by === "auto" ? '<div class="odP dim" style="margin-left:0">잘리는 자리에 대사나 큰 소리가 있어 \'사이에 끼우기\'를 먼저 골라 두었습니다.</div>' : ""}`;
}
function odStep1(v) {
  const j = (k, name, auto) => v[k] === "none" ? "" : `<div class="odR"><span>${name === "앞" ? "앞" : "뒤"} 컷과</span>${odSeg(k, [["cont", "이어짐", "같은 화면이 계속되는 컷"], ["shot", "다른 장면", "각도나 장소가 바뀌는 컷"]], v[k])}<em class="dim">${esc(v[name === "앞" ? "prev" : "next"] || "")}${auto === v[k] ? " · 자동 판단" : ""}</em></div>`;
  const field = (x, k, ph) => `<input data-odadd="${x.add}" data-k="${k}" value="${esc(x[k])}" maxlength="${k === "who" ? 30 : 200}" placeholder="${esc(ph)}">`;
  const canOff = x => x.add !== undefined || (v.kind === "redo" && v.model !== "kling"), b = S.order.busy ? "disabled" : "";
  const types = x => v.add_types.filter(([k]) => ({ image: ["sheet", "place", "prop"], video: ["motion"], audio: ["voice", "sound"] }[x.kind] || []).concat("free").includes(k));
  const it = v.items.map(x => { const own = x.add !== undefined && x.type !== "orig", orig = x.type === "orig", name = orig ? `${x.title === "원래 레퍼런스" ? "" : x.title}` : own ? x.label : x.title;
    if (x.off) return `<div class="odI gone" data-refkey=""><div class="ofi" data-odpic="${x.id}"></div><div class="odD"><div class="t"><s>${esc(name || x.tag || "레퍼런스")}</s> <span class="dim">뺌</span><button class="mini" data-refon="${esc(x.key)}" ${b}>다시 넣기</button></div></div></div>`;
    return `<div class="odI ${x.empty ? "void" : ""}" data-refkey="${x.add !== undefined ? esc(x.key) : ""}"><div class="ofi" data-odpic="${x.id}">${x.empty ? "파일 없음" : "화면 준비 중…"}</div>
      <div class="odD"><div class="t"><b>${esc(x.token)}</b> <span class="nm" title="${esc(name)}">${esc(name)}</span>${x.note ? ` <span class="dim">${esc(x.note)}</span>` : ""}<span class="rb">${x.add !== undefined ? `<button class="mini ${x.empty ? "need" : ""}" data-refswap="${esc(x.key)}" ${b} title="파일만 바꿉니다. 번호와 쓰임은 그대로입니다">${x.empty ? "파일 넣기" : "교체"}</button>` : ""}${canOff(x) ? `<button class="mini" data-refoff="${esc(x.key)}" ${b} title="이번에 쓰지 않습니다. 파일은 지워지지 않고, 다시 넣으실 수 있습니다">빼기</button>` : ""}</span></div>
      ${orig ? `<div class="k en" title="${esc(x.line)}">${esc(x.line || "원래 프롬프트의 본문에서 부르는 레퍼런스")}</div>` : `${own && types(x).length > 1 ? `<div class="odSg ty">${types(x).map(([k, n]) => `<button data-odty="${x.add}:${k}" class="${x.type === k ? "on" : ""}" ${b}>${esc(n)}</button>`).join("")}</div>` : ""}
      ${own ? `<div class="k f"><u>이름</u>${field(x, "who", x.hint)}</div>` : ""}
      <div class="k${own ? " f" : ""}"><u class="y">가져올 것</u>${own ? field(x, "take", x.std[0] || "예: 창밖의 노을빛") : esc(x.take)}</div><div class="k${own ? " f" : ""}"><u>가져오지 않을 것</u>${own ? field(x, "leave", x.std[1] || "예: 사람, 구도") : esc(x.leave)}</div>`}</div></div>`; }).join("");
  return `<div class="odG"><div>${odPart(v)}<div class="ofh"><b>첨부 목록</b><span>이 순서대로 넣습니다</span></div>
      <div class="odM"><b>${esc(v.method)}</b> ${esc(v.method_why)}</div>${it}
      ${v.add_ok ? `<button class="odDz" id="odAdd" ${b}>+ 첨부 추가 <span>또는 파일을 여기로 끌어다 놓기. 칸 위에 놓으면 그 레퍼런스를 바꿉니다</span></button>${S.order.adding ? `<div class="odT">${v.add_types.map(([k, n, t]) => `<button data-odtype="${k}"><b>${esc(n)}</b><span>${esc(t)}</span></button>`).join("")}</div>` : ""}` : ""}
      ${v.notes.map(n => `<div class="note warnNote">${esc(n)}</div>`).join("")}</div>
    <div><div id="odPre">${odPre(v)}</div><div class="ofh"><b>설정</b></div>
      <div class="odR"><span>모델</span>${odSeg("model", v.models, v.model)}</div>
      ${v.kind === "redo" ? j("before", "앞", v.auto[0]) + j("after", "뒤", v.auto[1]) : v.mid ? `<div class="odP dim" style="margin-left:0">${esc(v.place)}</div>` : `<div class="odR"><span>넣을 자리</span></div>${odRoom(v)}`}
      <div class="odR"><span>길이</span><span class="odN"><button data-odsec="-1" ${v.sec <= v.secs[0] ? "disabled" : ""}>−</button><b>${v.sec}초</b><button data-odsec="1" ${v.sec >= v.secs[1] ? "disabled" : ""}>+</button></span><em class="dim">${v.need ? `지금 컷 ${v.need.toFixed(1)}초 · ` : ""}${v.secs[0]}~${v.secs[1]}초</em></div>
      <div class="odR"><span>해상도</span>${odSeg("res", v.ress.map(x => [x, x === "480p" && v.model === "seedance" ? "480p 초안" : x]), v.res)}</div>
      ${v.can_sound ? `<div class="odR"><span>소리</span>${odSeg("sound", [[true, "켬"], [false, "끔"]], v.sound)}</div>` : ""}
      ${v.defects.length ? `<div class="ofh sp"><b>고칠 결함</b><span>생성 결함 찾기에서 찾은 것</span></div>${v.defects.map(d => `<label class="odC"><input type="checkbox" data-oddef="${esc(d.id)}" ${d.on ? "checked" : ""}><span><b>${esc(d.name)}</b> ${esc(d.what)} <em class="dim">${d.at.toFixed(1)}초</em></span></label>`).join("")}` : ""}
      ${v.kind === "redo" ? `<div class="odTip">무엇을 고칠지 둘 중 하나는 알려 주세요. 레퍼런스만 바꾸셔도 됩니다.</div><div class="ofh sp"><b>지금 컷에서 아쉬운 점</b><span>원래 프롬프트대로 안 나온 것을 고르세요.</span></div><div class="odSg wr">${v.reasons.map(([k, n]) => `<button data-nowwhy="${k}" class="${v.why.codes.includes(k) ? "on" : ""}" aria-pressed="${v.why.codes.includes(k)}">${esc(n)}</button>`).join("")}</div>
        <input type="text" id="nowNote" maxlength="200" value="${esc(v.why.note)}" placeholder="더 적으실 것이 있으면"><div class="odP dim" style="margin-left:0">AI로 쓸 때 지금 컷과 원래 프롬프트를 견주어, 지켜지지 않은 문장을 찾아 고칩니다.</div>` : ""}
      ${v.kind === "redo" ? `<div class="ofh sp"><b>이 컷에서 일어날 일</b><span>바꾸고 싶은 내용을 적으세요</span></div><textarea id="odAct" rows="2" placeholder="예: 장군이 주먹을 내리고, 카메라가 가슴 위까지 다가간다">${esc(v.action)}</textarea>`
      : `<div class="ofh sp"><b>사이에서 일어날 일</b><span>비워 두면 하던 움직임을 그대로 잇습니다</span></div><textarea id="odAct" rows="2">${esc(v.action)}</textarea>`}
      <div class="ofh sp"><b>${v.kind === "link" ? "앞 컷을 만든 프롬프트" : "원래 프롬프트"}</b><span>붙여 넣으면 인물·장소·카메라 말투를 이어 씁니다</span></div><div class="odSk" id="odSeek">${odSeek(v)}</div>
      <textarea id="odOld" rows="7" placeholder="이 컷을 만들 때 쓴 프롬프트가 있으면 붙여 넣으세요">${esc(v.prompt)}</textarea></div></div>`;
}
async function onSeek(e) {                      // 생성 기록에서 찾기가 끝남: 쓰시던 칸은 그대로 두고 그 자리만 바꾼다 (중간본 60-1)
  const O = S.order; if (!O) return; await odFlush(); const r = await api.order_view(); if (!r.ok || S.order !== O) return;
  O.v = r.order; const t = $("odOld"), k = $("odSeek"), a = $("odAi");
  if (e && e.n) { if (k) k.innerHTML = odSeek(O.v); return; } if (O.step === 1 && !O.busy && !O.view) { const a = document.activeElement, id = a && (a.id || ""), p = a && a.selectionStart, el = document.querySelector("#mBody .odScroll"), y = el ? el.scrollTop : 0; O.pics = {}; odRender(); const q = id && $(id), z = document.querySelector("#mBody .odScroll"); if (z) z.scrollTop = y; if (q) { q.focus({ preventScroll: true }); try { q.setSelectionRange(p, p); } catch (_) { } } return; }
  if (t && !(odWait && "prompt" in odWait)) t.value = O.v.prompt; if (k) k.innerHTML = odSeek(O.v); if (a && !O.busy && O.step === 2) { a.disabled = !O.v.ai.on; a.textContent = odAiLabel(O.v); }
}
function odSeek(v) {
  const f = v.found || {}, can = !v.prompt.trim();
  if (f.st === "run") return `<i class="spin"></i> Higgsfield 생성 기록에서 찾는 중…${f.of ? ` 화면을 처음부터 끝까지 견주는 중 ${f.n}/${f.of}` : f.n ? ` ${f.n}개째` : ""} <em>크레딧은 들지 않습니다</em> <button class="small" data-odseek="halt">그만 찾기</button>`;
  if (f.st === "hit") return `<i class="ok">✓</i> Higgsfield 생성 기록에서 가져왔습니다 <em>${esc([f.at, f.model, f.by].filter(Boolean).join(" · "))}</em>${f.refs === "run" ? '<br><i class="spin"></i> 그때 쓴 레퍼런스를 받는 중…' : v.items.some(x => x.empty && !x.off) ? "<br>받지 못한 레퍼런스는 왼쪽에 빈칸으로 두었습니다. 한 번만 넣어 주시면 기억합니다" : f.refs && f.refs !== "none" && f.refs[0] !== "0" ? `<br><i class="ok">✓</i> 레퍼런스 ${f.refs.split("/")[0]}개도 가져왔습니다` : ""}`;
  if (v.older) return `이 컷의 글은 원래 레퍼런스를 불러오기 전 판에서 쓴 것입니다 <button class="small" data-odseek="renew" title="지금 쓴 글은 ②의 '이전 글로 바꾸기'에 남습니다">레퍼런스를 불러와 새로 쓰기</button>`;
  if (!can) return "";
  const dig = `<button class="small on" data-odseek="dig" title="크레딧은 들지 않습니다">오래된 기록까지 찾기</button>${v.hist ? "" : "<br><em>처음 한 번만 브라우저에서 Higgsfield에 로그인하시면 됩니다. 크레딧은 들지 않습니다</em>"}`;
  if (f.st === "login") return `<i class="spin"></i> 열린 브라우저에서 Higgsfield에 로그인하고 허용해 주세요. 끝나면 이어서 찾습니다 <button class="small" data-odseek="halt">그만</button>`;
  if (f.st === "off") return `Higgsfield를 연결하시면 생성 기록에서 찾아 넣어 드립니다 <button class="small" data-odseek="hf">연결하기</button>`;
  if (f.st === "err") return `${esc(f.why)} <button class="small" data-odseek="0">다시 찾기</button>`;
  if (f.st === "miss") return `${f.blank ? "기록은 찾았지만 프롬프트가 비어 있습니다." : f.stopped ? "찾기를 멈췄습니다. 아래에 붙여 넣으셔도 됩니다." : f.why ? esc(f.why) : f.deep ? `생성 기록 전체(${f.miss}개)를 견주었지만 같은 영상이 없습니다. 아래에 붙여 넣으셔도 됩니다.` : `최근 생성 기록 ${f.miss}개에는 없습니다.`} ${f.blank || f.deep ? '<button class="small" data-odseek="0">다시 찾기</button>' : dig}`;
  return `<button class="small" data-odseek="0" title="Higgsfield에서 만든 컷이면 생성 기록에서 그때의 프롬프트를 찾습니다. 크레딧은 들지 않습니다">Higgsfield 기록에서 찾기</button>`;
}
const odAiLabel = v => v.found && v.found.st === "run" ? "원래 프롬프트를 찾는 중…" : (v.text && v.how !== "base" ? "AI로 다시 쓰기" : "AI로 쓰기") + (v.ai.on ? ` (약 ${usd(v.ai.usd)})` : "");
function odStep2(v) {
  const O = S.order, b = O.busy, ai = v.ai, how = { base: "기본 틀", same: "원래 프롬프트 그대로", hand: "직접 고침", claude: "Claude", openai: "ChatGPT" }[v.how] || "";
  return `<div class="odG two"><div>${odDenied(v)}${odPart(v)}${odAsk(v)}${odMend(v)}<div id="odPre">${odPre(v)}</div>${odScan(v)}
      <div class="odB"><button class="primary" id="odAi" ${odScanOpen(v) ? "hidden" : ""} ${ai.on && !b && !(v.found && v.found.st === "run") ? "" : "disabled"} title="${esc(ai.on ? "두 컷을 먼저 견주어 문제를 찾고, 프롬프트를 쓴 뒤 다시 읽어 확인합니다. 작은 정지 화면 몇 장과 붙여 넣은 프롬프트를 보냅니다" : ai.why)}">${b === "ai" && !odScanOpen(v) ? `<i class="spin"></i> <span id="odSay">${esc(O.say)}</span>…` : `${odAiLabel(v)}`}</button>
        ${v.kind === "redo" && v.prompt.trim() && v.model !== "kling" ? `<button id="odSame" ${b ? "disabled" : ""} title="글은 바꾸지 않고 첨부 번호만 맞춥니다. AI 비용이 들지 않습니다">원래 프롬프트 그대로</button>` : ""}<button id="odBase" ${b ? "disabled" : ""} title="AI 없이 정해진 틀로 채웁니다">기본 틀로 채우기</button>
        <button id="odAsk" ${b ? "disabled" : ""} title="만들 내용과 규칙을 복사하고 Claude를 엽니다. 폴더의 첨부 파일을 함께 올리시면 됩니다">AI에게 넘기기 · Claude</button><button id="odAskG" ${b ? "disabled" : ""} title="만들 내용과 규칙을 복사하고 ChatGPT를 엽니다">ChatGPT</button></div>
      <div class="odDic"><button class="rcSw" role="switch" id="odDicSw" aria-checked="${v.refs.on}" aria-label="사전 참고" title="${v.refs.on ? "끄면 사전을 찾지 않고 씁니다" : "켜면 성공한 프롬프트를 모은 사전에서 비슷한 예를 찾아 참고합니다"}" ${b ? "disabled" : ""}></button><span>사전 참고</span>${v.refs.on && v.refs.why ? `<em>${esc(v.refs.why)}</em>` : ""}<button class="mini" id="odDic" ${b ? "disabled" : ""}>${v.refs.on && v.refs.why ? "사전 고르기" : "설정"}${v.cands ? ` · 교훈 후보 ${v.cands}` : ""}</button></div>${v.refs.on && !v.refs.why ? `<label class="odMu"><span>꼭 찾을 말</span><input type="text" id="odMust" maxlength="120" value="${esc(v.refs.must)}" placeholder="예: 이마의 피, limping (비우면 AI가 정합니다)" title="쉼표로 나눠 네 개까지, 한글이나 영어로. 어느 쪽으로 적으셔도 두 언어로 모두 찾습니다. 적으신 말은 AI의 판단과 상관없이 사전에서 반드시 찾습니다" ${b ? "disabled" : ""}></label>` : ""}
      ${ai.on ? "" : `<div class="note">${esc(ai.why)} — 기본 틀이나 AI에게 넘기기는 그대로 쓰실 수 있습니다.</div>`}
      ${v.drafts.length > 1 ? `<div class="odR"><span>고르기</span>${odSeg("draft", v.drafts.map((w, i) => [i, { claude: "Claude", openai: "ChatGPT" }[w] || w]), v.drafts.indexOf(v.how))}</div>` : ""}
      ${v.back ? '<div class="odB bk"><button class="small" id="odBack" title="AI나 기본 틀로 바꾸기 전에 있던 글로 돌아갑니다. 한 번 더 누르면 다시 지금 글로 옵니다">이전 글로 바꾸기</button></div>' : ""}
      <textarea id="odText" spellcheck="false" placeholder="위에서 하나를 누르거나 직접 쓰세요">${esc(v.text)}</textarea>
      <div class="odB end">${how ? `<span class="dim">${how}</span>` : ""}${odLesBtn(b)}<span class="g"></span><button id="odCopy" ${v.text ? "" : "disabled"} title="Higgsfield 웹에 붙여 넣을 때 (@이미지 1)">복사</button><button id="odMcp" ${v.text ? "" : "disabled"} title="Claude에서 Higgsfield를 바로 부를 때 쓰는 표기 (<<<image_1>>>)">MCP 표기로 복사</button>
        <button id="odMake" title="웹사이트에서 직접 만들 때: 첨부 파일과 프롬프트를 폴더 하나에 모읍니다" ${v.text && !b ? "" : "disabled"}>${b === "make" ? "만드는 중…" : "폴더에 모으기"}</button></div>
      ${odLes(v)}${O.made ? odMade(O.made) : ""}</div>
    <div><div class="ofh"><b>첨부</b></div>${v.items.filter(x => !x.off).map(x => `<div class="odS"><b>${esc(x.token)}</b> ${esc(x.title)}</div>`).join("")}
      ${v.about ? `<div class="ofh sp"><b>설명</b></div><div class="note">${esc(v.about)}</div>` : ""}
      ${v.ask.length ? `<div class="ofh sp"><b>정해 주시면 좋은 것</b></div><div class="odQ">${v.ask.map((q, i) => `<label>${esc(q)}<textarea rows="2" data-odans="${i}" placeholder="비워 두면 AI가 화면을 보고 정합니다">${esc(v.answers[i] || "")}</textarea></label>`).join("")}
        <button class="primary" id="odAns" ${ai.on && !b && v.answers.some(x => x.trim()) ? "" : "disabled"} title="지금 글은 그대로 두고, 답과 관련된 문장만 고칩니다">${b === "answer" ? "고쳐 쓰는 중…" : `답을 넣어 고쳐 쓰기${ai.on ? ` (약 ${usd(ai.fix)})` : ""}`}</button></div>` : ""}
      ${v.qa.length ? `<div class="ofh sp"><b>답하신 것</b><span>AI로 다시 쓸 때도 지킵니다</span></div>${v.qa.map((x, i) => `<div class="odS qa"><span>${esc(x.q)}<br><b>${esc(x.a)}</b></span><button class="mini" data-odunqa="${i}">빼기</button></div>`).join("")}` : ""}
      ${odRefs(v.refs)}
      <div class="ofh sp"><b>내기 전 검사</b></div><div id="odCheck"></div></div></div>`;
}
function odDenied(v) {                          // 내용 때문에 거부된 글 (중간본 59-1)
  const d = v.denied, O = S.order; if (!d) return "";
  return `<div class="odDn"><b>이 글로 ${d.n ? `만든 영상 ${d.n}개가` : "보낸 요청이"} 내용 때문에 거부되었습니다</b>
    <p>${d.words.length ? "직접적인 말: " + d.words.map(x => `<u title="${esc(x.how)}">${esc(x.w)}</u>`).join(" ") : "글에서 직접적인 말을 찾지 못했습니다. 첨부한 화면 때문일 수도 있습니다."}</p>
    <button class="primary" id="odSoft" ${v.ai.on && !O.busy ? "" : "disabled"} title="${esc(v.ai.on ? "직접적인 표현이 있는 문장만 고칩니다. 영상은 만들지 않습니다" : v.ai.why)}">${O.busy === "soft" ? "바꾸는 중…" : `중립적인 말로 바꾸기${v.ai.on ? ` (약 ${usd(v.ai.fix)})` : ""}`}</button></div>`;
}
function odRefs(r) {                           // 프롬프트를 쓸 때 참고한 것 (중간본 59)
  if (!r.ready) return "";
  const got = r.items.filter(x => x.used), left = r.items.filter(x => !x.used), row = (t, h) => h ? `<div class="odRf"><b>${t}</b><div>${h}</div></div>` : "";
  const chip = e => `<span class="${e.must ? "must" : ""}" title="찾은 말: ${esc([...(e.ko || []), ...(e.en || [])].join(", "))} · 그 말이 나오는 항목 ${e.n.toLocaleString()}개${e.both ? ` · 여러 말이 함께 나오는 항목 ${e.both}개를 먼저 봅니다` : ""}">${esc(e.name)} <i>${e.read ? `${e.read}개 읽음` : e.n ? "읽은 것 없음" : "사전에 없음"}</i></span>`;
  const mine = r.els.filter(e => e.must).map(chip).join(""), ais = r.els.filter(e => !e.must).map(chip).join("");
  return `<div class="ofh sp"><b>참고한 것</b>${S.order.v.how === "hand" ? "<span>AI가 쓸 때 참고한 것입니다</span>" : ""}</div>` + row("성공한 내 프롬프트", (r.mine || []).map(x => `<p class="${x.used ? "" : "off"}" title="${esc(x.title)}"><u>${esc(x.id)}</u> ${esc(x.used ? x.how || x.title : x.title)} <i>${esc(x.at)}${x.used ? "" : " · 읽었지만 뺌"}</i></p>`).join("")) + row("사전에서 가져옴", got.map(x => `<p title="${esc(x.title)}"><u>${esc(x.id)}</u> ${esc(x.how || x.title)}</p>`).join("")) +
    row("읽었지만 뺌", left.map(x => `<p title="${esc(x.title)}"><u>${esc(x.id)}</u> ${esc(x.title.split(" — ")[0])}</p>`).join("")) +
    row("새로 정함", r.fresh.map(x => `<span>${esc(x)}</span>`).join("")) + row("모델에 맡김", r.leave.map(x => `<span>${esc(x)}</span>`).join("")) +
    row("워크숍 자료", r.topics.map(x => `<span>${esc(x)}</span>`).join("")) + row("직접 적으신 말로 찾음", mine) + row("AI가 이 컷에 필요하다고 보고 찾음", ais) + (r.els.length ? "" : r.said ? `<div class="note">${esc(r.said)} — 사전 없이 썼습니다.</div>` : "");
}
function odMade(m) {
  return `<div class="odF"><div class="t"><b>${m.beside ? "프로젝트 옆" : "원본 영상 옆"} 폴더에 모았습니다</b><button class="small" id="odOpen">폴더 열기</button></div>
    ${m.files.map(f => `<div class="${f.ok ? "ok" : "bad"}"><i>${f.ok ? "✓" : "!"}</i><b>${esc(f.token)}</b> ${esc(f.info)}</div>`).join("")}
    ${m.bad ? `<div class="bad"><i>!</i>고쳐야 할 것이 ${m.bad}가지 남은 채로 저장했습니다</div>` : ""}</div>`;
}
function odCheck() {
  odBar(); const v = S.order.v, el = $("odCheck"); if (!el) return;
  const mark = { bad: "!", warn: "?", ok: "✓" }, bad = v.check.some(c => c.refit);
  el.innerHTML = (v.check.length ? "" : '<div class="note">프롬프트를 채우면 바로 검사합니다.</div>') + v.check.map(c => `<div class="odK ${c.lv}"><i>${mark[c.lv]}</i><span>${esc(c.t)}${c.hit ? `<em ${c.more ? `title="${esc(c.more.join("\n"))}"` : ""}>${esc(c.hit)}</em>` : ""}${c.again && v.ai.on ? '<button class="small" data-odagain="1">지금 설정으로 다시 쓰기</button>' : ""}</span></div>`).join("") +
    v.left.map(x => `<div class="odR"><span class="odL">${esc(x)}</span><select data-odswap="${esc(x)}"><option value="">이번 번호로 바꾸기…</option>${v.items.filter(q => !q.off).map(q => `<option value="${esc(q.token)}">${esc(q.token)} ${esc(q.title)}</option>`).join("")}</select></div>`).join("") +
    (bad ? '<button class="small" id="odRefit" title="머리줄과 REFERENCES 묶음만 지금 설정과 첨부 목록으로 바꿉니다">머리줄·첨부 설명을 지금 설정으로</button>' : "");
  for (const id of ["odCopy", "odMcp", "odMake"]) if ($(id)) $(id).disabled = !v.text.trim() || !!S.order.busy;
}
function odStep3(v) {
  const O = S.order, n = v.new, mark = { ok: "✓", warn: "?", bad: "!", fix: "✂" }, busy = !!O.busy;
  const two = (j, a, b, cut) => j && j.img ? j.img.map((s, i) => `<div class="ofi"><img src="${s}"><s>${[a, b, cut][i]}</s></div>`).join("") : "";
  const tile = t => {
    const good = t.st === "done", chip = good ? t.look ? `<em class="${t.look.lv}">${{ ok: "✓", warn: "?", bad: "!" }[t.look.lv]} ${esc(t.look.say)}</em>` : "<em>재는 중…</em>" : "";
    const body = good ? (t.img ? `<img src="${t.img}">` : "") : t.st === "run" ? `<div class="tkW"><i class="spin"></i>${t.final ? "고화질로 완성하는 중" : "만드는 중"}<span>${t.min ? t.min + "분 지남" : "방금 시작"}</span></div>` : `<div class="tkW err"><b>!</b><span>${esc(t.st === "gone" ? "영상 파일을 찾을 수 없습니다" : t.why)}</span></div>`;
    return `<div class="tk ${good ? "can" : ""} ${t.id === v.pick ? "on" : ""}" ${good ? `data-tk="${t.id}" title="눌러서 앞뒤 컷과 이어서 봅니다"` : ""}><div class="tkI">${body}<b class="no">${t.n}</b>${t.placed ? '<b class="in">타임라인에 있음</b>' : ""}${t.st !== "run" && !t.placed ? `<button class="x" data-${good ? "tkwhy" : "tkdrop"}="${t.id}" ${good ? 'data-drop="1"' : ""} title="이 목록에서만 뺍니다. 영상 파일은 지우지 않습니다" aria-label="${t.n}번 빼기">✕</button>` : ""}</div>
      <div class="tkT">${chip}<span class="dim">${good ? `${esc(t.res)}${t.final ? " 완성" : t.draft || t.hd ? " 초안" : ""} · ${t.dur.toFixed(1)}초` : ""}</span><span class="g"></span>${good ? `<button class="mini ${O.why && O.why.id === t.id ? "on" : ""}" data-tkwhy="${t.id}" title="어디가 마음에 안 드는지 고르시면, 프롬프트에서 그 부분만 고칠 수 있습니다">아쉬운 점</button>` : ""}${t.draft && !t.hd ? `<button class="mini" data-tkfin="${t.id}" title="같은 영상 그대로 1080p나 4K로 완성합니다 (${t.left}일 안에)">고화질로</button>` : ""}${t.st === "wait" ? `<button class="mini" data-tkagain="${t.id}">다시 확인</button>` : ""}${t.refused && !t.final && v.denied ? '<button class="mini" data-tksoft="1">중립적인 말로 바꾸기</button>' : ""}</div></div>`;
  };
  const p = O.plays[v.pick], num = (v.takes.find(t => t.id === v.pick) || {}).n, seg = () => {
    const at = [0, ...p.at, p.dur], names = [...(p.first ? ["앞 컷"] : []), num + "번", "뒤 컷"];
    return `<div class="tkS">${at.slice(1).map((t, i) => `<span class="${names[i] === num + "번" ? "me" : ""}" style="flex:${(t - at[i]).toFixed(3)}" data-tkseek="${at[i]}">${esc(names[i] || "")}</span>`).join("")}<i id="tkNow"></i></div>`;
  };
  return `<div class="odB"><button id="odNew" ${busy ? "disabled" : ""}>${O.busy === "new" ? "재는 중…" : "내려받은 영상 고르기…"}</button><span class="dim">웹에서 만든 영상은 여러 개를 한꺼번에 고르실 수 있습니다</span></div>
    ${v.takes.length ? `<div class="tkG">${v.takes.map(tile).join("")}</div>` : `<div class="tkE">아직 만든 영상이 없습니다.<br><span>② 프롬프트에서 '영상 생성…'을 누르시면 여기에 나타납니다.</span></div>`}
    ${odWhy(v)}<div class="odB tkL">${odLesBtn(busy)}</div>${odLes(v)}
    ${n ? `<div class="odG tkD"><div><div class="tkB" id="tkBox">${!p || p.wait ? '<div class="tkW"><i class="spin"></i>앞뒤 컷과 이어 붙이는 중</div>' : p.err ? `<div class="tkW err">${esc(p.err)}</div>` : `<div class="tkW err" id="tkMsg" hidden>이 창에서 재생하지 못했습니다. 아래 화면으로 견주시거나 타임라인에 넣어 확인하실 수 있습니다.</div>`}</div>${p && p.url ? seg() : ""}</div>
      <div>${n.rows.map(r => `<div class="odK ${r.lv === "fix" ? "warn" : r.lv}"><i>${mark[r.lv]}</i><span>${esc(r.t)}</span></div>`).join("") || '<div class="note">앞뒤가 모두 다른 장면이라 이어짐은 재지 않았습니다.</div>'}
      <div class="odV">${two(n.join, "앞 컷 마지막", num + "번 처음", "자르면 여기서 시작")}${two(n.end, num + "번 마지막", "뒤 컷 처음", "자르면 여기서 끝")}</div>
      <div class="odGo"><b>'완료'를 누르면</b> ${esc(n.plan)}</div></div></div>` : v.takes.some(t => t.st === "done") ? '<div class="note">영상을 누르면 앞 컷 끝 → 새 영상 → 뒤 컷 시작을 이어서 보여 드립니다.</div>' : ""}`;
}
const odLesBtn = b => `<button class="odLesB" id="odLes" aria-expanded="${!!S.order.les}" title="만들어 보고 알게 된 것을 한 줄 적어 두면 다음 프롬프트부터 씁니다" ${b ? "disabled" : ""}>✎ 교훈 적기</button>`;
function odLes(v) {                             // 교훈을 그 자리에서 적기 (중간본 60)
  const L = S.order.les, b = S.order.busy ? "disabled" : ""; if (!L) return "";
  const inp = (k, t, ph, n) => `<label><span>${t}</span><input type="text" data-odles="${k}" value="${esc(L[k])}" maxlength="${n}" placeholder="${esc(ph)}" ${b}></label>`;
  return `<div class="odLs"><div class="odSg"><button data-lgood="0" class="${L.good ? "" : "on"}" ${b}>피할 것</button><button data-lgood="1" class="${L.good ? "on" : ""}" ${b}>잘 된 것</button></div>
    ${inp("word", "말이나 상황", L.good ? "예: 피가 뺨을 따라 흐름" : "예: rises fast, 빠른 상승", 80)}${inp("what", "무슨 일이", L.good ? "예: 세 번 모두 자연스럽게 나옴" : "예: 카메라가 오르지 않고 화면만 넓어짐", 200)}${inp("how", L.good ? "쓴 문장" : "대신 쓸 방법", L.good ? "예: a thin line of blood runs down his cheek" : "예: 몇 초에 화면에 무엇이 보이는지로 쓰기", 240)}
    <div class="odB"><span class="dim">${esc(v.name)}에서 적은 것으로 남습니다</span><span class="g"></span><button id="odLesNo" ${b}>취소</button><button id="odLesOk" class="odLesB" ${b}>교훈 더하기</button></div></div>`;
}
function odWhy(v) {                             // 마음에 안 드는 이유 → 빼기 · 그 부분만 고쳐 쓰기 (중간본 60)
  const O = S.order, w = O.why, t = w && v.takes.find(x => x.id === w.id), b = O.busy; if (!t) return "";
  const any = w.codes.length || w.note.trim(), f = w.found, how = { luck: "프롬프트에는 고칠 곳이 보이지 않습니다. 같은 글로 다시 만들면 나아질 수 있습니다", setup: "글로는 풀기 어려운 문제입니다. 길이나 첨부를 바꿔 보시는 것이 좋습니다" }[f && f.cause];
  return `<div class="odW"><div class="ofh"><b>${t.n}번 영상, 어디가 아쉬우셨나요?</b><span>${w.drop ? "고르지 않고 바로 빼셔도 됩니다" : "여러 개를 고르실 수 있습니다"}</span><button class="mini" id="whNo" aria-label="닫기">✕</button></div>
    <div class="odSg wr">${v.reasons.map(([k, n]) => `<button data-why="${k}" class="${w.codes.includes(k) ? "on" : ""}" aria-pressed="${w.codes.includes(k)}" ${b ? "disabled" : ""}>${esc(n)}</button>`).join("")}</div>
    <input type="text" id="whNote" maxlength="200" value="${esc(w.note)}" placeholder="더 적으실 것이 있으면 (예: 모자를 벗지 않고 만지기만 함)" ${b ? "disabled" : ""}>
    ${f ? `<div class="odFd"><b>${how}</b><p>${esc(f.say)}</p>${odMarks(f)}</div>` : ""}
    <div class="odB">${t.placed ? "" : `<button id="whDrop" ${b ? "disabled" : ""}>${any ? "이유를 남기고 빼기" : "그냥 빼기"}</button>`}<span class="g"></span>${f && f.cause === "setup" ? '<button data-odstep="1">① 첨부와 설정으로</button>' : ""}
      <button class="primary" id="whFix" ${any && v.ai.on && !b ? "" : "disabled"} title="${esc(v.ai.on ? "영상의 작은 화면 몇 장과 그 영상을 만든 프롬프트를 견주어, 지켜지지 않은 문장만 고칩니다. 영상은 만들지 않습니다" : v.ai.why)}">${b === "mend" ? `<i class="spin"></i> <span id="odSay">${esc(O.say)}</span>…` : f ? "그래도 고쳐 쓰기" : "그 부분만 고쳐 쓰기"}${v.ai.on && b !== "mend" ? ` (약 ${usd(f ? v.ai.fix : v.ai.mend)})` : ""}</button></div></div>`;
}
const odMarks = f => { const m = f.marks.filter(x => x.got === "no" || x.got === "part"), n = f.marks.filter(x => x.got === "ok").length; return m.length || n ? `<div class="odMk">${m.map(x => `<div class="${x.got}"><i>${x.got === "no" ? "!" : "?"}</i><span>${esc(x.why)}<em>${esc(x.text)}</em></span></div>`).join("")}${n ? `<div class="ok"><i>✓</i><span>그대로 나온 문장 ${n}개</span></div>` : ""}</div>` : ""; };
function odPart(v) {                            // 자른 조각: 원본의 어디인지 그림으로 (중간본 61-2)
  if (!v.cut_of) return ""; const [a, b, of] = v.cut_of, p = x => (100 * x / of).toFixed(2) + "%";
  return `<div class="odPt" id="odPart"><b>원본 ${of.toFixed(1)}초 중 ${a.toFixed(1)}~${b.toFixed(1)}초를 잘라 쓰는 조각입니다</b><div class="bar"><i style="left:${p(a)};width:${p(b - a)}"></i></div>
    <span>${v.part ? "원래 프롬프트는 전체 길이의 글입니다. AI로 쓰면 이 구간의 동작만 남기고 시간도 맞춥니다. 레퍼런스는 그대로 씁니다." : "새 영상은 이 조각 자리에만 들어갑니다. 앞뒤 조각은 그대로입니다."}</span></div>`;
}
function odWhole(v) {                           // 자른 조각에 전체 길이의 글을 그대로 넣으려 할 때
  const k = S.order.ask; if (!v.part || (k !== "same" && k !== "base")) return ""; const [a, b, of] = v.part, ai = v.ai;
  return `<div class="odW" id="odAskBox"><div class="ofh"><b>원래 프롬프트는 ${of.toFixed(1)}초 전체의 글입니다</b><button class="mini" id="odAskNo" aria-label="닫기">✕</button></div>
    <p class="odP" style="margin:0">이 조각은 그중 ${a.toFixed(1)}~${b.toFixed(1)}초입니다. 그대로 넣으면 ${of.toFixed(1)}초 동안의 동작이 ${v.sec}초에 몰려, 빨라지거나 일부가 빠질 수 있습니다.</p>
    <div class="odB"><button data-odwhole="${k}">${k === "same" ? "그래도 그대로 넣기" : "그래도 기본 틀로 채우기"}</button><span class="g"></span><button class="primary" id="odPartAi" ${ai.on ? "" : "disabled"} title="${esc(ai.on ? "" : ai.why)}">AI로 이 구간에 맞추기${ai.on ? ` (약 ${usd(ai.usd)})` : ""}</button></div></div>`;
}
function odAsk(v) {                             // 무엇을 고칠지 알려 주지 않은 채 AI로 쓰기를 눌렀을 때
  if (odWhole(v)) return odWhole(v); if (!S.order.ask || !v.idle) return ""; const has = !!v.prompt.trim();
  return `<div class="odW" id="odAskBox"><div class="ofh"><b>무엇을 고칠지 아직 알려 주지 않으셨습니다</b><button class="mini" id="odAskNo" aria-label="닫기">✕</button></div>
    <p class="odP" style="margin:0">${has ? "이대로 쓰면 원래와 거의 같은 글이 나옵니다. ①에서 아쉬운 점을 고르거나 바꾸고 싶은 내용을 적어 주세요. 글은 그대로 두고 영상만 다시 뽑으실 수도 있습니다." : "원래 프롬프트도 없어서, 지금은 화면만 보고 비슷한 컷을 쓰게 됩니다. ①에서 아쉬운 점을 고르거나 바꾸고 싶은 내용을 적어 주세요."}</p>
    <div class="odB">${has ? '<button data-odsame="1">원래 프롬프트 그대로 다시 뽑기 (AI 비용 없음)</button>' : `<button id="odAskGo">화면만 보고 쓰기 (약 ${usd(v.ai.usd)})</button>`}<span class="g"></span><button class="primary" data-odstep="1">① 고칠 것 적기</button></div></div>`;
}
async function odFiles(paths) {                // 창으로 끌어다 놓은 파일
  const O = S.order; if (!O || O.busy) return; if (O.step !== 1 || O.view) return toast("① 첨부와 설정에서 끌어다 놓으시면 레퍼런스로 넣습니다");
  const key = O.dropKey || null; O.dropKey = ""; await odFlush(); O.pics = {}; if (key && paths.length > 1) toast("여러 개를 놓으셔서 새 첨부로 더했습니다");
  const r = await odDo(() => api.order_files(paths, paths.length === 1 ? key : null)); if (r && r.bad && r.bad.length) toast(r.bad.join("\n"), { err: true, long: true });
}
function odOver(e) {                            // 파일을 끌고 있는 칸을 밝힌다
  const O = S.order; if (!O || !e.dataTransfer || ![...e.dataTransfer.types].includes("Files")) return; e.preventDefault();
  const c = e.target.closest && e.target.closest(".odI[data-refkey]"), on = c && c.dataset.refkey ? c : document.getElementById("odAdd"); O.dropKey = c ? c.dataset.refkey : "";
  for (const x of document.querySelectorAll(".odI.over, .odDz.over")) if (x !== on) x.classList.remove("over"); if (on) on.classList.add("over");
}
document.addEventListener("dragover", odOver, true);
for (const k of ["drop", "dragend"]) document.addEventListener(k, () => { for (const x of document.querySelectorAll(".odI.over, .odDz.over")) x.classList.remove("over"); }, true);
function odMend(v) {                            // 견주어 고친 결과: 무엇이 왜 바뀌었나
  const f = v.mend; if (!f) return "";
  return `<div class="odFd odFx"><div class="ofh"><b>${f.take === "orig" ? "원래 프롬프트에서 이 부분만 고쳤습니다" : f.take === "now" ? f.new.length || f.was.length ? "지금 컷과 견주어 이 부분만 고쳤습니다" : "지금 컷과 견주어 찾은 것" : `${f.n}번 영상과 견주어 ${f.new.length || f.was.length ? "이 부분만 고쳤습니다" : "찾은 것"}`}</b><button class="mini" id="mdMore" aria-expanded="${!!S.order.mdOpen}">${S.order.mdOpen ? "접기" : "자세히"}</button></div><p>${esc(f.say)}</p>
    ${S.order.mdOpen ? odMarks(f) + (f.was.length || f.new.length ? `<div class="odDf">${f.was.map(x => `<del>${esc(x)}</del>`).join("")}${f.new.map(x => `<ins>${esc(x)}</ins>`).join("")}</div>` : "") : ""}</div>`;
}
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return true; } catch (_) { /* 창 프로그램에서는 막힐 수 있다 → 옛 방법으로 */ }
  const a = document.createElement("textarea"); a.value = t; a.style.cssText = "position:fixed;left:-999px;user-select:text"; document.body.appendChild(a); a.select();
  let ok = false; try { ok = document.execCommand("copy"); } catch (_) { ok = false; } a.remove(); return ok;
}
async function odCopy(form, say) {
  await odFlush(); const r = await api.order_copy(form); if (!r.ok) { toast(r.error, { err: true }); return false; }
  const ok = await copyText(r.text); toast(ok ? say : "복사하지 못했습니다. 글을 직접 골라 복사해 주세요", { err: !ok }); return ok;
}
$("modal").addEventListener("click", async e => {
  const O = S.order; if (!O) return;
  const b = e.target.closest("button"); if (!b || b.disabled) return;
  const d = b.dataset;
  if (d.odstep) return odGo(+d.odstep);
  if (d.od === "count") { O.count = +d.v; return odRender(); }
  if (d.od === "fin") return d.v === O.fin.res ? null : odFinal(O.fin.id, d.v);
  if (d.tkfin) return odFinal(d.tkfin, "1080p");
  if (d.tkagain) return odDo(() => api.take_again(d.tkagain));
  if (d.tksoft) { O.step = 2; return odRender(); }
  if (b.id === "odSoft") { O.made = null; const r = await odDo(() => api.order_soften(), "soft"); if (r) toast(`직접적인 표현이 있는 ${r.lines}줄을 고쳤습니다 (약 ${usd(r.usd)}). '이전 글로 바꾸기'로 되돌릴 수 있습니다`); return; }
  if (d.tkdrop) return odDo(() => api.take_drop(d.tkdrop));
  if (d.od) { const k = d.od, raw = d.v; if (k === "draft") return odDo(() => api.order_draft(+raw)); return odSet({ [k]: k === "sound" ? raw === "true" : raw }); }
  if (d.odsec) return odSet({ sec: O.v.sec + +d.odsec });
  if (d.refoff || d.refon) { O.pics = {}; await odFlush(); return odDo(() => api.order_ref(d.refoff || d.refon, !!d.refon)); }
  if (d.refswap) { await odFlush(); O.pics = {}; return odDo(() => api.order_swap(d.refswap)); }
  if (d.odty) { const [i, k] = d.odty.split(":"); return odSet({ type: [+i, k] }); }
  const whole = d.odwhole || (O.v.part ? b.id === "odSame" || d.odsame ? "same" : b.id === "odBase" ? "base" : "" : "");
  if (whole && !d.odwhole) { O.ask = whole; O.step = 2; odRender(); const el = document.querySelector("#mBody .odScroll"); if (el) el.scrollTop = 0; return; }      // 자른 조각이면 전체 길이의 글임을 먼저 알린다 (중간본 61-2)
  if (b.id === "odPartAi") { O.ask = false; return odAiWrite(true); }
  if (b.id === "odSame" || b.dataset.odsame || whole === "same") { O.ask = false; O.made = null; await odFlush(); if (await odDo(() => api.order_same())) status("원래 프롬프트를 그대로 넣었습니다. 첨부 번호만 맞췄습니다"); return; }
  if (b.id === "odAskNo") { O.ask = false; return odRender(); }
  if (b.id === "odAskGo") { O.ask = false; return odAiWrite(true); }
  if (d.odunqa !== undefined) return odSet({ unqa: +d.odunqa });
  if (b.id === "odDic") return openDict(true);
  if (b.id === "odLes") {
    if (O.les) O.les = null; else { const t = $("odText"); O.les = { good: false, word: t ? t.value.slice(t.selectionStart, t.selectionEnd).replace(/\s+/g, " ").trim().slice(0, 80) : "", what: "", how: "" }; }
    odRender(); if (O.les) { const e = document.querySelector(`[data-odles="${O.les.word ? "what" : "word"}"]`); e.closest(".odLs").scrollIntoView({ block: "nearest" }); e.focus({ preventScroll: true }); } return;
  }
  if (b.id === "odLesNo") { O.les = null; return odRender(); }
  if (d.lgood) { O.les.good = d.lgood === "1"; return odRender(); }
  if (b.id === "odLesOk") { const L = O.les, r = await odDo(async () => { const q = await api.lesson_add(L.word, L.what, L.how, O.v.name, L.good); return q.ok ? api.order_view() : q; }); if (r) { O.les = null; odRender(); toast("교훈을 더했습니다. 다음 프롬프트부터 씁니다"); } return; }
  if (d.tkwhy) { const t = O.v.takes.find(x => x.id === d.tkwhy), same = O.why && O.why.id === t.id && !d.drop; O.why = same ? null : { id: t.id, drop: !!d.drop, codes: [...(t.bad || [])], note: t.bad_note || "", found: null }; odRender(); const e = document.querySelector(".odW"); if (e) e.scrollIntoView({ block: "nearest" }); return; }
  if (b.id === "whNo") { O.why = null; return odRender(); }
  if (d.why) { const w = O.why; w.codes = w.codes.includes(d.why) ? w.codes.filter(x => x !== d.why) : [...w.codes, d.why]; w.found = null; return odRender(); }
  if (d.nowwhy) { const c = O.v.why.codes; return odSet({ why: { codes: c.includes(d.nowwhy) ? c.filter(x => x !== d.nowwhy) : [...c, d.nowwhy] } }); }
  if (b.id === "whDrop") { const w = O.why; O.why = null; return odDo(() => w.codes.length || w.note.trim() ? api.take_why(w.id, w.codes, w.note, true) : api.take_drop(w.id)); }
  if (b.id === "whFix") {
    const w = O.why, force = !!w.found; O.made = null; O.say = force ? "그 문장만 고치는 중" : "영상과 프롬프트를 견주는 중"; await odFlush(); const r = await odDo(() => api.take_mend(w.id, w.codes, w.note, force), "mend"); if (!r || S.order !== O) return;
    if (r.lines) { O.why = null; O.mdOpen = true; O.step = 2; odRender(); const e = document.querySelector("#mBody .odScroll"); if (e) e.scrollTop = 0; toast(`${r.lines}줄을 고쳤습니다 (약 ${usd(r.usd)}). 나머지 글은 그대로입니다`); } else { w.found = r.found; odRender(); status(`영상과 프롬프트를 견주었습니다 (약 ${usd(r.usd)})`); }
    return;
  }
  if (d.odbar) { if (d.odbar === "go") return odPoint(); S.order.warn = null; return odBar(); }
  if (d.odseek) { await odFlush(); if (d.odseek === "hf") { O.view = "hf"; O.seek = true; O.hf = null; odRender(); return odHfLoad(); } if (d.odseek === "halt") { api.order_halt(); b.disabled = true; return; } if (d.odseek === "dig") return odDo(() => api.order_dig()); if (d.odseek === "renew") return odDo(() => api.order_renew()); return odDo(() => api.order_seek()); }
  if (b.id === "mdMore") { O.mdOpen = !O.mdOpen; return odRender(); }
  if (b.id === "odDicSw") { const on = b.getAttribute("aria-checked") !== "true"; return odDo(async () => { const r = await api.dict_set(on); return r.ok ? api.order_view() : r; }); }
  if (b.id === "odAdd") { O.adding = !O.adding; return odRender(); }
  if (d.odtype) { O.adding = false; const r = await odDo(() => api.order_attach(d.odtype)); if (r && r.bad && r.bad.length) toast(r.bad.join("\n"), { err: true, long: true }); const t = [...document.querySelectorAll('[data-odadd][data-k="who"]')].pop(); if (t) t.focus({ preventScroll: true }); return; }
  if (b.id === "odBack") { O.made = null; return odDo(() => api.order_back()); }
  if (b.id === "odAns") { O.made = null; const r = await odDo(() => api.order_answer(), "answer"); if (r) toast(`답을 넣어 ${r.lines}줄을 고쳤습니다 (약 ${usd(r.usd)}). 나머지 글은 그대로입니다`); return; }
  if (b.id === "odBase" || whole === "base") { O.ask = false; O.made = null; return odDo(() => api.order_base()); }
  if (b.id === "odRefit") return odDo(() => api.order_refit());
  if (b.id === "odAi" || b.id === "odWrite" || d.odagain) return odAiWrite();
  if (d.odfar) { O.reopenScan = true; return odSet({ apart: d.odfar }); }
  if (b.id === "odRescan") { O.reopenScan = true; return odRender(); }
  if (d.odpre) return d.act === "close" ? closeOrder() : odSet(d.act === "room" ? { room: "add" } : { skip: d.odpre });
  if (d.odfix !== undefined) { await odSet({ fix: [+d.odfix, d.k === "own" ? "own" : +d.k] }); if (d.k === "own") { const t = document.querySelector(`[data-odown="${d.odfix}"]`); if (t) t.focus({ preventScroll: true }); } return; }
  if (b.id === "odCopy") return odCopy("web", "프롬프트를 복사했습니다");
  if (b.id === "odMcp") return odCopy("mcp", "MCP 표기로 복사했습니다");
  if (b.id === "odAsk" || b.id === "odAskG") { if (await odCopy("ask", "만들 내용을 복사했습니다. 열리는 대화에 붙여 넣고 첨부 파일을 함께 올려 주세요")) api.open_link(b.id === "odAsk" ? "claude" : "chatgpt"); return; }
  if (b.id === "odMake") { const r = await odDo(() => api.order_make(), "make"); if (r && S.order === O) { O.made = r; odRender(); } return; }
  if (b.id === "odOpen") return api.reveal_path(O.made.folder + "/프롬프트.txt");
  if (b.id === "odNew") { const r = await odDo(() => api.order_new(), "new"); if (r && S.order === O) { odPlayLoad(O.v.pick); odLooks(); } return; }
});
$("modal").addEventListener("click", e => {
  if (!S.order || e.target.closest("button")) return;
  const k = e.target.closest("[data-tkseek]"), t = e.target.closest("[data-tk]"), vd = $("tkV");
  if (k && vd) { vd.currentTime = Math.max(0, +k.dataset.tkseek - (+k.dataset.tkseek ? .6 : 0)); vd.play().catch(() => {}); } else if (t) odPick(t.dataset.tk);
});
$("modal").addEventListener("input", e => {
  const O = S.order; if (!O) return; const t = e.target;
  if (t.id === "odAct") odLater({ action: t.value }); else if (t.id === "odOld") odLater({ prompt: t.value }); else if (t.id === "odMust") { O.v.refs.must = t.value; odLater({ must: t.value }); }
  else if (t.dataset.odles) O.les[t.dataset.odles] = t.value;
  else if (t.id === "whNote") { O.why.note = t.value; O.why.found = null; const any = O.why.codes.length || t.value.trim(), f = $("whFix"), x = $("whDrop"); if (f) f.disabled = !any || !O.v.ai.on; if (x) x.textContent = any ? "이유를 남기고 빼기" : "그냥 빼기"; }
  else if (t.id === "nowNote") { O.v.why.note = t.value; odLater({ why: { note: t.value } }); }
  else if (t.id === "odText") { O.made = null; O.v.text = t.value; const f = document.querySelector(".odF"); if (f) f.remove(); odLater({ text: t.value, how: "hand" }); }
  else if (t.dataset.odadd !== undefined) { const i = +t.dataset.odadd, k = t.dataset.k, x = O.v.items.find(q => q.add === i); if (x) x[k] = t.value; odLater({ add: [[i, k, t.value]] }); }
  else if (t.dataset.odown !== undefined) { const i = +t.dataset.odown; O.v.scan[i].own = t.value; odLater({ fix: [i, "own", t.value] }); }
  else if (t.dataset.odans !== undefined) { const i = +t.dataset.odans; O.v.answers[i] = t.value; const g = $("odAns"); if (g) g.disabled = !O.v.ai.on || !!O.busy || !O.v.answers.some(z => z.trim()); odLater({ answer: [[i, t.value]] }); }
});
$("modal").addEventListener("change", e => {
  const O = S.order; if (!O) return; const t = e.target;
  if (t.dataset.oddef) odSet({ defect: [t.dataset.oddef, t.checked] });
  else if (t.dataset.odswap && t.value) odSet({ swap: [t.dataset.odswap, t.value] });
});

window.__nfcTest = { S: () => S, canvasClick, setNobgm, nobgmDefault, partsAsk, onTasks, renderDiag, diagAsk, odFiles, api, apply: r => apply(r) };
})();
