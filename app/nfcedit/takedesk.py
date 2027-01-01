"""만든 영상들 (중간본 55): Higgsfield CLI로 생성을 맡기고, 완성되면 받아 두고, 한 컷에 여러 개를 견준다.

- 비용이 드는 요청은 방금 보여 드린 비용표(Quote)가 있어야만 나간다. 비용표는 그 내용 그대로 한 번만 쓸 수 있다.
- 요청이 나간 뒤 답을 못 받으면 다시 보내지 않는다 (두 번 만들어 크레딧이 두 번 들지 않게).
- 만드는 일은 Higgsfield 쪽에서 돌므로 창을 닫거나 프로그램을 껐다 켜도 이어서 받는다: 자료 폴더 orders/takes.json.
- 받은 영상은 프로젝트 옆 '프로젝트이름_생성영상'에 두고, 고르지 않은 것도 지우지 않는다.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time

import cv2

from nfcore.time import TPS

from . import hfcli, media, prep, regen, regenrefs
from .regendesk import FPS, _jpg, clean, still

EVERY = float(os.environ.get("NFC_HF_EVERY") or 6)      # 몇 초마다 물어볼지
GIVE_UP = 3 * 3600                                       # 이만큼 지나도 끝나지 않으면 묻기를 멈춘다 (직접 다시 확인할 수 있음)
DRAFT_DAYS = 7
MAX = 4
VEXT = (".mp4", ".mov", ".webm", ".mkv", ".m4v")
PLAY = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"]
PLAY_EXT, PLAY_TYPE = ".mp4", "video/mp4"               # 창(Edge)에서 트는 짧은 미리보기


class Quote:
    """사용자에게 보여 준 비용표. 이것이 있어야 생성을 보낼 수 있고, 한 번 쓰면 끝."""

    def __init__(self, args, each, balance, what):
        self.args, self.each, self.balance, self.what, self.used, self.at = args, each, balance, what, False, time.time()


class TakeDesk:
    def __init__(self, api):
        self.api = api
        self.rows, self.quote, self.up, self.sc = None, None, {}, {}
        self.busy = ""                       # 지금 하는 일 (화면 글)
        self.conn = None                     # 마지막으로 본 연결 상태
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._thread = None
        self._login = None
        self._poster = {}
        self._file = os.path.join(api._data, "orders", "takes.json")
        if any(r["st"] == "run" for r in self._rows()):
            self._watch()

    # ── 저장 ──
    def _rows(self):
        with self._lock:
            if self.rows is None:
                try:
                    with open(self._file, encoding="utf-8") as f:
                        self.rows = [r for r in json.load(f) if isinstance(r, dict) and r.get("id")]
                except (OSError, ValueError):
                    self.rows = []
            return self.rows

    def _save(self):
        with self._lock:
            try:
                os.makedirs(os.path.dirname(self._file), exist_ok=True)
                with open(self._file + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(self._rows()[-400:], f, ensure_ascii=False)
                os.replace(self._file + ".tmp", self._file)
            except OSError:
                self.api._log.warning("만든 영상 목록을 저장하지 못했습니다")

    def row(self, tid):
        r = next((r for r in self._rows() if r["id"] == tid), None)
        if not r:
            raise ValueError("그 영상이 목록에 없습니다")
        return r

    def of(self, root):
        return [r for r in self._rows() if r["root"] == root]

    def view(self, root):
        """이 컷으로 만든 영상들. 번호는 넣은 순서."""
        out, now = [], time.time()
        for i, r in enumerate(self.of(root), 1):
            st = "gone" if r["st"] == "done" and not os.path.exists(r["path"]) else r["st"]
            left = DRAFT_DAYS - (now - r["at"]) / 86400
            out.append({"id": r["id"], "n": r.get("n") or i, "st": st, "why": r.get("why", ""), "refused": hfcli.refused(r), "name": os.path.basename(r.get("path") or ""), "dur": r.get("dur"), "size": r.get("size"), "res": r.get("res", ""), "src": r["src"],
                        "min": int((now - r["at"]) / 60), "placed": bool(r.get("placed")), "bad": (r.get("why_not") or {}).get("codes") or [], "bad_note": (r.get("why_not") or {}).get("note", ""), "img": self.poster(r) if st == "done" else "", "final": bool(r.get("from")),
                        "draft": st == "done" and r["src"] == "cli" and bool(r.get("draft")) and left > 0, "left": max(0, int(left)),
                        "hd": any(x.get("from") == r["id"] and x["st"] in ("run", "done") for x in self._rows())})
        return out

    def poster(self, r):
        k = (r["path"], r.get("dur"))
        if k not in self._poster:
            try:
                self._poster[k] = _jpg(still(r["path"], r["size"], 0, min(400, r["size"][0]) // 2 * 2), 400, 80)
            except (ValueError, OSError, cv2.error):
                self._poster[k] = ""
        return self._poster[k]

    def passed(self, root, pick):
        """하나를 골라 넣었을 때, 완성됐지만 고르지 않은 나머지를 기록한다."""
        n = [self.api._order.note_try(r, "other") for r in self.of(root) if r["id"] != pick and r["st"] == "done" and not r.get("placed")]
        if any(n):
            self._save()

    def denied(self, root, text):
        """이 글(보낸 표기)로 만들다가 내용 때문에 거부된 영상 수."""
        t = text.strip()
        return sum(1 for r in self.of(root) if hfcli.refused(r) and not r.get("from") and t in [str(a).strip() for a in r.get("args") or []])

    def drafts(self):
        """고화질로 완성할 수 있는 초안 파일들 (클립 메뉴에 쓴다)."""
        rows, now = self._rows(), time.time()
        made = {x.get("from") for x in rows if x["st"] in ("run", "done")}
        return {r["path"] for r in rows if r["src"] == "cli" and r["st"] == "done" and r.get("draft") and r["id"] not in made and now - r["at"] < DRAFT_DAYS * 86400}

    def _tell(self, **kw):
        self.api._notify({"type": "takes", **kw})
        self.api._tasks.push(force=True)

    def card(self):
        """진행 카드: 만드는 중인 것."""
        run = [r for r in self._rows() if r["st"] == "run"]
        if not run:
            return None
        lot = {r["lot"] for r in run}
        all_ = [r for r in self._rows() if r["lot"] in lot]
        n, N = sum(r["st"] != "run" for r in all_), len(all_)
        el = (time.time() - min(r["at"] for r in run)) / 60
        return {"id": "hfgen", "big": True, "bubble": f"Generating {n}/{N}", "title": f"영상 만드는 중 · {n} / {N}", "detail": f"Higgsfield · {run[0]['label']} · {int(el)}분 지남" if el >= 1 else f"Higgsfield · {run[0]['label']}",
                "f": min(.97, (n + (N - n) * min(.9, el / 8)) / N), "end": "영상 만들기"}

    # ── 연결 상태 ──
    def state(self, fresh=True):
        """설치·로그인 상태. fresh=False면 마지막으로 본 것."""
        if not fresh and self.conn:
            return self.conn
        log = self.api._log
        s = {"cli": bool(hfcli.find()), "node": True, "st": "ok", "why": "", "credits": None, "plan": "", "spaces": [], "logging": bool(self._login and self._login.poll() is None)}
        if not s["cli"]:
            s.update(node=hfcli.has_node(), st="none", why="Higgsfield CLI가 설치되어 있지 않습니다")
        else:
            try:
                s.update(hfcli.account(log))
            except hfcli.HfError as e:
                s.update(st=e.code if e.code in ("login", "workspace", "net", "busy") else "bad", why=str(e))
                if e.code == "workspace":                        # 로그인 전에도 이 오류가 먼저 나온다 (진짜 CLI 1.2.5) — 목록을 물어봐야 가려진다
                    try:
                        s["spaces"] = hfcli.workspaces(log)
                        if len(s["spaces"]) == 1:
                            hfcli.set_workspace(s["spaces"][0]["id"], log)
                            s.update(hfcli.account(log), st="ok", why="", spaces=[])
                    except hfcli.HfError as x:
                        s.update(st=x.code if x.code in ("login", "net", "busy") else s["st"], why=str(x))
        self.conn = s
        return s

    def login(self):
        if self._login and self._login.poll() is None:
            return
        p = self._login = hfcli.login()

        def wait():
            try:
                p.wait(300)
            except subprocess.TimeoutExpired:
                p.kill()
            self.conn = None
            self._tell(login=True)
        threading.Thread(target=wait, daemon=True).start()

    def space(self, wid):
        hfcli.set_workspace(wid, self.api._log)
        return self.state()

    # ── 비용 알아보기 → 생성 ──
    def _say(self, text):
        self.busy = text
        self.api._notify({"type": "takes", "busy": text})

    def _schema(self, model):
        name = regen.CLI_MODEL[model]
        if name not in self.sc:
            try:
                self.sc[name] = hfcli.schema(name, self.api._log)
            except hfcli.HfError as e:
                if e.code == "missing":
                    raise hfcli.HfError(f"Higgsfield CLI에는 아직 {regen.MODELS[model]['name']}이 없습니다. 이 모델은 '폴더에 모으기'로 웹에서 만드셔야 합니다", "missing") from None
                raise
        return self.sc[name]

    def ask(self):
        """지금 내용의 비용표: 첨부를 올리고 값을 물어본다 (크레딧은 들지 않는다)."""
        desk, log = self.api._order, self.api._log
        o = desk._need()
        if not o["text"].strip():
            raise ValueError("프롬프트가 비어 있습니다")
        void, left = [x["token"] for x in regen.items(o) if x.get("empty")], regenrefs.gone(o["text"])
        if void:                                                    # 크레딧이 드는 일이므로, 반드시 어긋나는 것은 올리기 전에 막는다
            raise ValueError(f"파일이 비어 있는 레퍼런스가 있습니다: {', '.join(void)}. ①에서 파일을 넣거나 빼 주세요")
        if left:
            raise ValueError(f"뺀 레퍼런스({left[0][0]})를 말하는 문장이 프롬프트에 남아 있습니다. ②에서 그 문장을 지우거나 고쳐 주세요")
        try:
            self._say("Higgsfield 연결 확인하는 중")
            sc = self._schema(o["model"])
            its, up, tmp = regen.items(o), {}, None
            try:
                for i, x in enumerate(its, 1):
                    if self._there(o, x):
                        up[x["token"]] = self._there(o, x)
                        continue
                    k = desk.stamp(x)
                    if k not in self.up:
                        self._say(f"첨부 올리는 중 {i} / {len(its)}")
                        tmp = tmp or tempfile.mkdtemp(prefix="nfc_hf_")
                        path, info, ok = desk._file(o, x, tmp)
                        if not ok:
                            raise ValueError(f"{x['token']}: {info}")
                        en = os.path.join(tmp, f"{x['kind']}{i}{os.path.splitext(path)[1]}")      # 올릴 때는 영어 이름으로
                        os.replace(path, en)
                        self.up[k] = hfcli.upload(en, log)
                    up[x["token"]] = self.up[k]
            finally:
                if tmp:
                    shutil.rmtree(tmp, ignore_errors=True)
            self._say("비용 알아보는 중")
            args = hfcli.fit(regen.cli_args(o, up), sc)
            each = hfcli.cost(args, log)
            bal = hfcli.account(log)["credits"]
        except hfcli.HfError as e:
            if e.code in ("none", "login", "workspace"):
                self.conn = None
            if "not found" in str(e).lower():
                self.up.clear()
            raise
        finally:
            self.busy = ""
        self.quote = Quote(args, each, bal, {"root": o["root"], "sec": o["sec"], "res": o["res"], "model": o["model"], "draft": o["model"] == "seedance" and o["res"] == "480p", "from": None})
        return {"each": each, "balance": bal, "bad": desk.unsure(), "model": regen.MODELS[o["model"]]["name"], "sec": o["sec"], "res": o["res"], "max": MAX, "final": False}

    def ask_final(self, tid, res):
        """초안을 같은 영상 그대로 고화질로 완성하는 비용표."""
        r, log = self.row(tid), self.api._log
        if not r.get("draft") or not r.get("job"):
            raise ValueError("NFC에서 만든 480p 초안만 고화질로 완성할 수 있습니다")
        if time.time() - r["at"] > DRAFT_DAYS * 86400:
            raise ValueError("초안을 만든 지 7일이 지나 완성할 수 없습니다")
        if res not in ("1080p", "4k"):
            raise ValueError("1080p나 4K를 고르세요")
        try:
            self._say("비용 알아보는 중")
            sc = self._schema("seedance")
            old = dict(zip(r["args"][1::2], r["args"][2::2]))
            short = [r["args"][0], "--draft_job_id", r["job"], "--resolution", res, "--prompt", old.get("--prompt", "")]
            full = []
            for i in range(1, len(r["args"]), 2):
                full += [r["args"][i], res if r["args"][i] == "--resolution" else r["args"][i + 1]]
            err = None
            for args in (short, [r["args"][0], "--draft_job_id", r["job"], *full]):       # 짧게 물어보고, 더 필요하다고 하면 초안을 만들 때 쓴 것을 모두
                try:
                    args = hfcli.fit(args, sc)
                    each = hfcli.cost(args, log)
                    break
                except hfcli.HfError as e:
                    err = e
                    if e.code != "bad":
                        raise
            else:
                raise err
            bal = hfcli.account(log)["credits"]
        finally:
            self.busy = ""
        self.quote = Quote(args, each, bal, {"root": r["root"], "sec": r["sec"], "res": res, "model": "seedance", "draft": False, "from": tid})
        return {"each": each, "balance": bal, "bad": [], "model": "Seedance 2.5", "sec": r["sec"], "res": "4K" if res == "4k" else res, "max": 1, "final": True, "n": r.get("n")}

    @staticmethod
    def _there(o, x):
        """Higgsfield에 이미 올라가 있는 원래 레퍼런스의 번호 (파일은 받지 못한 것)."""
        a = o["adds"][x["add"]] if "add" in x else None
        return a.get("media", "") if a and not a["path"] else ""

    def start(self, count, total):
        """비용표대로 생성. count: 몇 개, total: 화면에 보여 드린 합계(다르면 보내지 않는다)."""
        q, desk = self.quote, self.api._order
        o = desk._need()
        count = int(count)
        if not q or q.used or time.time() - q.at > 1800:
            raise ValueError("비용을 다시 확인해 주세요")
        if not 1 <= count <= (1 if q.what["from"] else MAX) or abs(q.each * count - float(total)) > .01:
            raise ValueError("비용이 화면과 다릅니다. 다시 확인해 주세요")
        if q.what["root"] != o["root"]:
            raise ValueError("다른 컷의 비용표입니다. 다시 확인해 주세요")
        if not q.what["from"] and q.args != hfcli.fit(regen.cli_args(o, {x["token"]: self._there(o, x) or self.up.get(desk.stamp(x), "") for x in regen.items(o)}), self.sc.get(regen.CLI_MODEL[o["model"]])):
            raise ValueError("그사이 프롬프트나 설정이 바뀌었습니다. 비용을 다시 확인해 주세요")
        if q.balance is not None and q.balance < q.each * count:
            raise ValueError("크레딧이 모자랍니다")
        q.used = True
        lot, made, err = f"{time.time():.3f}", 0, None
        n = max([r.get("n") or 0 for r in self.of(o["root"])] + [0])
        name, trace = desk.short(), desk.trace()
        for i in range(count):
            if count > 1:
                self._say(f"요청 보내는 중 {i + 1} / {count}")
            n += 1
            row = {"id": f"t{int(time.time() * 1000):x}{i}", "n": n, "root": o["root"], "lot": lot, "src": "cli", "st": "run", "job": "", "at": time.time(), "args": q.args, "sec": q.what["sec"], "res": q.what["res"], "model": q.what["model"],
                   "draft": q.what["draft"], "from": q.what["from"], "label": name, "open": desk.reopen(), "path": os.path.join(self.home(), f"{clean(name)} {n}{' 고화질' if q.what['from'] else ''}.mp4"), "credits": q.each, "trace": None if q.what["from"] else trace}
            try:
                row["job"] = hfcli.create(q.args, self.api._log)
                made += 1
            except hfcli.HfError as e:
                err = e
                if e.code != "net":                              # 받아들여지지 않은 요청: 목록에 남기지 않는다
                    break
                row.update(st="lost", why="요청이 들어갔는지 확인하지 못했습니다. 다시 만들기 전에 Higgsfield 웹에서 생성 중인 영상이 있는지 먼저 확인해 주세요")
            with self._lock:
                self._rows().append(row)
            self._save()
            if row["st"] == "lost":
                break
        self.busy = ""
        self.api._log.info("생성 요청: %s · %s · %d초 · %s · %d개 중 %d개 받아들여짐 · 한 개 %.1f크레딧", q.what["model"], q.what["res"], q.what["sec"], "초안 완성" if q.what["from"] else "새로", count, made, q.each)
        if made:
            self._watch()
        if err and err.code == "refused" and not q.what["from"]:
            desk.refuse()
        if err and not made and err.code != "net":
            q.used = False                                       # 하나도 받아들여지지 않았으면 같은 비용표로 다시 누를 수 있다
            raise err
        self._tell()
        return {"made": made, "want": count, "why": str(err) if err else ""}

    def home(self):
        """받은 영상을 두는 곳."""
        p, o = self.api._ed.path, self.api._order.o
        if p:
            return os.path.join(os.path.dirname(p), clean(os.path.splitext(os.path.basename(p))[0]) + "_생성영상")
        s = o["now"] or o["prev"]
        return os.path.join(os.path.dirname(os.path.abspath(s["path"])), "NFC_생성영상")

    # ── 기다리기 · 받기 ──
    def _watch(self):
        with self._lock:
            self._wake.set()
            if not self._thread or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, daemon=True)
                self._thread.start()

    def _loop(self):
        while not self.api._closed.is_set():
            run = [r for r in list(self._rows()) if r["st"] == "run"]
            if not run:
                with self._lock:
                    if not any(r["st"] == "run" for r in self._rows()):
                        self._thread = None
                        return
                continue
            for r in run:
                if self.api._closed.is_set():
                    return
                self._look(r)
            self._wake.clear()
            self._wake.wait(EVERY)

    def _look(self, r):
        """작업 하나를 물어보고, 끝났으면 받는다."""
        log = self.api._log
        try:
            g = hfcli.get(r["job"], None)
        except hfcli.HfError as e:
            if e.code in ("login", "workspace") and not r.get("told"):
                r["told"] = True
                self._tell(text="Higgsfield 로그인이 풀려 만든 영상을 받지 못하고 있습니다. 다시 로그인하시면 이어서 받습니다", login=True)
            if time.time() - r["at"] > GIVE_UP:
                self._end(r, "wait", "오래 기다렸지만 끝났는지 확인하지 못했습니다. '다시 확인'을 누르시거나 Higgsfield 웹에서 확인하실 수 있습니다")
            return
        r.pop("told", None)
        if g["st"] == "stop":
            return self._end(r, "stop", g["why"])
        if g["st"] != "done":
            if time.time() - r["at"] > GIVE_UP:
                self._end(r, "wait", "아직 끝나지 않았습니다. '다시 확인'을 누르시면 다시 물어봅니다")
            return
        try:
            path, k = r["path"], 2
            while os.path.exists(path):                           # 같은 이름의 파일을 덮어쓰지 않는다
                b, x = os.path.splitext(r["path"])
                path, k = f"{b} ({k}){x}", k + 1
            hfcli.download(g["url"], path)
            m = media.probe(path, self.api._ed.timeline.fps)
            r.update(path=path, dur=round(m.dur / TPS, 2), size=list(m.size))
        except (hfcli.HfError, ValueError, OSError) as e:
            r["bad"] = r.get("bad", 0) + 1
            log.warning("만든 영상 받기 실패 %d번째: %s", r["bad"], e)
            if r["bad"] >= 5:
                self._end(r, "wait", "영상은 완성됐지만 받지 못했습니다. '다시 확인'을 누르시거나 Higgsfield 웹에서 내려받으실 수 있습니다")
            return
        self._end(r, "done", "")

    def _end(self, r, st, why):
        with self._lock:
            r.update(st=st, why=why, end=time.time())
            if hfcli.refused(r):
                self.api._order.note_try(r, "refused")
        self._save()
        mates = [x for x in self._rows() if x["lot"] == r["lot"]]
        left = sum(x["st"] == "run" for x in mates)
        good = sum(x["st"] == "done" for x in mates)
        self.api._log.info("만든 영상 %s: %s · %.1f분%s", r["id"], st, (time.time() - r["at"]) / 60, f" · {why}" if why else "")
        text = ""
        if not left:
            text = f"{r['label']}: " + (f"새 영상 {good}개가 완성되었습니다" if good else "영상을 만들지 못했습니다") + (f" ({len(mates) - good}개는 실패)" if good and good < len(mates) else "")
        self._tell(root=r["root"], text=text, open=r["open"] if text else None, err=not good and not left)

    def again(self, tid):
        """'다시 확인': 멈춘 작업을 다시 물어본다 (새로 만들지 않는다)."""
        r = self.row(tid)
        if not r.get("job"):
            raise ValueError("작업 번호를 받지 못한 요청이라 다시 확인할 수 없습니다. Higgsfield 웹에서 확인해 주세요")
        r.update(st="run", why="", bad=0, at=time.time())
        self._save()
        self._watch()
        self._tell()

    # ── 웹에서 만든 영상 ──
    def add(self, paths):
        """내려받은 영상 여러 개 → 넣은 것들."""
        o, out = self.api._order._need(), []
        for p in paths:
            p = os.path.abspath(p)
            if not p.lower().endswith(VEXT):
                raise ValueError("영상 파일을 골라 주세요")
            old = next((r for r in self.of(o["root"]) if os.path.normcase(r.get("path") or "") == os.path.normcase(p)), None)
            if old:
                out.append(old)
                continue
            m = media.probe(p, self.api._ed.timeline.fps)
            if m.kind != "video" or not m.size:
                raise ValueError("영상 파일을 골라 주세요")
            r = {"id": f"f{int(time.time() * 1000):x}{len(out)}", "n": max([x.get("n") or 0 for x in self.of(o["root"])] + [0]) + 1, "root": o["root"], "lot": "file", "src": "file", "st": "done", "at": time.time(), "path": p,
                 "dur": round(m.dur / TPS, 2), "size": list(m.size), "res": f"{m.size[1]}p", "label": "", "open": None}
            with self._lock:
                self._rows().append(r)
            out.append(r)
        self._save()
        return out

    def drop(self, tid):
        """목록에서만 뺀다. 파일은 지우지 않는다."""
        r = self.row(tid)
        if r["st"] == "run":
            raise ValueError("만드는 중인 영상은 뺄 수 없습니다")
        with self._lock:
            self._rows().remove(r)
        if hfcli.refused(r) or r["st"] == "done" and not r.get("placed"):
            self.api._order.note_try(r, "refused" if hfcli.refused(r) else "drop")
        self._save()

    # ── 이어서 재생 ──
    def play(self, tid, sides):
        """앞 컷 끝 2초 + 이 영상 + 뒤 컷 시작 2초를 작은 영상 하나로 → {"src": 데이터, "at": [이음 자리(초)], "dur"}.
        sides: [(경로, 시작, 끝, 소리 있음) 또는 None, …] 앞·새 영상·뒤"""
        r = self.row(tid)
        W, H = (640, max(2, int(round(640 * r["size"][1] / r["size"][0])) // 2 * 2)) if r["size"][0] >= r["size"][1] else (max(2, int(round(640 * r["size"][0] / r["size"][1])) // 2 * 2), 640)
        ins, flt, at, t, n = [], [], [], 0.0, 0
        for x in sides:
            if not x:
                continue
            path, a, b, snd = x
            d = round((b - a) * FPS) / FPS
            ins += ["-ss", f"{a:.5f}", "-t", f"{d:.5f}", "-i", path]
            flt.append(f"[{n}:v:0]fps={FPS},scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,tpad=stop_mode=clone:stop_duration=1,trim=0:{d:.5f},setpts=PTS-STARTPTS[v{n}]")
            flt.append((f"[{n}:a:0]aresample=44100,aformat=channel_layouts=stereo,apad,atrim=0:{d:.5f},asetpts=PTS-STARTPTS" if snd else f"anullsrc=r=44100:cl=stereo,atrim=0:{d:.5f}") + f"[a{n}]")
            t += d
            at.append(round(t, 3))
            n += 1
        flt.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]")
        fd, out = tempfile.mkstemp(suffix=PLAY_EXT, prefix="nfc_play_")
        os.close(fd)
        try:
            p = subprocess.run([media.tools()[0], "-v", "error", "-nostdin", "-y", *ins, "-filter_complex", ";".join(flt), "-map", "[v]", "-map", "[a]", *PLAY, out], capture_output=True, **prep.NOWIN)
            if p.returncode:
                self.api._log.warning("이어 보기 만들기 실패: %s", p.stderr.decode("utf-8", "replace")[-300:])
                raise ValueError("이어서 볼 영상을 만들지 못했습니다")
            with open(out, "rb") as f:
                return {"src": f"data:{PLAY_TYPE};base64," + base64.b64encode(f.read()).decode(), "at": at[:-1], "dur": round(t, 3), "first": bool(sides[0])}
        finally:
            try:
                os.remove(out)
            except OSError:
                pass
