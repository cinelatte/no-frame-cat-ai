"""이어지는 이음새마다 NFC가 혼자 고른 방법과 결과 화면 (중간본 57의 전후 비교). 두 컷씩 따로 불러와 '이어짐 · 색감'으로 작업한다.
    PATH에 ffmpeg 9.1, python lab/111_join_table.py <app 폴더> <결과 폴더> <이름=앞.mp4|뒤.mp4> …
결과 폴더/<이름>.json (방법·점수·검사·자른 자리·시간) 과 <이름>.mp4 (이음새 앞뒤 2초)."""
import json, os, shutil, sys, tempfile, time
APP, OUT = sys.argv[1:3]; sys.path.insert(0, APP); os.makedirs(OUT, exist_ok=True)
from nfcedit.api import Api  # noqa: E402
from nfcore.time import TPS  # noqa: E402
F = TPS // 24


class Dlg:
    def save_file(self, a, n, k): return self.out


for arg in sys.argv[3:]:
    name, fs = arg.split("="); fs = fs.split("|"); w = tempfile.mkdtemp(prefix="jt_"); out = os.path.join(OUT, name + ".json")
    if os.path.exists(out): continue
    ps = [shutil.copy(p, os.path.join(w, f"{i}_{os.path.basename(p)}")) for i, p in enumerate(fs)]
    dlg = Dlg(); dlg.out = os.path.join(OUT, name + ".mp4"); api = Api(os.path.join(w, "data"), notify=lambda e: None, dialogs=dlg); r = api.import_media(ps); assert r.get("ok"), r
    V = lambda: api._ed.timeline.first("video").clips      # noqa: E731

    def wait():
        k = 0
        while k < 6: time.sleep(.4); k = 0 if api._q.pending() or api._seams.busy or api._seams.pre else k + 1
    wait(); t = time.time(); row = api.seam_table(all=True)["rows"]; a, b = V()
    if not row: json.dump({"name": name, "err": "표에 없음"}, open(out, "w")); continue
    row = row[0]; api.seam_confirm([{"left": a.id, "right": b.id, "kind": "cont", "color": True, "sharp": bool(row.get("sharp"))}]); wait()
    a, b = V(); d = api.seam_detail(a.id, b.id)["seam"]; c = d.get("current") or {}; at = a.end
    j = {"name": name, "prog": row["prog"], "method": c.get("method"), "pick": c.get("pick"), "cut_a": c.get("cut_a"), "cut_b": c.get("cut_b"), "pre": (c.get("pre") or 0) // F, "post": (c.get("post") or 0) // F, "fit": c.get("fit"),
         "sec": round(time.time() - t), "cands": [[x["kind"], x.get("a"), x.get("b")] for x in d.get("cands") or []], "unsure": d.get("unsure"), "show": d.get("show"), "skipped": d.get("skipped"),
         "methods": [{k: m.get(k) for k in ("label", "pick", "score", "ok", "check", "why")} for m in d.get("methods") or []]}
    api.export_start("video", {"size": "orig", "range": [max(0, at - 48 * F), min(b.end, at + 60 * F)]}); time.sleep(2)
    while api._export.state: time.sleep(.5)
    j["at"] = min(48, at // F); json.dump(j, open(out, "w"), ensure_ascii=False, indent=1)
    print(name, j["method"], j["pick"], "앞", j["cut_a"], "뒤", j["cut_b"], "구간", j["pre"], j["post"], j["fit"], f"{j['sec']}초", flush=True)
    api._closed.set() if hasattr(api, "_closed") else None
os._exit(0)
