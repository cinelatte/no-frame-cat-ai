/* 그래픽 그리기 (중간본 62): 글자 · 말풍선 · 화살표 · 도형 · 이동 경로.
   미리 보기, 타임라인 그림, 내보내기가 모두 이 파일 하나로 그린다. 좌표는 캔버스 픽셀, 시간은 틱.
   state(g, clip, t) → 그 순간의 모습(숫자만), draw(ctx, g, state) → 그리기, box(g) → 그림이 벗어나지 않는 네모, fit(g) → 차지하는 네모 */
"use strict";
window.NFCGfx = (() => {
const TPS = 705600000, FONT = "NFC Sans";
const meas = document.createElement("canvas").getContext("2d");
const num = (v, d) => Number.isFinite(v) ? v : d, clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// ── 글자 ────────────────────────────────────────────────
function fontOf(g, size) { return `${g.it ? "italic " : ""}${g.b ? 700 : 400} ${size}px "${(g.font || FONT).replace(/["\\]/g, "")}", "NFC Sans", sans-serif`; }
function setFont(x, g, size) { x.font = fontOf(g, size); x.letterSpacing = `${num(g.ls, 0) * size / 100}px`; x.textBaseline = "alphabetic"; }
function wrapLines(x, text, max) {                         // 띄어쓰기에서 줄을 바꾸고, 한 낱말이 너무 길면 글자에서
  const out = [];
  for (const para of String(text).split("\n")) {
    if (!max) { out.push(para); continue; }
    let line = "";
    for (const w of para.split(/(?<= )/)) {
      if (x.measureText((line + w).trimEnd()).width <= max) { line += w; continue; }
      if (line) { out.push(line.trimEnd()); line = ""; }
      let part = "";
      for (const ch of w) { if (part && x.measureText(part + ch).width > max) { out.push(part); part = ""; } part += ch; }
      line = part;
    }
    out.push(line.trimEnd());
  }
  return out;
}
function layText(g, size, max) {                          // 줄마다 글과 너비, 전체 크기
  setFont(meas, g, size);
  const m = meas.measureText("가Hg"), up = m.fontBoundingBoxAscent, dn = m.fontBoundingBoxDescent;
  const lines = wrapLines(meas, g.text || "", max).map(t => ({ t, w: t ? meas.measureText(t).width : 0 })), lh = size * num(g.lh, 1.25);
  return { size, lines, lh, up, dn, w: Math.max(1, ...lines.map(l => l.w)), h: lh * lines.length };
}
const padOf = g => g.bg || g.bw ? num(g.pad, 20) : num(g.pad0, 0);
function textLay(g) {
  if (g.type === "text") return layText(g, g.size, num(g.wrap, 0) ? Math.max(g.size, g.wrap) : 0);
  const p = num(g.pad, 20), inset = g.shape === "ellipse" ? .146 : g.shape === "tri" ? .25 : 0;      // 도형·말풍선: 상자 안에 들어올 때까지 글자를 줄인다
  const w = Math.max(8, g.box.w * (1 - 2 * inset) - 2 * p), h = Math.max(8, g.box.h * (g.shape === "tri" ? .5 : 1 - 2 * inset) - 2 * p);
  let s = g.size, L = layText(g, s, w);
  for (let i = 0; i < 40 && s > 6 && (L.h > h || L.w > w + 1); i++) { s = Math.max(6, s * .94); L = layText(g, s, w); }
  return L;
}
function fit(g) {                                         // 차지하는 네모 (글자는 내용에 맞춰 크기가 정해진다)
  if (g.type === "text") { const L = textLay(g), p = padOf(g); return { x: g.box.x, y: g.box.y, w: Math.ceil(Math.max(L.w, num(g.wide, 0)) + 2 * p), h: Math.ceil(L.h + 2 * p) }; }      // wide: 옆 점을 끌어 정한 너비
  if (g.pts) {
    const xs = g.pts.map(p => p.x), ys = g.pts.map(p => p.y), x = Math.min(...xs), y = Math.min(...ys);
    return { x, y, w: Math.max(1, Math.max(...xs) - x), h: Math.max(1, Math.max(...ys) - y) };
  }
  return { ...g.box };
}
function refit(g) {                                       // 글이나 글꼴이 바뀐 뒤: 맞춤 쪽(왼쪽·가운데·오른쪽)을 붙박아 두고 네모를 새로
  if (g.type !== "text") return g;
  const was = g.box, b = fit(g), k = g.align === "l" ? 0 : g.align === "r" ? 1 : .5;
  return { ...g, box: { x: Math.round(was.x + (was.w - b.w) * k), y: Math.round(was.y), w: b.w, h: b.h } };
}

// ── 선 ──────────────────────────────────────────────────
function polyline(g) {                                    // 점들을 지나는 부드러운 선을 잘게 나눈 것 [x, y, 길이] 와 점마다의 길이
  const p = g.pts, out = [[p[0].x, p[0].y, 0]], at = [0];
  for (let i = 0; i < p.length - 1; i++) {
    const a = p[i], b = p[i + 1], q = p[i - 1] || a, r = p[i + 2] || b, n = g.curve === false || p.length < 3 ? 1 : 24;
    const d = Math.hypot(b.x - a.x, b.y - a.y), T = (u, v, w) => { const s = Math.hypot(w.x - u.x, w.y - u.y) || 1, k = .5 * Math.min(1, 2 * d / s); return [(w.x - u.x) * k, (w.y - u.y) * k]; };
    const t0 = i ? T(q, a, b) : [b.x - a.x, b.y - a.y].map(v => v * .5), t1 = i < p.length - 2 ? T(a, b, r) : [b.x - a.x, b.y - a.y].map(v => v * .5);
    for (let k = 1; k <= n; k++) {
      const s = k / n, h1 = 2 * s ** 3 - 3 * s * s + 1, h2 = s ** 3 - 2 * s * s + s, h3 = 3 * s * s - 2 * s ** 3, h4 = s ** 3 - s * s;
      const x = n === 1 ? b.x : h1 * a.x + h2 * t0[0] + h3 * b.x + h4 * t1[0], y = n === 1 ? b.y : h1 * a.y + h2 * t0[1] + h3 * b.y + h4 * t1[1], e = out[out.length - 1];
      out.push([x, y, e[2] + Math.hypot(x - e[0], y - e[1])]);
    }
    at.push(out[out.length - 1][2]);
  }
  return { pts: out, at, len: out[out.length - 1][2] };
}
function cutLine(L, a, b) {                               // 길이 a부터 b까지만
  const out = [], P = L.pts, lerp = (i, d) => { const p = P[i - 1], q = P[i], k = q[2] > p[2] ? (d - p[2]) / (q[2] - p[2]) : 0; return [p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k, d]; };
  for (let i = 1; i < P.length; i++) {
    if (P[i][2] < a || P[i - 1][2] > b) continue;
    if (!out.length) out.push(lerp(i, Math.max(a, P[i - 1][2])));
    out.push(P[i][2] <= b ? P[i] : lerp(i, b));
  }
  return out;
}
function nodes(g) { return g.pts.map((p, i) => i).filter(i => i === 0 || i === g.pts.length - 1 || g.pts[i].stop); }
function routeTimes(g, srcIn, dur) {                      // nfcore/gfx.py의 times와 같은 계산
  const p = g.pts, ns = nodes(g), far = [0];
  for (let i = 1; i < p.length; i++) far.push(far[i - 1] + Math.hypot(p[i].x - p[i - 1].x, p[i].y - p[i - 1].y));
  const out = ns.map(i => p[i].at === undefined || p[i].at === null ? null : p[i].at - srcIn), n = out.length;
  if (out[0] === null) out[0] = 0;
  if (out[n - 1] === null) {
    const end = num(((g.fx || {}).out || {}).d, 0) * TPS, last = Math.max(...out.filter(x => x !== null)), t = dur - Math.min(TPS, dur * .12) - end;
    out[n - 1] = t > last ? t : last + Math.max(dur - last, TPS) * .5;
  }
  for (let k = 0; k < n - 1;) {
    let j = k + 1; while (out[j] === null) j++;
    const d0 = far[ns[k]], d1 = far[ns[j]];
    for (let x = k + 1; x < j; x++) out[x] = out[k] + (out[j] - out[k]) * (d1 > d0 ? (far[ns[x]] - d0) / (d1 - d0) : (x - k) / (j - k));
    k = j;
  }
  for (let x = 1; x < n; x++) out[x] = Math.max(out[x], out[x - 1] + TPS / 24);
  return out;
}

// ── 시간 → 모습 ─────────────────────────────────────────
const out3 = p => 1 - (1 - p) ** 3, r2 = v => Math.round(v * 100) / 100;
function fxLens(g, dur) {                                 // 나타남·사라짐 길이(초). 클립이 짧으면 함께 줄인다
  const f = g.fx || {}, D = dur / TPS, a = f.in ? num(f.in.d, .5) : 0, b = f.out ? num(f.out.d, .5) : 0, k = a + b > D ? D / (a + b) : 1;
  return [a * k, b * k];
}
function chars(g) { return [...String(g.text || "").replace(/\n/g, "")].length; }
function state(g, clip, t) {
  const s = { a: 1, dx: 0, dy: 0, k: 1, rv: null, ch: null }, f = g.fx || {}, D = clip.dur / TPS, u = clamp((t - clip.start) / TPS, 0, D), [li, lo] = fxLens(g, clip.dur);
  const one = (x, p, dir) => {                            // p: 0 안 보임 → 1 다 보임
    if (!x || p >= 1) return;
    p = Math.max(0, p); const e = out3(p), far = num(x.dist, 120);
    const [vx, vy] = { l: [-1, 0], r: [1, 0], u: [0, -1], d: [0, 1] }[x.dir] || [-1, 0];
    if (x.k === "fade") s.a *= p;
    else if (x.k === "type" && g.type !== "arrow" && chars(g)) s.ch = Math.floor(p * chars(g) + 1e-6);
    else if (x.k === "type" || x.k === "reveal") s.rv = { d: x.dir || "l", p: r2(1000 * (1 - (1 - p) ** 2)) / 1000, out: dir < 0 };
    else if (x.k === "slide") { s.dx += vx * far * (1 - e); s.dy += vy * far * (1 - e); s.a *= Math.min(1, p * 2); }
    else if (x.k === "grow") { s.k *= .3 + .7 * e; s.a *= Math.min(1, p * 2.5); }
  };
  if (li) one(f.in, u / li, 1);
  if (lo) one(f.out, (D - u) / lo, -1);
  if (f.loop && f.loop.k === "drift") {
    const w = 2 * Math.PI / Math.max(.5, num(f.loop.sec, 5)), q = u + num(f.loop.ph, 0), amp = num(f.loop.amp, 8);
    s.dx += amp * Math.sin(w * q) * .6; s.dy += amp * Math.sin(w * q * .73 + 1.1);
  }
  s.a = r2(s.a * 1000) / 1000; s.dx = r2(s.dx); s.dy = r2(s.dy); s.k = Math.round(s.k * 2000) / 2000;
  if (g.type === "route") {
    if (g.anim === false) { s.go = -1; s.dots = nodes(g).map(() => 1); return s; }
    const ns = nodes(g), T = routeTimes(g, clip.src_in || 0, clip.dur).map(x => x / TPS), L = polyline(g), hold = num(g.hold, .5);
    let go = 0;
    for (let i = 0; i < ns.length - 1; i++) {
      const leave = T[i] + (i ? Math.min(hold, .7 * (T[i + 1] - T[i])) : 0), p = clamp((u - leave) / (T[i + 1] - leave), 0, 1);
      if (u >= leave) go = L.at[ns[i]] + (L.at[ns[i + 1]] - L.at[ns[i]]) * (hold && g.ease !== false ? p * p * (3 - 2 * p) : p);
    }
    s.go = r2(Math.min(go, L.len));
    s.dots = ns.map((n, i) => r2(clamp(i ? (u - T[i]) / .35 : T[0] < 0 ? 1 : (u - T[0]) / .35 + .01, 0, 1)));
  }
  return s;
}

// ── 그리기 ──────────────────────────────────────────────
function rgba(hex, a) { const n = parseInt(String(hex || "#000000").slice(1), 16); return `rgba(${n >> 16 & 255},${n >> 8 & 255},${n & 255},${a})`; }
function shapePath(g) {
  const p = new Path2D(), { x, y, w, h } = g.box, s = g.shape || "round";
  if (s === "ellipse") p.ellipse(x + w / 2, y + h / 2, w / 2, h / 2, 0, 0, Math.PI * 2);
  else if (s === "tri") { p.moveTo(x + w / 2, y); p.lineTo(x + w, y + h); p.lineTo(x, y + h); p.closePath(); }
  else p.roundRect(x, y, w, h, s === "round" ? Math.min(num(g.r, 18), w / 2, h / 2) : 0);
  return p;
}
function tailPath(g) {                                    // 말풍선 꼬리: 가운데에서 끝점 쪽으로, 상자 테두리 안쪽에서 시작하는 세모
  if (!g.tail) return null;
  const { x, y, w, h } = g.box, cx = x + w / 2, cy = y + h / 2, dx = g.tail.x - cx, dy = g.tail.y - cy;
  if (Math.abs(dx) < w / 2 && Math.abs(dy) < h / 2) return null;                                     // 끝점이 상자 안이면 꼬리 없음
  const k = 1 / Math.max(Math.abs(dx) / (w / 2), Math.abs(dy) / (h / 2)), side = Math.abs(dx) / w > Math.abs(dy) / h;
  let bx = cx + dx * k, by = cy + dy * k; const half = clamp(Math.min(w, h) * .18, 8, 46), rr = g.shape === "round" ? num(g.r, 18) : 0;
  if (side) by = clamp(by, y + Math.min(h / 2, half + rr), y + h - Math.min(h / 2, half + rr)); else bx = clamp(bx, x + Math.min(w / 2, half + rr), x + w - Math.min(w / 2, half + rr));
  if (g.shape === "ellipse") { const a = Math.atan2(dy / h, dx / w); bx = cx + Math.cos(a) * w * .44; by = cy + Math.sin(a) * h * .44; }
  const n = Math.hypot(g.tail.x - cx, g.tail.y - cy) || 1, px = g.shape === "ellipse" ? -dy / n : side ? 0 : 1, py = g.shape === "ellipse" ? dx / n : side ? 1 : 0, ix = (cx - bx) * .12, iy = (cy - by) * .12;
  const p = new Path2D(); p.moveTo(bx + px * half + ix, by + py * half + iy); p.lineTo(g.tail.x, g.tail.y); p.lineTo(bx - px * half + ix, by - py * half + iy); p.closePath();
  return p;
}
function layer(ctx, paint) {                              // 같은 크기의 종이에 따로 그려서 얹는다 (겹친 곳이 두 번 칠해지지 않게)
  const c = new OffscreenCanvas(ctx.canvas.width, ctx.canvas.height), x = c.getContext("2d");
  x.setTransform(ctx.getTransform()); paint(x);
  ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.drawImage(c, 0, 0); ctx.restore();
}
function shadowOn(ctx, g) {                               // 그림자 크기는 화면 배율을 따라간다 (shadowBlur는 변환을 타지 않는다)
  if (!g.sh) return; const k = ctx.getTransform().a, q = num(g.sh, 0) / 100;
  ctx.shadowColor = `rgba(0,0,0,${.35 + .55 * q})`; ctx.shadowBlur = (4 + 22 * q) * k; ctx.shadowOffsetX = (1 + 4 * q) * k; ctx.shadowOffsetY = (2 + 6 * q) * k;
}
function drawBody(ctx, g, paths, a) {                     // 상자: 칠 + 바깥 테두리
  const fill = num(g.bgA, 100) / 100 * (g.bg ? 1 : 0);
  layer(ctx, x => {
    shadowOn(x, g);
    if (fill || g.bw) layer(x, y => {
      y.lineJoin = "round";
      if (g.bw) { y.strokeStyle = g.bc || "#ffffff"; y.lineWidth = 2 * g.bw; for (const p of paths) y.stroke(p); y.globalCompositeOperation = "destination-out"; y.fillStyle = "#000"; for (const p of paths) y.fill(p); y.globalCompositeOperation = "source-over"; }
      if (fill) layer(y, z => { z.fillStyle = g.bg; for (const p of paths) z.fill(p); z.globalCompositeOperation = "destination-in"; z.fillStyle = `rgba(0,0,0,${fill})`; z.save(); z.setTransform(1, 0, 0, 1, 0, 0); z.fillRect(0, 0, z.canvas.width, z.canvas.height); z.restore(); });
    });
  });
}
function drawText(ctx, g, L, area, ch, shadow) {
  let left = ch === null || ch === undefined ? Infinity : ch, y = area.y + (area.h - L.h) * (g.va === "t" ? 0 : g.va === "b" ? 1 : .5);
  setFont(ctx, g, L.size);
  const rows = L.lines.map(l => {
    const t = [...l.t], n = Math.min(t.length, left); left -= n;
    const x = area.x + (g.align === "l" ? 0 : g.align === "r" ? area.w - l.w : (area.w - l.w) / 2), r = { t: t.slice(0, n).join(""), x, y: y + (L.lh - (L.up + L.dn)) / 2 + L.up, w: l.w };
    y += L.lh; return r;
  }).filter(r => r.t);
  ctx.save(); ctx.lineJoin = "round"; ctx.textAlign = "left";
  if (shadow) shadowOn(ctx, g);
  if (g.ow) { ctx.strokeStyle = g.oc || "#000000"; ctx.lineWidth = 2 * g.ow; for (const r of rows) ctx.strokeText(r.t, r.x, r.y); ctx.shadowColor = "transparent"; }
  ctx.fillStyle = g.color || "#ffffff"; for (const r of rows) ctx.fillText(r.t, r.x, r.y);
  ctx.restore();
}
function trace(ctx, pts) { ctx.beginPath(); pts.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); }
function headPath(pts, end, w, size) {                    // 화살촉: 선 끝 방향으로
  const P = end ? pts : [...pts].reverse(), tip = P[P.length - 1], L = w * 2.2 + size; let i = P.length - 2;
  while (i > 0 && Math.hypot(tip[0] - P[i][0], tip[1] - P[i][1]) < L * .8) i--;
  const a = Math.atan2(tip[1] - P[i][1], tip[0] - P[i][0]), h = L * .52, c = Math.cos(a), s = Math.sin(a), p = new Path2D();
  const tx = tip[0] + c * w * .5, ty = tip[1] + s * w * .5;
  p.moveTo(tx, ty); p.lineTo(tx - c * L - s * h, ty - s * L + c * h); p.lineTo(tx - c * L * .78, ty - s * L * .78); p.lineTo(tx - c * L + s * h, ty - s * L - c * h); p.closePath();
  return { p, back: L * .7 };
}
function strokeLine(ctx, g, pts, heads) {                 // 테두리(밝은 장면에서도 보이게)를 먼저, 그 위에 선
  if (pts.length < 2) return;
  const w = num(g.w, 8), size = num(g.hs, 14), hd = heads.map(e => headPath(pts, e, w, size));
  let body = pts; const total = pts[pts.length - 1][2] - pts[0][2];
  if (hd.length) { const back = Math.min(hd[0].back, total * .9), a = heads.includes(false) ? back : 0, b = heads.includes(true) ? back : 0; body = cutLine({ pts }, pts[0][2] + a, pts[pts.length - 1][2] - b); }
  layer(ctx, x => {
    shadowOn(x, g);
    layer(x, y => {
      y.lineJoin = "round"; y.lineCap = g.dash ? "butt" : "round";
      const dash = () => y.setLineDash(g.dash === "dot" ? [w * .01, w * 2] : g.dash ? [w * 2.6, w * 1.7] : []);
      if (g.dash === "dot") y.lineCap = "round";
      if (g.ow) { y.strokeStyle = y.fillStyle = g.oc || "#000000"; y.lineWidth = w + 2 * g.ow; dash(); trace(y, body); y.stroke(); y.setLineDash([]); y.lineWidth = 2 * g.ow; for (const h of hd) { y.stroke(h.p); y.fill(h.p); } }
      y.strokeStyle = y.fillStyle = g.color || "#ff4b3e"; y.lineWidth = w; dash(); trace(y, body); y.stroke(); y.setLineDash([]); for (const h of hd) y.fill(h.p);
    });
  });
}
function nameLay(g, p) {                                  // 도착지 이름 자리: 점의 오른쪽(기본)·왼쪽·위·아래
  const q = { text: p.name, font: g.font, b: g.b !== false, it: g.it, size: num(g.ns, 34), align: "l", color: g.nc || "#ffffff", ow: Math.max(2, num(g.ns, 34) * .07), oc: "#000000", lh: 1.15 };
  const L = layText(q, q.size, 0), d = num(g.dr, 11) + 12, side = p.side || g.side || "r";
  const at = { r: [d, -L.h / 2], l: [-d - L.w, -L.h / 2], u: [-L.w / 2, -d - L.h + 6], d: [-L.w / 2, d - 4] }[side];
  return { q, L, area: { x: p.x + at[0], y: p.y + at[1], w: L.w, h: L.h } };
}
function drawRoute(ctx, g, s) {
  const L = polyline(g), ns = nodes(g), len = s.go < 0 ? L.len : s.go, dr = num(g.dr, 11), pts = len > .5 ? cutLine(L, 0, len) : [];
  const moving = s.go >= 0 && len > .5 && len < L.len - .01, head = g.head || "dot";
  strokeLine(ctx, { ...g, hs: num(g.hs, 10) }, pts, head === "arrow" && len > num(g.w, 8) * 4 ? [true] : []);
  const pop = q => q >= 1 ? 1 : g.pop === "fade" || g.pop === "none" ? 1 : q < .5 ? 1.5 * q * 2 : 1.5 - (q - .5), seen = q => q <= 0 ? 0 : g.pop === "fade" ? q : 1;
  const dot = (x, y, r, a) => { ctx.save(); ctx.globalAlpha *= a; shadowOn(ctx, g); ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fillStyle = g.color || "#ff4b3e"; ctx.fill(); ctx.shadowColor = "transparent"; ctx.beginPath(); ctx.arc(x, y, r * .62, 0, 7); ctx.fillStyle = g.dc || "#ffffff"; ctx.fill(); ctx.restore(); };
  if (moving && head === "dot") { const e = pts[pts.length - 1]; ctx.save(); if (g.ow) { ctx.beginPath(); ctx.arc(e[0], e[1], dr * .8 + g.ow, 0, 7); ctx.fillStyle = g.oc || "#000000"; ctx.fill(); } ctx.beginPath(); ctx.arc(e[0], e[1], dr * .8, 0, 7); ctx.fillStyle = g.color || "#ff4b3e"; ctx.fill(); ctx.restore(); }
  ns.forEach((i, k) => {
    const p = g.pts[i], q = s.dots[k]; if (q <= 0) return;
    if (i === 0 || p.stop) dot(p.x, p.y, dr * pop(q), seen(q));
    if (p.name) { const N = nameLay(g, p); ctx.save(); ctx.globalAlpha *= Math.min(1, q); drawText(ctx, N.q, N.L, N.area, null, false); ctx.restore(); }
  });
}
function draw(ctx, g, s, o = {}) {                        // ctx는 캔버스 좌표로 맞춰 둔 것. o.noText: 글을 고치는 동안 글자는 빼고
  const b = fit(g), cx = b.x + b.w / 2, cy = b.y + b.h / 2, paint = x => {
    if (g.type === "route") return drawRoute(x, g, s);
    if (g.type === "arrow") {
      const L = polyline(g), heads = { end: [true], both: [true, false], none: [] }[g.head || "end"]; let a = 0, e = L.len;
      if (s.rv) { if (s.rv.d === "r") a = L.len * (1 - s.rv.p); else e = L.len * s.rv.p; }
      if (e - a > 1) strokeLine(x, g, cutLine(L, a, e), e - a < num(g.w, 8) * 3 ? [] : heads);
      return;
    }
    const L = textLay(g), p = g.type === "text" ? padOf(g) : 0, box = g.type === "text" ? b : g.box;
    if (g.type !== "text") drawBody(x, g, [shapePath(g), tailPath(g)].filter(Boolean));
    else if (g.bg || g.bw) drawBody(x, { ...g, box, shape: "round" }, [shapePath({ box, shape: "round", r: num(g.r, 8) })]);
    if (o.noText || !(g.text || "").trim()) return;
    const q = g.type === "text" ? { x: box.x + p, y: box.y + p, w: box.w - 2 * p, h: box.h - 2 * p } : (() => { const m = num(g.pad, 20), t = g.shape === "tri" ? box.h * .45 : 0; return { x: box.x + m, y: box.y + m + t, w: box.w - 2 * m, h: box.h - 2 * m - t }; })();
    drawText(x, g, L, q, s.ch, !(g.type !== "text" && g.bg) && !(g.type === "text" && g.bg));
  };
  const alpha = s.a * num(g.op, 100) / 100; if (alpha <= 0 || s.k <= 0) return;
  ctx.save(); ctx.translate(cx + s.dx, cy + s.dy); ctx.scale(s.k, s.k); ctx.translate(-cx, -cy);
  if (s.rv && g.type !== "arrow") {                       // 드러나기: 가려 둔 막이 걷히듯
    const m = box(g), { d, p } = s.rv, R = { l: [m.x, m.y, m.w * p, m.h], r: [m.x + m.w * (1 - p), m.y, m.w * p, m.h], u: [m.x, m.y, m.w, m.h * p], d: [m.x, m.y + m.h * (1 - p), m.w, m.h * p] }[d];
    ctx.beginPath(); ctx.rect(...R); ctx.clip();
  }
  if (alpha >= 1) paint(ctx);
  else layer2(ctx, alpha, paint);
  ctx.restore();
}
function layer2(ctx, a, paint) {
  const c = new OffscreenCanvas(ctx.canvas.width, ctx.canvas.height), x = c.getContext("2d"); x.setTransform(ctx.getTransform()); paint(x);
  ctx.globalAlpha = a; ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.drawImage(c, 0, 0); ctx.restore(); ctx.globalAlpha = 1;
}
function box(g) {                                         // 움직임 없이 그렸을 때 벗어나지 않는 네모
  let { x, y, w, h } = fit(g), x1 = x + w, y1 = y + h, m = 4 + (g.sh ? 44 : 0) + num(g.ow, 0) * 2;
  if (g.pts) {
    for (const p of polyline(g).pts) { x = Math.min(x, p[0]); y = Math.min(y, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]); }
    m += num(g.w, 8) * 2 + num(g.hs, 14) + (g.type === "route" ? num(g.dr, 11) * 1.6 : 0);
    if (g.type === "route") for (const p of g.pts) if (p.name) { const a = nameLay(g, p).area; x = Math.min(x, a.x - 8); y = Math.min(y, a.y - 8); x1 = Math.max(x1, a.x + a.w + 8); y1 = Math.max(y1, a.y + a.h + 8); }
  } else m += num(g.bw, 0) + num(g.size, 40) * .3;
  if (g.tail) { x = Math.min(x, g.tail.x); y = Math.min(y, g.tail.y); x1 = Math.max(x1, g.tail.x); y1 = Math.max(y1, g.tail.y); m += num(g.bw, 0) * 2; }
  return { x: Math.floor(x - m), y: Math.floor(y - m), w: Math.ceil(x1 - x + 2 * m), h: Math.ceil(y1 - y + 2 * m) };
}
function sweep(g) {                                       // 움직임까지 더한 네모
  const b = box(g), f = g.fx || {}; let m = f.loop ? num(f.loop.amp, 8) + 2 : 0, l = m, r = m, u = m, d = m;
  for (const x of [f.in, f.out]) if (x && x.k === "slide") { const q = num(x.dist, 120) + 2; if (x.dir === "r") r += q; else if (x.dir === "u") u += q; else if (x.dir === "d") d += q; else l += q; }
  return { x: b.x - l, y: b.y - u, w: b.w + l + r, h: b.h + u + d };
}
async function ready(g) {                                 // 글꼴이 준비된 뒤에 그린다
  try { await Promise.all([document.fonts.load(fontOf({ ...g, b: 0 }, 40), "가a"), document.fonts.load(fontOf({ ...g, b: 1 }, 40), "가a")]); } catch (e) { /* 깔린 글꼴은 바로 쓸 수 있다 */ }
}
// 한 클립을 장마다 그려서 보낸다. 재생 위치(job.from)부터 그리고, 그린 만큼씩 바로 보낸다 (합성 전에도 재생 화면에 얹을 수 있게).
// send(frames, order, box, done) → {stop} 이면 그만. order: 장마다 몇 번째 그림인지, 아직이면 -1
async function raster(job, send) {
  const g = job.gfx, clip = { start: 0, src_in: 0, dur: job.dur }, [cw, ch] = job.canvas, [vw, vh] = job.view, k = vw / cw; await ready(g);
  const s = sweep(g), lo = v => 2 * Math.floor(v * k / 2), up = v => 2 * Math.ceil(v * k / 2);      // 짝수 자리에 맞춘다 (영상은 색을 두 픽셀씩 묶어 담아서, 홀수면 색이 한 칸 밀린다)
  const x0 = clamp(lo(s.x), 0, vw), y0 = clamp(lo(s.y), 0, vh), x1 = clamp(up(s.x + s.w), 0, vw), y1 = clamp(up(s.y + s.h), 0, vh);
  const b = x1 - x0 < 2 || y1 - y0 < 2 ? { x: 0, y: 0, w: 2, h: 2 } : { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  const c = new OffscreenCanvas(b.w, b.h), x = c.getContext("2d"), seen = new Map(), order = new Array(job.n).fill(-1), from = clamp(job.from || 0, 0, job.n - 1);
  let pack = [], size = 0, at = performance.now(), wait = 120;
  for (let q = 0; q < job.n; q++) {
    const i = (from + q) % job.n, st = state(g, clip, i * job.frame), key = JSON.stringify(st);
    if (!seen.has(key)) {
      seen.set(key, seen.size);
      x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, b.w, b.h); x.setTransform(k, 0, 0, k, -b.x, -b.y); draw(x, g, st);
      const u8 = new Uint8Array(await (await c.convertToBlob({ type: "image/png" })).arrayBuffer());
      let t = ""; for (let j = 0; j < u8.length; j += 32768) t += String.fromCharCode.apply(null, u8.subarray(j, j + 32768));
      t = btoa(t); pack.push(t); size += t.length;
    }
    order[i] = seen.get(key);
    if (size > 1500000 || (pack.length && performance.now() - at > wait)) { const r = await send(pack, order, b, false); pack = []; size = 0; at = performance.now(); wait = 400; if (!r || r.stop) return false; }
  }
  await send(pack, order, b, true); return true;
}
return { TPS, state, draw, box, sweep, fit, refit, polyline, cutLine, nodes, routeTimes, textLay, fxLens, chars, ready, raster, nameLay, fontOf, padOf };
})();
