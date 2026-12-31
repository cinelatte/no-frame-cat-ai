"""Higgsfield 공식 CLI 부르기 (중간본 55). 사용자가 설치하고 브라우저에서 로그인한 CLI를 대신 눌러 줄 뿐이다.

- 비밀번호·로그인 표(token)는 읽지도 저장하지도 않는다. `auth token`은 부르지 않는다.
- Windows에서 npm이 만든 higgsfield.cmd는 cmd.exe를 거치며 줄바꿈과 따옴표가 깨지므로, 그 옆의 진짜 실행 파일(hf.exe)을 바로 부른다.
- 출시된 CLI는 로그인 없이 답을 볼 수 없어, 공식 문서(github.com/higgsfield-ai/cli · skills, 1.2.5)에 적힌 모양에 맞추고 조금 달라도 읽게 했다:
    create → ["작업 번호"] · get → {id, status, result_url …} · cost → 크레딧 · 끝 번호 2 = 로그인 안 됨, 4 = 작업 공간을 고르지 않음
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.request

from nfcore.proc import KW as _NOWIN

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
RUNNING = {"queued", "in_progress", "pending", "processing", "running", "waiting", "created", "submitted", "started"}
STOPPED = {"failed": "Higgsfield가 영상을 만들지 못했습니다. 프롬프트의 표현 때문일 때가 많습니다",
           "nsfw": "내용 때문에 거부되었습니다. 프롬프트나 첨부에서 걸릴 만한 표현과 장면을 바꿔 주세요",
           "ip_detected": "저작권이 있는 인물이나 작품으로 보여 거부되었습니다",
           "canceled": "생성이 취소되었습니다", "cancelled": "생성이 취소되었습니다", "error": "Higgsfield가 영상을 만들지 못했습니다"}
MAX_FILE = 4 << 30


class HfError(ValueError):
    """화면에 그대로 보여 줄 말. code: none(설치 안 됨) | login | workspace | credits | busy | net | missing(모델 없음) | bad"""

    def __init__(self, text, code="bad"):
        super().__init__(text)
        self.code = code


def _npm_exe(d):
    """npm이 전역으로 깐 폴더(d)에서 진짜 실행 파일."""
    name = "hf.exe" if os.name == "nt" else "hf"
    for lib in ("node_modules", os.path.join("lib", "node_modules"), os.path.join("..", "lib", "node_modules")):
        p = os.path.normpath(os.path.join(d, lib, "@higgsfield", "cli", "vendor", name))
        if os.path.isfile(p):
            return p
    return None


def find():
    """CLI 실행 명령 (목록) 또는 None. 이름이 같은 다른 프로그램(Hugging Face의 hf)과 헷갈리지 않게 higgsfield·higgs만 찾는다."""
    dev = os.environ.get("NFC_HF_CLI")                                   # 시험: 가짜 CLI ("python|fake_hf.py")
    if dev is not None:
        return dev.split("|") if dev else None
    dirs = [os.path.join(os.environ.get("APPDATA", ""), "npm")] if os.name == "nt" and os.environ.get("APPDATA") else []
    for n in ("higgsfield", "higgs"):
        p = shutil.which(n)
        if p:
            real = os.path.realpath(p)
            if os.name == "nt" and not real.lower().endswith(".exe") or real.endswith(".js"):
                dirs[:0] = [os.path.dirname(p), os.path.dirname(real)]
                v = os.path.join(os.path.dirname(real), "..", "vendor", "hf.exe" if os.name == "nt" else "hf")
                if os.path.isfile(v):
                    return [os.path.normpath(v)]
            else:
                return [real]
    for d in dirs:
        p = _npm_exe(d)
        if p:
            return [p]
    return None


def has_node():
    if os.environ.get("NFC_HF_NODE"):                                    # 시험
        return os.environ["NFC_HF_NODE"] == "1"
    return bool(shutil.which("node") or any(os.path.isfile(os.path.join(os.environ.get(k, "") or "?", "nodejs", "node.exe")) for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")))


def explain(rc, text):
    """CLI가 낸 오류 → HfError."""
    t = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", text or "").split())
    low = t.lower()
    if rc == 2 or "not authenticated" in low or "session expired" in low or "auth login" in low and "no response" not in low:
        return HfError("Higgsfield에 로그인되어 있지 않습니다", "login")
    if rc == 4 or "no workspace" in low:
        return HfError("Higgsfield에서 쓸 작업 공간을 아직 고르지 않았습니다", "workspace")
    if "credit" in low and re.search(r"not enough|insufficient|exceed|402|low", low) or "http 402" in low:
        return HfError("크레딧이 모자랍니다", "credits")
    if "429" in low or "too many requests" in low:
        return HfError("요청이 몰려 있습니다. 잠시 뒤에 다시 해 주세요", "busy")
    if "captcha" in low or "failed to decode response" in low:
        return HfError("Higgsfield가 잠시 요청을 막았습니다. 30초쯤 뒤에 다시 해 주세요", "busy")
    if re.search(r"no response received|timed? ?out|connection|dial tcp|no such host|network|tls|eof", low):
        return HfError("Higgsfield에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요", "net")
    if re.search(r"nsfw|moderat|content policy|policy violation|sensitive content|inappropriate|flagged", low):
        return HfError(STOPPED["nsfw"], "refused")
    if "unknown model" in low:
        return HfError("이 CLI에는 아직 이 모델이 없습니다", "missing")
    t = re.sub(r"^Error:\s*", "", t).split(" Hint:")[0].strip()
    return HfError("Higgsfield의 답: " + (t[:220] or f"알 수 없는 오류 ({rc})"))


def run(args, timeout=60, log=None):
    """명령 하나 → 표준 출력 글. 실패하면 HfError."""
    exe = find()
    if not exe:
        raise HfError("Higgsfield CLI가 설치되어 있지 않습니다", "none")
    t0 = time.time()
    env = {**os.environ, "HIGGSFIELD_NO_UPDATE_CHECK": "1"}
    name = " ".join(a for a in args[:2] if not a.startswith("-"))
    try:
        r = subprocess.run([*exe, *args, "--no-color"], capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout, env=env, **_NOWIN)
    except subprocess.TimeoutExpired:
        if log:
            log.warning("higgsfield %s: %d초 안에 답이 없음", name, timeout)
        raise HfError("Higgsfield의 답이 너무 오래 걸립니다", "net") from None
    except OSError as e:
        raise HfError("Higgsfield CLI를 실행하지 못했습니다: " + str(e)[:120], "none") from None
    out, err = (b.decode("utf-8", "replace") for b in (r.stdout, r.stderr))
    if log:
        log.info("higgsfield %s: %.1f초 · 끝 번호 %d", name, time.time() - t0, r.returncode)
    if r.returncode:
        e = explain(r.returncode, err or out)
        if log and e.code == "bad":
            log.warning("higgsfield %s 오류: %s", name, e)
        raise e
    return out


def js(text):
    """출력에서 JSON 하나 (앞뒤에 다른 줄이 섞여도)."""
    text = (text or "").strip()
    for m in re.finditer(r"[\[{\"]", text):
        try:
            return json.JSONDecoder().raw_decode(text[m.start():])[0]
        except ValueError:
            continue
    return None


def _walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def number(o, *keys):
    """이름이 keys 가운데 하나인 숫자 (앞의 이름이 먼저)."""
    for k in keys:
        for n, v in _walk(o):
            if n == k and not isinstance(v, bool):
                try:
                    return float(v)
                except (TypeError, ValueError):
                    continue
    return None


def good_url(u):
    return u.startswith("https://") or bool(os.environ.get("NFC_HF_CLI")) and u.startswith("http://127.0.0.1:")      # 뒤의 것은 시험


# ── 할 일들 ──
def account(log=None):
    """{"credits", "plan"} — 이메일은 받아도 돌려주지 않는다."""
    out = run(["account", "status", "--json"], 40, log)
    d = js(out)
    c = number(d, "credits_exact", "credits", "balance", "available_credits") if isinstance(d, (dict, list)) else None
    if c is None:
        m = re.search(r"([\d,]+(?:\.\d+)?)\s*credits", out, re.I)
        c = float(m[1].replace(",", "")) if m else None
    plan = next((str(v) for k, v in _walk(d) if k in ("subscription_plan_type", "plan", "plan_name") and isinstance(v, str)), "")
    return {"credits": c, "plan": plan}


def workspaces(log=None):
    d = js(run(["workspace", "list", "--json"], 40, log))
    rows = d if isinstance(d, list) else next((v for _k, v in _walk(d) if isinstance(v, list)), []) if d else []
    return [{"id": str(x.get("id") or x.get("workspace_id")), "name": str(x.get("name") or x.get("label") or "작업 공간")} for x in rows if isinstance(x, dict) and (x.get("id") or x.get("workspace_id"))]


def set_workspace(wid, log=None):
    if not UUID.fullmatch(str(wid)):
        raise HfError("작업 공간을 다시 골라 주세요")
    run(["workspace", "set", wid], 40, log)


def schema(model, log=None):
    """모델이 받는 항목 → {"params": {이름: 고를 수 있는 값 목록 또는 None}, "roles": [...]}. 읽지 못하면 params가 빈 것."""
    d = js(run(["model", "get", model, "--json"], 40, log))
    ps, roles = {}, []
    for k, v in _walk(d):
        if k in ("parameters", "params") and isinstance(v, list):
            for x in v:
                if isinstance(x, dict) and x.get("name"):
                    o = x.get("options") or x.get("enum")
                    ps.setdefault(str(x["name"]), [str(q) for q in o] if isinstance(o, list) else None)
        elif k in ("parameters", "params", "properties") and isinstance(v, dict):
            for n, x in v.items():
                if isinstance(x, dict):
                    o = x.get("options") or x.get("enum")
                    ps.setdefault(n, [str(q) for q in o] if isinstance(o, list) else None)
        elif k == "roles" and isinstance(v, list):
            roles += [str(r) for r in v]
    return {"params": ps, "roles": roles}


def upload(path, log=None):
    """파일 하나 올리기 → 올린 번호."""
    out = run(["upload", "create", path, "--json"], 900, log)
    d = js(out)
    for want in ("id", "media_id", "upload_id"):
        for k, v in _walk(d if isinstance(d, (dict, list)) else {}):
            if k == want and isinstance(v, str) and UUID.fullmatch(v):
                return v
    m = UUID.search(out)
    if not m:
        raise HfError("파일을 올렸지만 번호를 받지 못했습니다")
    return m[0]


def cost(args, log=None):
    """크레딧 (생성하지 않음)."""
    out = run(["generate", "cost", *args, "--json"], 120, log)
    d = js(out)
    c = number(d, "credits_exact", "credits", "total_credits", "cost", "price", "total") if isinstance(d, (dict, list)) else None
    if c is None:
        m = re.search(r"\d[\d,]*(?:\.\d+)?", re.sub(UUID, "", out))
        c = float(m[0].replace(",", "")) if m else None
    if c is None:
        raise HfError("비용을 확인하지 못했습니다")
    return c


def create(args, log=None):
    """생성 요청 → 작업 번호. 여기서부터 크레딧이 든다."""
    out = run(["generate", "create", *args, "--json"], 240, log)
    d = js(out)
    if isinstance(d, list) and d and isinstance(d[0], str) and UUID.fullmatch(d[0]):
        return d[0]
    for want in ("job_id", "id"):
        for k, v in _walk(d if isinstance(d, (dict, list)) else {}):
            if k == want and isinstance(v, str) and UUID.fullmatch(v):
                return v
    m = UUID.search(out)
    if not m:
        raise HfError("요청은 보냈지만 작업 번호를 받지 못했습니다", "net")
    return m[0]


def refused(r):
    """내용 때문에 거부된 영상인지 (저작권·일반 실패는 아님)."""
    return r.get("st") == "stop" and str(r.get("why") or "").startswith(STOPPED["nsfw"])


def get(job, log=None):
    """작업 하나 → {"st": run | done | stop | other, "url", "why", "status"}"""
    d = js(run(["generate", "get", job, "--json"], 60, log))
    d = d[0] if isinstance(d, list) and d else d
    if isinstance(d, dict) and isinstance(d.get("job"), dict):
        d = d["job"]
    if not isinstance(d, dict):
        raise HfError("작업 상태를 읽지 못했습니다", "net")
    s = str(d.get("status") or "").lower()
    url = next((d[k] for k in ("result_url", "video_url", "url", "min_result_url") if isinstance(d.get(k), str) and good_url(d[k])), "")
    if s == "completed" or (url and s not in RUNNING and s not in STOPPED):
        return {"st": "done" if url else "other", "url": url, "why": "", "status": s}
    if s in STOPPED:
        more = str(d.get("fail_reason") or "").strip()
        return {"st": "stop", "url": "", "why": STOPPED[s] + (f" ({more[:120]})" if more else ""), "status": s}
    return {"st": "run" if s in RUNNING else "other", "url": "", "why": "", "status": s}


def download(url, path):
    """완성된 영상을 path로 (다 받은 뒤에만 그 이름이 된다)."""
    if not good_url(url):
        raise HfError("받을 주소가 올바르지 않습니다")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".받는중"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "NoFrameCat"}), timeout=60) as r, open(tmp, "wb") as f:
            n = 0
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                n += len(b)
                if n > MAX_FILE:
                    raise HfError("파일이 너무 큽니다")
                f.write(b)
            want = int(r.headers.get("Content-Length") or 0)
        if not n or (want and n != want):
            raise HfError("영상을 끝까지 받지 못했습니다", "net")
        os.replace(tmp, path)
    except OSError as e:
        raise HfError("영상을 받지 못했습니다: " + str(e)[:100], "net") from None
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def login():
    """브라우저 로그인 시작 (CLI가 브라우저를 연다) → 과정. 비밀번호는 브라우저에서만 넣는다."""
    exe = find()
    if not exe:
        raise HfError("Higgsfield CLI가 설치되어 있지 않습니다", "none")
    return subprocess.Popen([*exe, "auth", "login"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "HIGGSFIELD_NO_UPDATE_CHECK": "1"}, **_NOWIN)


def fit(args, sc):
    """모델이 받지 않는 항목은 빼고, 받지 않는 값이면 알린다. 모델 정보를 읽지 못했으면 그대로."""
    ps = (sc or {}).get("params")
    if not ps:
        return list(args)
    media = {"image_references", "video_references", "audio_references", "start_image", "end_image"}
    out, i = [args[0]], 1
    while i < len(args):
        k, v = args[i][2:].replace("-", "_"), args[i + 1]
        i += 2
        if k in media or k == "prompt":
            out += [args[i - 2], v]
            continue
        if k not in ps:
            if k in ("mode", "extension_mode", "draft_job_id"):
                raise HfError("이 CLI의 모델 정보에 필요한 항목이 없습니다. CLI를 새 판으로 올려 주세요 (npm install -g @higgsfield/cli)")
            continue
        if ps[k] and v not in ps[k]:
            raise HfError(f"CLI에서는 이 모델에 '{v}'를 쓸 수 없습니다 (쓸 수 있는 것: {', '.join(ps[k])})")
        out += [args[i - 2], v]
    return out
