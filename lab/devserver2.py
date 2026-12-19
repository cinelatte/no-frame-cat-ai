"""새 편집 화면(ui2) 시험용 서버: 창 없이 브라우저에서 같은 화면과 Api를 띄운다.

    python lab/devserver2.py 8770 [자료 폴더]   ->  http://127.0.0.1:8770/ui2/index.html?dev
    NFC_DEV_FILES="a.mp4|b.mp4"  : '불러오기' 창 대신 돌려줄 파일들
    NFC_DEV_SAVE="경로.nfcp"      : '다른 이름으로 저장' 창 대신 쓸 경로
"""
import json
import os
import queue
import sys
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(ROOT))
from nfcedit.api import Api  # noqa: E402

listeners = []


def push(e):
    for q in list(listeners):
        q.put(e)


class Dialogs:
    def open_files(self, start, multiple=True):
        v = os.environ.get("NFC_DEV_FILES", "")
        return [p for p in v.split("|") if p] or None

    def open_project(self, start):
        return os.environ.get("NFC_DEV_OPEN") or None

    def pick_folder(self, start):
        return os.environ.get("NFC_DEV_FOLDER") or None

    def save_file(self, start, name, kind):
        d = os.environ.get("NFC_DEV_EXPORT")             # 시험: 이 폴더에 이름.확장자로
        return os.path.join(d, f"{name}.{kind}") if d else None

    def save_project(self, start, name):
        return os.environ.get("NFC_DEV_SAVE") or None


data = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="nfcdev_")
api = Api(data, notify=push, dialogs=Dialogs())


class DevChecklist:
    """시험: 컷 체크리스트 창은 브라우저에서 ui2/checklist.html?dev 를 따로 연다. 여기서는 열림 상태만 센다."""
    def __init__(self):
        self.open = False

    def is_open(self):
        return self.open

    def show(self):
        self.open = True

    def hide(self):
        self.open = False


api._clwin = DevChecklist()


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT), **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        name = self.path.split("/api/")[-1]
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"[]")
        if name == "_cl_close":                          # 시험: 창의 닫기(✕)를 누른 것처럼
            api._clwin.hide(); api._cl_closed(); name = "state"
        if name.startswith("_") or not hasattr(api, name):
            self.send_error(404)
            return
        res = getattr(api, name)(*args)
        body = json.dumps(res, ensure_ascii=False, default=list).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/events":
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        q = queue.Queue()
        listeners.append(q)
        try:
            while True:
                e = q.get()
                self.wfile.write(b"data: " + json.dumps(e, ensure_ascii=False).encode() + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            listeners.remove(q)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8770
    print(f"http://127.0.0.1:{port}/ui2/index.html?dev  (자료: {data})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
