/* 컷 체크리스트 창 (중간본 29). 편집 창과 같은 Api를 쓰는 따로 뜬 보통 창.
   - 줄마다 앱 판단·색·선명도·정지 구간을 고르고 [이대로 작업] — 고른 대로만 작업, 이미 작업한 줄은 바꾼 줄만 다시
   - 줄을 누르면 편집 창이 그 컷 연결 1.5초 앞으로 (cl_goto)
   - ✕로 닫으면 창은 아주 닫힌다(중간본 30). 고친 칸은 프로그램(cl_save)에 남겨 두었다가 다시 열 때 채운다. [되돌리기]로 처음 상태로
   - 편집으로 바뀐 내용은 창이 보이는 동안 1.5초마다, 그리고 편집 창 알림이 오면 바로 다시 읽는다 */
(() => {
"use strict";
const $ = id => document.getElementById(id);
const DEV = location.search.includes("dev");
async function call(name, args) {
  if (DEV) {
    const r = await fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) });
    return r.json();
  }
  return window.pywebview.api[name](...args);
}
const api = new Proxy({}, { get: (_, name) => (...args) => call(name, args) });
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const KIND_NAME = { cont: "이어짐", shot: "다른 숏", trans: "전환 효과" };
function seamWarn(x, kind, color) {     // 편집 창과 같은 안내 (앱이 확실하게 본 판단과 크게 다른 선택)
  if (!x.amb && x.prog && kind !== x.prog) {
    if (kind === "cont") return `앱은 '${KIND_NAME[x.prog]}'으로 봤습니다 — 화면 차이가 커서 이어지지 않을 수 있습니다. 안 되면 원본대로 붙이고, 디졸브·모핑은 자동으로 쓰지 않습니다.`;
    if (x.prog === "cont") return "앱은 '이어짐'으로 봤습니다 — 이어서 생성한 영상이면 겹친 동작이 남을 수 있습니다.";
  }
  if (kind === "trans" && color) return "흰·검은 전환 화면까지 색이 바뀔 수 있습니다.";
  return "";
}

const C = { rows: [], sig: "", edits: {}, cur: null, open: false, onlyPend: false, busyGo: false };
const keyOf = x => x.left + "|" + x.right;
const base = x => ({ kind: x.kind, color: !!x.color, sharp: !!x.sharp,
  still: Object.fromEntries(Object.entries(x.still || {}).filter(([, v]) => v).map(([sd, v]) => [sd, v.choice || "keep"])) });
const pick = x => { const b = base(x), e = C.edits[keyOf(x)] || {}; return { ...b, ...e, still: { ...b.still, ...(e.still || {}) } }; };
const DEV_KEEP = /[?&]keep\b/.test(location.search);   // 시험: 닫지 않고 남김
let saveT = 0;
const saveEdits = () => { clearTimeout(saveT); saveT = setTimeout(() => api.cl_save(C.edits), 150); };   // 창을 닫아도 남게
const differs = (x, p) => { const b = base(x); return p.kind !== b.kind || p.color !== b.color || p.sharp !== b.sharp
  || Object.entries(p.still).some(([sd, v]) => v !== b.still[sd]); };

function stillCell(x, i, p) {
  const out = [];
  for (const [side, name] of [["a", "앞 끝"], ["b", "뒤 시작"]]) {
    const st = x.still && x.still[side];
    if (!st) continue;
    const c = p.still[side] || "keep";
    out.push(`<label class="stl">${name} 정지 ${st.sec}초 <select data-i="${i}" data-still="${side}"${x.busy ? " disabled" : ""}>
      <option value="keep"${c === "keep" ? " selected" : ""}>그대로</option><option value="cut"${c === "cut" ? " selected" : ""}>줄이기${st.cut ? ` (${st.cut}초)` : ""}</option></select></label>`);
  }
  return out.join("") || `<span class="dim">없음</span>`;
}
// 선명도 차이를 말로 (숫자는 괄호에 작게): 1.3배 미만 조금 · 1.8배 미만 꽤 · 그 이상 많이
function sharpWords(si, who) {
  const g = (si && si.gain) || 0;
  if (g < 0.05) return "선명도 차이 거의 없음";
  const r = 1 + g, lv = r < 1.3 ? "조금 더" : r < 1.8 ? "꽤" : "많이";
  return `${who} ${si.by === "얼굴" ? "얼굴" : "인물"}이 ${lv} 흐림 (약 ${r.toFixed(1)}배)`;
}
function sharpCell(x, i, on) {
  const si = x.sharp_info, g = si ? (si.gain || 0) : null;
  const none = g !== null && g < 0.05 && !on;
  const txt = g === null ? "잰 값 없음" : sharpWords(si, "뒤 컷");
  return `<label><input type="checkbox" data-i="${i}" data-k="sharp"${on ? " checked" : ""}${x.busy || none ? " disabled" : ""}> 맞춤</label>
    <div class="dim">${esc(txt)}</div>`;
}
function stateOf(x) {
  const ai = x.ai ? `<div class="st ai" data-st="${x.ai.state}">${esc(x.ai.text)}</div>` : "";
  if (x.busy) return `<div class="st busy">작업 중…</div>${x.ai && x.ai.state === "fix" ? ai : ""}`;
  if (x.done) return `<div class="st done">작업 끝 · ${esc(x.state)}</div>${ai}`;
  return `<div class="st pend">확인 전${C.cur === keyOf(x) ? " · 보는 중" : ""}</div>`;
}
function render() {
  const rows = C.rows;
  const npend = rows.filter(x => !x.done && !x.busy).length, nbusy = rows.filter(x => x.busy).length, ndone = rows.filter(x => x.done && !x.busy).length;
  $("clTotal").textContent = rows.length;
  $("clPend").hidden = !npend; $("clPend").textContent = `확인 전 ${npend}곳`;
  $("clBusy").hidden = !nbusy; $("clBusy").textContent = `작업 중 ${nbusy}곳`;
  $("clDone").hidden = !ndone; $("clDone").textContent = `작업 끝 ${ndone}곳`;
  $("clEmpty").hidden = !!rows.length; $("clTable").hidden = !rows.length;
  $("clBody").innerHTML = rows.map((x, i) => {
    if (C.onlyPend && (x.done || x.busy)) return "";
    const p = pick(x), w = x.ready ? seamWarn(x, p.kind, p.color) : "";
    return `<tr data-row="${i}" class="${x.amb ? "amb" : ""}${x.ready ? "" : " wait"}${x.done ? " done" : " pend"}${C.cur === keyOf(x) ? " cur" : ""}${x.ready && differs(x, p) ? " chg" : ""}">
      <td>${i + 1}</td>
      <td><div>${esc(x.names[0])}</div><div class="dim">→ ${esc(x.names[1])}</div>${stateOf(x)}</td>
      <td>${x.ready ? `<select data-i="${i}" data-k="kind"${x.busy ? " disabled" : ""}>${["cont", "shot", "trans"].map(k => `<option value="${k}"${k === p.kind ? " selected" : ""}>${KIND_NAME[k]}${k === x.prog ? " (앱 판단)" : ""}</option>`).join("")}</select>`
                    : `<span class="dim">분석 중…</span>`}
        <div class="rowWarn"${w ? "" : " hidden"}>${esc(w)}</div></td>
      <td>${x.ready ? `<label><input type="checkbox" data-i="${i}" data-k="color"${p.color ? " checked" : ""}${x.busy ? " disabled" : ""}> 맞춤</label>
        ${x.dcol != null ? `<div class="dim">색 차이 ${x.dcol}</div>` : ""}` : ""}</td>
      <td>${x.ready ? sharpCell(x, i, p.sharp) : ""}</td>
      <td>${x.ready ? stillCell(x, i, p) : ""}</td></tr>`;
  }).join("");
  const nchg = rows.filter(x => x.ready && !x.busy && differs(x, pick(x))).length;
  $("clChg").textContent = nchg ? `바꾼 줄 ${nchg}곳` : "";
  $("clReset").disabled = !nchg;
  $("clGo").disabled = C.busyGo || !rows.some(x => x.ready && !x.busy && (!x.done || differs(x, pick(x))));
  info();
}
function info() {                         // 누른 줄 하나만 쉽게 풀어서 (큰 글씨)
  const i = C.rows.findIndex(x => keyOf(x) === C.cur), x = C.rows[i];
  if (!x) { $("clInfo").innerHTML = C.rows.length ? "줄을 누르면 편집 창이 그 컷 연결 자리로 가고, 여기에 그 자리 설명이 나옵니다." : ""; return; }
  if (!x.ready) { $("clInfo").innerHTML = `<b>${i + 1}번 · ${esc(x.names[0])} → ${esc(x.names[1])}</b>: 아직 분석 중입니다.`; return; }
  const p = pick(x), out = [`<b>${i + 1}번 · ${esc(x.names[0])} → ${esc(x.names[1])}</b>${x.why ? ": " + esc(x.why) : ""}`];
  out.push(p.kind === "cont" ? "이어짐: 이어지는 자리를 찾아 바로 붙입니다" + (p.color ? " (색 맞춤: 색도 이어지게)." : ".")
    : `${KIND_NAME[p.kind]}: 자르지 않고 그냥 붙입니다` + (p.color ? " (색 맞춤: 색감만 맞춤)." : "."));
  if (p.sharp) out.push("선명도 맞춤: 뒤 컷을 앞 컷만큼 또렷하게 맞춥니다" + (p.kind === "cont" ? " (처리 구간이 끝난 뒤 1초 동안 서서히)." : "."));
  if (x.still && (x.still.a || x.still.b)) out.push("정지 구간: '줄이기'면 멈춘 부분을 겹쳐 줄이고, '그대로'면 정지 화면을 남기고 이어지는 자리에서 바로 붙입니다.");
  const w = seamWarn(x, p.kind, p.color);
  if (w) out.push(`<span class="w">${esc(w)}</span>`);
  if (x.ai && x.ai.state === "bad") out.push(`<span class="w">${esc(x.ai.text)}</span> — 편집으로 다 고치지 못한 자리입니다. 재생해 보고 그대로 둘지, 다른 방법으로 바꿀지 정하면 됩니다.`);
  else if (x.ai && x.ai.state === "check") out.push(`<span class="w">${esc(x.ai.text)}</span>`);
  if (x.done) out.push(`지금: ${esc(x.state)} — 바꾸고 [이대로 작업]을 누르면 이 줄만 다시 작업합니다.`);
  $("clInfo").innerHTML = out.join("<br>");
}
async function load(force) {
  const r = await api.seam_table(true);
  if (!r || !r.rows) return;
  const sig = JSON.stringify(r.rows);
  if (sig === C.sig && !force) return;
  C.sig = sig; C.rows = r.rows;
  const keys = new Set(C.rows.map(keyOf));
  const before = JSON.stringify(C.edits);
  for (const k of Object.keys(C.edits)) if (!keys.has(k)) delete C.edits[k];      // 사라진 자리의 고친 칸은 버림
  for (const x of C.rows) { const k = keyOf(x); if (C.edits[k] && !differs(x, pick(x))) delete C.edits[k]; }
  if (JSON.stringify(C.edits) !== before) saveEdits();
  if (C.cur && !keys.has(C.cur)) C.cur = null;
  if (C.picking) { C.later = true; return; }          // 목록을 펼쳐 고르는 중엔 다시 그리지 않음 (고르면 바로 그림)
  render();
}
function goRow(i, scroll) {
  const x = C.rows[i]; if (!x) return;
  C.cur = keyOf(x); render();
  api.cl_goto(x.at, `${i + 1}번 컷 연결 자리입니다 — Space로 재생`);
  if (scroll) { const tr = $("clBody").querySelector(`tr[data-row="${i}"]`); if (tr) tr.scrollIntoView({ block: "center" }); }
}
$("clBody").addEventListener("mousedown", e => { if (e.target.closest("select")) C.picking = true; });
$("clBody").addEventListener("focusout", e => { if (e.target.closest("select") && C.picking) { C.picking = false; if (C.later) { C.later = false; render(); } } });
$("clBody").addEventListener("change", e => {
  C.picking = false; C.later = false;
  const el = e.target, i = +el.dataset.i, x = C.rows[i]; if (!x) return;
  const k = keyOf(x), ed = C.edits[k] = C.edits[k] || {};
  if (el.dataset.still) ed.still = { ...(ed.still || {}), [el.dataset.still]: el.value };
  else if (el.dataset.k === "kind") ed.kind = el.value;
  else ed[el.dataset.k] = el.checked;
  if (!differs(x, pick(x))) delete C.edits[k];
  saveEdits();
  C.cur = k; render();
});
$("clBody").addEventListener("click", e => {
  if (e.target.closest("input,select,label,button,option")) return;
  const tr = e.target.closest("tr[data-row]"); if (tr) goRow(+tr.dataset.row);
});
$("clOnlyPend").addEventListener("change", e => { C.onlyPend = e.target.checked; render(); });
$("clReset").addEventListener("click", () => { C.edits = {}; saveEdits(); render(); });
$("clGo").addEventListener("click", async () => {
  const send = [], warns = [];
  C.rows.forEach((x, i) => {
    if (!x.ready || x.busy) return;
    const p = pick(x);
    if (x.done && !differs(x, p)) return;
    send.push(Object.assign({ left: x.left, right: x.right, redo: x.done }, p));
    const w = seamWarn(x, p.kind, p.color); if (w) warns.push(`${i + 1}번: ${w}`);
  });
  if (!send.length) return;
  if (warns.length && !(await confirmWarn(warns))) return;
  C.busyGo = true; render();
  const r = await api.seam_confirm(send);
  C.busyGo = false;
  if (r && !r.error) {
    for (const s of send) delete C.edits[s.left + "|" + s.right];
    await api.cl_save(C.edits);
    await api.cl_applied("", !DEV_KEEP);          // 이대로 작업 → 창을 닫는다 (다시 보려면 컷 체크리스트 버튼)
    if (!DEV_KEEP) return;
  }
  else if (r && r.error) $("clInfo").innerHTML = `<span class="w">${esc(r.error)}</span>`;
  load(true);
});
function confirmWarn(warns) {
  return new Promise(res => {
    const a = $("clAsk");
    a.innerHTML = `<b>앱 판단과 다르게 고른 곳이 ${warns.length}곳 있습니다.</b><div class="dim">${warns.map(esc).join("<br>")}</div>
      <div class="btns"><button data-a="back">다시 보기</button><button data-a="go" class="primary">이대로 작업</button></div>`;
    a.hidden = false;
    a.onclick = e => { const b = e.target.closest("[data-a]"); if (!b) return; a.hidden = true; a.onclick = null; res(b.dataset.a === "go"); };
  });
}
function focusRow(focus, first) {
  if (focus) { const i = C.rows.findIndex(x => x.left === focus[0] && x.right === focus[1]); if (i >= 0) goRow(i, true); }
  else if (first) { const i = C.rows.findIndex(x => x.ready && !x.done && !x.busy); if (i >= 0) goRow(i, true); }
}
function onEvent(e) {
  if (e.type === "cl") {
    if (e.open) load(true).then(() => focusRow(e.focus, e.first));
  } else if (["seams", "seam_table", "refresh", "tasks"].includes(e.type)) {
    clearTimeout(C.lt); C.lt = setTimeout(() => load(), e.type === "tasks" ? 400 : 60);
  }
}
window.nfc = { onEvent };
window.__clState = C;
setInterval(() => { if (document.visibilityState === "visible") load(); }, 1500);
async function start() {             // 새로 뜬 창: 남겨 둔 고친 칸을 채우고, 열면서 고를 줄로
  const st = await api.cl_state();
  if (st && st.edits) C.edits = st.edits;
  await load(true);
  if (st) focusRow(st.focus, st.first);
  if (DEV) { const es = new EventSource("/events"); es.onmessage = m => onEvent(JSON.parse(m.data)); }
}
if (DEV) start(); else window.addEventListener("pywebviewready", start);
})();
