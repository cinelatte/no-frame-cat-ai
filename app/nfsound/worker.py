"""배경음악 없애기 일꾼 — NO FRAME CAT 파이썬으로 따로 돌고, PyTorch·모델은 받아 둔 부품 폴더에서 쓴다.

runner.py 가 띄우고, 한 줄짜리 JSON으로 일을 받아 한 줄짜리 JSON으로 알린다 (모델은 한 번만 불러 둔다):
  받기: {"id", "src", "out", "jobdir", "strength", "voice", "denoise", "loud"}   out 은 WAV
  알림: {"t": "ready", "info"} · {"t": "p", "id", "f", "msg"} · {"t": "done", "id"} · {"t": "err", "id", "code", "msg"}
NFC_NBC_FAKE=1 이면 PyTorch 없이 흉내만 낸다 (ffmpeg로 소리를 줄여 저장) — 시험용.
"""
import json
import os
import sys
import traceback


def _say(**d):
    sys.stdout.write(json.dumps(d, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _fake_engine():
    import shutil
    import subprocess
    import time

    class Fake:
        def estimate(self, jd, pr, prog, cancel, voice):
            for i in range(5):
                time.sleep(0.05)
                prog(i / 5, "배경음악을 찾는 중이에요.")

        def render_audio(self, jd, pr, w, out, fmt, prog, cancel, loud, voice, denoise):
            ff = shutil.which("ffmpeg") or os.environ.get("NFC_FFMPEG", "ffmpeg")
            vol = 0.5 if w > 0.6 else 0.7
            r = subprocess.run([ff, "-v", "error", "-y", "-i", str(pr), "-vn", "-af", f"volume={vol}",
                                "-c:a", "pcm_s24le", str(out)], capture_output=True)
            if r.returncode:
                raise RuntimeError(r.stderr.decode("utf-8", "replace")[-300:])
            prog(1.0, "끝났어요.")
    return Fake(), (lambda p: p), {"fake": True}


def _real_engine():
    from nobgmcat import device, media
    from nobgmcat.separator import Engine
    return Engine(), media.probe, device.describe()


def main():
    for s in (sys.stdin, sys.stdout):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:      # noqa: BLE001
            pass
    fake = os.environ.get("NFC_NBC_FAKE") == "1"
    try:
        eng, probe, info = _fake_engine() if fake else _real_engine()
    except Exception as e:      # noqa: BLE001
        _say(t="fatal", code=getattr(e, "code", "E900"), msg=getattr(e, "message", "") or str(e),
             detail=traceback.format_exc()[-1500:])
        return 2
    _say(t="ready", info=info)
    from pathlib import Path
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        job = json.loads(line)
        jid = job["id"]
        try:
            pr = probe(Path(job["src"]))
            jd = Path(job["jobdir"])
            jd.mkdir(parents=True, exist_ok=True)

            def prog(f, msg, a=0.0, b=1.0):
                _say(t="p", id=jid, f=round(a + (b - a) * max(0.0, min(1.0, f)), 4), msg=msg)
            voice = bool(job.get("voice"))
            if fake or not eng.has_estimates(jd, pr, voice):
                eng.estimate(jd, pr, lambda f, m: prog(f, m, 0.0, 0.85), None, voice)
            eng.render_audio(jd, pr, float(job["strength"]), Path(job["out"]), "wav",
                             lambda f, m: prog(f, m, 0.85, 1.0), None,
                             bool(job.get("loud")), voice, bool(job.get("denoise")))
            _say(t="done", id=jid)
        except Exception as e:      # noqa: BLE001
            _say(t="err", id=jid, code=getattr(e, "code", "E999"), msg=getattr(e, "message", "") or str(e),
                 detail=traceback.format_exc()[-1500:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
