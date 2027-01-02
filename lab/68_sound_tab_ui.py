"""소리 탭 시험 (devserver2 8779, 파일 scene4·scene5, NFC_SEAM_AUTO=0 — 컷 체크리스트가 저절로 열리지 않게, 주소 ?dev&noparts):
섞기 — 음량(무음·+6dB)·페이드 인이 실제 소리에 들어감 · 화면 — 노란 음량선 위로 끌기 → +dB · 두 번 누르면 점 · 오른쪽 클릭으로 0dB ·
페이드 점 끌기 → 페이드 인과 꺾인 선 · 맞닿은 곳 오른쪽 클릭 → 겹쳐 잇기 0.5초 → 띠 → 끝 끌어 길이 → Delete로 풀기 ·
'전환'의 '소리 겹쳐 잇기' 끌어다 놓기 · 왼쪽 아래 '소리' → 소리 작업 모드(소리 트랙 크게 · 오른쪽 음량·페이드 값)."""
import os
import sys
import tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from playwright.sync_api import sync_playwright  # noqa: E402
URL = "http://127.0.0.1:8779/ui2/index.html?dev&noparts&nodiag"; OUT = "/tmp/nfc_ui_stab"; os.makedirs(OUT, exist_ok=True); fails = []


def check(name, ok, info=""):
    print(("통과 " if ok else "실패 ") + name + (f" — {info}" if info else ""), flush=True)
    if not ok:
        fails.append(name)


# ── 섞기: 소리에 실제로 들어가는지 (1kHz 사인 2초) ──
import json, subprocess, wave  # noqa: E402,E401
import numpy as np  # noqa: E402
from nfcedit import prep  # noqa: E402
from nfcore.resolve import ASeg  # noqa: E402
from nfcore.time import TPS  # noqa: E402
from nfcore.model import Media  # noqa: E402
d = tempfile.mkdtemp()
src = os.path.join(d, "tone.wav")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=1000:duration=2:sample_rate=48000", "-af", "volume=0.25", "-ac", "2", src], check=True)
m = Media(id="m", path=src, kind="audio", dur=2 * TPS, audio=True, sig="t")


def mix(fx):
    seg = ASeg("a1", "m", 0, 2 * TPS, 0, tuple((k, json.dumps(p, sort_keys=True)) for k, p in fx), cstart=0, cend=2 * TPS)
    out = prep.mix_chunk(d, [seg], 0, 2 * TPS, {"m": m}, "k" + str(abs(hash(str(fx)))))
    with wave.open(out) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2)[:, 0] / 32768.0


rms = lambda x: float(np.sqrt((x ** 2).mean()))
base = mix([])
check("섞기: 무음(-60dB)은 소리 없음", rms(mix([("gain", {"db": -60})])) < 1e-4)
up = mix([("gain", {"db": 6})])
check("섞기: +6dB는 약 2배", 1.8 < rms(up) / rms(base) < 2.1, f"{rms(up) / rms(base):.2f}")
src2 = os.path.join(d, "loud.wav")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=1000:duration=2:sample_rate=48000", "-af", "volume=6", "-ac", "2", src2], check=True)
m = Media(id="m", path=src2, kind="audio", dur=2 * TPS, audio=True, sig="t2")
loud = mix([("gain", {"db": 12})])
check("섞기: 큰 소리를 +12dB 키워도 찢어지지 않게 1 아래로 눌러 줌", 0.9 < float(np.abs(loud).max()) < 0.999, f"{np.abs(loud).max():.3f}")
m = Media(id="m", path=src, kind="audio", dur=2 * TPS, audio=True, sig="t")
fd = mix([("fade", {"fin": TPS // 2, "fout": 0})])
check("섞기: 페이드 인 — 처음 0.1초는 작고 1초 뒤는 그대로", rms(fd[:4800]) < 0.25 * rms(base[:4800]) and abs(rms(fd[48000:72000]) - rms(base[48000:72000])) < 0.01)

with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_page(viewport={"width": 1600, "height": 900}); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL); page.wait_for_function("window.__nfcState && window.__nfcState.v")
    page.keyboard.press("Control+i")
    page.wait_for_function("__nfcState.v.tracks.some(t => t.kind === 'audio' && t.clips.length === 2)", timeout=60000)
    page.wait_for_function("__nfcState.v.seam_ready !== false && !(__nfcState.tasks || []).some(t => t.id === 'cutscan')", timeout=60000)
    page.wait_for_function("!__nfcState.jobsBusy", timeout=120000); page.wait_for_timeout(1500)
    if page.locator("#modal:not([hidden])").count():              # 컷 체크리스트가 저절로 열렸으면 나중에
        page.locator("#modal button:has-text('나중에')").first.click(); page.wait_for_timeout(300)
    A = "__nfcState.v.tracks.find(t => t.kind === 'audio').clips"
    FX = f"(i => ({A})[i].fx.map(f => [f.kind, f.p]))"
    vol = page.locator(".clip.a .vol").first
    vb = vol.bounding_box(); vb["y"] = page.evaluate("(() => { const v = document.querySelector('.clip.a .vol'); return v.ownerSVGElement.getBoundingClientRect().y + v.points[0].y; })()")
    page.mouse.move(vb["x"] + vb["width"] / 2, vb["y"]); page.mouse.down()
    page.mouse.move(vb["x"] + vb["width"] / 2, vb["y"] - 8, steps=5)
    st = page.locator("#status").inner_text()
    page.mouse.up(); page.wait_for_timeout(300)
    fx = page.evaluate(FX, 0)
    g = next((f[1]["db"] for f in fx if f[0] == "gain"), None)
    check("음량선 위로 끌기 → +dB (끄는 동안 상태 줄에 값)", g is not None and g > 0 and "+" in st and "dB" in st, f"{g} / {st}")
    page.mouse.dblclick(vb["x"] + vb["width"] / 2, vb["y"] - 8); page.wait_for_timeout(400)
    check("두 번 누르면 점", len(next((f[1].get("pts", []) for f in page.evaluate(FX, 0) if f[0] == "gain"), [])) == 1)
    page.mouse.click(vb["x"] + vb["width"] / 2 - 40, vb["y"] - 8, button="right"); page.locator("#ctxmenu >> text=음량 0 dB로 되돌리기").click(); page.wait_for_timeout(400)
    check("오른쪽 클릭 → 0 dB로 되돌리기", not any(f[0] == "gain" for f in page.evaluate(FX, 0)))
    dot = page.locator(".clip.a").first.locator(".fdot.l").bounding_box()
    page.mouse.move(dot["x"] + 4, dot["y"] + 4); page.mouse.down()
    page.mouse.move(dot["x"] + 60, dot["y"] + 4, steps=6); page.mouse.up(); page.wait_for_timeout(300)
    fade = next((f[1] for f in page.evaluate(FX, 0) if f[0] == "fade"), None)
    check("페이드 점 끌기 → 페이드 인", fade and fade["fin"] > 0 and fade["fout"] == 0, str(fade))
    check("꺾인 선(페이드 모양) 그림", page.locator(".clip.a").first.locator("svg.env").count() == 1)
    # 겹쳐 잇기: 오른쪽 클릭
    c0 = page.locator(".clip.a").first.bounding_box()
    page.mouse.click(c0["x"] + c0["width"] - 12, c0["y"] + 30, button="right")
    items = page.locator("#ctxmenu").inner_text()
    check("맞닿은 곳 오른쪽 클릭: 겹쳐 잇기 길이들", all(x in items for x in ("겹쳐 잇기 0.01초", "0.1초", "0.5초", "1초")), items.replace("\n", " / ")[:200])
    page.locator("#ctxmenu >> text=소리 겹쳐 잇기 0.5초").click(); page.wait_for_timeout(400)
    XF = "(() => { const s = __nfcState.v.seams.find(x => x.kind === 'xfade' && x.p && x.p.len); return s ? [s.p.len, s.pre, s.post, s.p.inner, s.id] : null; })()"
    xf = page.evaluate(XF)
    check("겹쳐 잇기 0.5초 (여유가 없으면 안쪽에서)", xf and xf[0] == 352800000, str(xf))
    check("띠가 소리 트랙에 보임", page.locator('.lane[data-kind="audio"] .trband.xf').count() == 1)
    bh = page.locator('.trband.xf .bh.r').bounding_box()
    page.mouse.move(bh["x"] + 3, bh["y"] + 5); page.mouse.down(); page.mouse.move(bh["x"] + 60, bh["y"] + 5, steps=5); page.mouse.up(); page.wait_for_timeout(400)
    xf2 = page.evaluate(XF)
    check("띠 끝을 끌면 길이가 바뀜", xf2 and xf2[0] > xf[0], f"{xf[0]} → {xf2 and xf2[0]}")
    page.locator('.trband.xf').click(); page.keyboard.press("Delete"); page.wait_for_timeout(400)
    check("Delete로 풀기", page.evaluate(XF) is None)
    # 전환 칸에서 끌어다 놓기
    page.locator('.ptab[data-ptab="tr"]').click(); page.wait_for_timeout(200)
    page.locator('.tritem[data-kind="xfade"]').drag_to(page.locator('.lane[data-kind="audio"]').first,
                                                         target_position={"x": int(c0["x"] + c0["width"] - page.locator('.lane[data-kind="audio"]').first.bounding_box()["x"]), "y": 30})
    page.wait_for_timeout(500)
    xf3 = page.evaluate(XF)
    check("'소리 겹쳐 잇기' 끌어다 놓기 → 0.5초", xf3 and xf3[0] == 352800000, str(xf3))
    page.screenshot(path=f"{OUT}/1_edit.png")
    # 소리 작업 모드
    page.locator('#nav [data-mode="sound"]').click(); page.wait_for_timeout(300)
    hh = page.evaluate("document.querySelector('.lane[data-kind=\"audio\"]').offsetHeight")
    check("소리 작업 모드: 소리 트랙 크게", page.evaluate("document.body.classList.contains('mode-sound')") and hh >= 90, str(hh))
    c1 = page.locator(".clip.a").nth(1).bounding_box()
    page.mouse.click(c1["x"] + c1["width"] / 2, c1["y"] + 8); page.wait_for_timeout(300)
    ins = page.locator("#insBody").inner_text()
    check("오른쪽: 음량·페이드 값 + 소리 손질", "음량 · 페이드" in ins and "앞 겹쳐 잇기" in ins and "0.5초" in ins and "소리 손질" in ins, ins.replace("\n", " ")[:160])
    page.screenshot(path=f"{OUT}/2_sound_mode.png")
    page.locator('#nav [data-mode="edit"]').click(); page.wait_for_timeout(200)
    check("편집으로 돌아오면 원래 높이", page.evaluate("document.querySelector('.lane[data-kind=\"audio\"]').offsetHeight") == 60)
    page.keyboard.press("Control+z"); page.wait_for_timeout(300)
    check("되돌리기 (겹쳐 잇기 놓기 전으로)", page.evaluate(XF) is None)
    check("화면 오류 없음", not errors, "; ".join(errors)[:300])
    b.close()
print("실패: " + (", ".join(fails) if fails else "없음"))
