"""둘러싸는 선이 잘리는 곳 찾기 (중간본 56). 화면 시험을 그대로 돌리면서, 화면을 찍을 때마다 보이는 모든 것을 살핀다.
    python3 lab/edgecheck.py lab/104_order_ui.py <그 시험의 인자…>
바깥으로 그은 선(outline, 번짐 없는 box-shadow)이 스크롤되는 칸이나 넘침을 자르는 칸의 가장자리 밖으로 나가면 적는다. 내용이 스크롤로 가려진 것은 세지 않는다."""
import json, os, runpy, sys
from playwright.sync_api import Page
JS = r"""() => {
  const out = [], vis = e => { const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2 && getComputedStyle(e).visibility !== "hidden"; };
  for (const e of document.querySelectorAll("body *")) {
    if (!vis(e)) continue;
    const c = getComputedStyle(e); let g = 0;
    if (c.outlineStyle !== "none" && c.outlineStyle !== "auto" && parseFloat(c.outlineWidth) && !/, 0\)$|transparent/.test(c.outlineColor)) g = parseFloat(c.outlineWidth) + parseFloat(c.outlineOffset);
    if (c.boxShadow !== "none") for (const s of c.boxShadow.split(/,(?![^(]*\))/)) {
      const n = (s.replace(/rgba?\([^)]*\)/, "").match(/-?[\d.]+px/g) || []).map(parseFloat), a = s.match(/rgba?\(([^)]*)\)/), al = a && a[1].split(",").length > 3 ? parseFloat(a[1].split(",")[3]) : 1;
      if (!/inset/.test(s) && n.length === 4 && !n[0] && !n[1] && !n[2] && n[3] > 0 && n[3] < 20 && al > .08) g = Math.max(g, n[3]);
    }
    if (g <= 0) continue;
    const r = e.getBoundingClientRect(), hit = new Set(); let by = "";
    if (c.position === "fixed") continue;
    for (let p = e.parentElement; p && p !== document.documentElement; p = p.parentElement) {
      const q = getComputedStyle(p); if (q.overflowX === "visible" && q.overflowY === "visible") continue;
      const b = p.getBoundingClientRect(), L = b.left + p.clientLeft, T = b.top + p.clientTop, R = L + p.clientWidth, B = T + p.clientHeight, m = .3;
      if (r.left >= L - m && r.left - g < L - m) hit.add("왼쪽"); if (r.right <= R + m && r.right + g > R + m) hit.add("오른쪽");
      if (r.top >= T - m && r.top - g < T - m && !(p.scrollTop > 0)) hit.add("위"); if (r.bottom <= B + m && r.bottom + g > B + m && p.scrollTop + p.clientHeight >= p.scrollHeight - 1) hit.add("아래");
      if (hit.size && !by) by = p.id ? "#" + p.id : "." + [...p.classList].join(".");
      if (q.position === "fixed") break;
    }
    if (hit.size) out.push([(e.id ? "#" + e.id : "") + "." + [...e.classList].join(".") + "<" + e.tagName.toLowerCase(), g, [...hit].join("·"), by]);
  }
  return out;
}"""
seen, shot = {}, Page.screenshot


def screenshot(self, *a, **k):
    try:
        for row in self.evaluate(JS):
            seen.setdefault(json.dumps(row, ensure_ascii=False), os.path.basename(str(k.get("path") or "")))
    except Exception as e:      # noqa: BLE001
        print("살피지 못함", e)
    return shot(self, *a, **k)


Page.screenshot = screenshot
code = 0
try:
    sys.argv = sys.argv[1:]; sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0]))); runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit as e:
    code = e.code or 0
for r, f in seen.items():
    print("잘린 선", r, "—", f)
print(f"잘린 선 {len(seen)}가지"); sys.exit(code)
