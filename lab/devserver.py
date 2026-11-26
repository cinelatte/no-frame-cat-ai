"""화면 시험용 서버: 창(pywebview) 없이 브라우저에서 같은 화면과 엔진을 띄운다.

    python lab/devserver.py 8765      ->  http://127.0.0.1:8765/index.html?dev
"""
import json
import queue
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(ROOT))
from nfcapp.app import Api  # noqa: E402
from nfcapp.session import Session  # noqa: E402

listeners = []


def push(e):
    for q in list(listeners):
        q.put(e)


session = Session(on_event=push)
api = Api(session)


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT / "ui"), **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        name = self.path.split("/api/")[-1]
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"[]")
        res = getattr(api, name)(*args)
        body = json.dumps(res, ensure_ascii=False).encode()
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
        except Exception:
            pass
        finally:
            listeners.remove(q)


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8765), H).serve_forever()
