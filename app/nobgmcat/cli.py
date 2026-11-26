"""명령줄 실행(개발·테스트용).  python -m nobgmcat.cli 영상1 영상2 ... [--strong]"""
import argparse
import sys
import threading
import time

from .jobs import JobQueue


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nobgmcat")
    ap.add_argument("files", nargs="+")
    ap.add_argument("--strong", action="store_true", help="기본 처리 후 같은 영상을 '더 강하게' 다시 처리")
    a = ap.parse_args(argv)
    idle = threading.Event()
    last = {}

    def on_event(e):
        j = e.get("job")
        if e["type"] == "idle":
            idle.set()
        elif j and (e["type"] != "progress" or time.time() - last.get(j["id"], 0) > 15):
            last[j["id"]] = time.time()
            print(f"[{time.strftime('%H:%M:%S')}] #{j['id']} {j['name']} {j['status']} {j['progress']:.0%} {j['message']}", flush=True)

    q = JobQueue(on_event=on_event)
    q.add(a.files)
    t0 = time.time()
    idle.clear()
    q.start()
    idle.wait()
    print(f"기본 처리 끝: {time.time() - t0:.1f}s", flush=True)
    if a.strong:
        for j in q.list():
            if j["status"] == "done":
                idle.clear()
                t1 = time.time()
                q.strong(j["id"])
                idle.wait()
                print(f"더 강하게 #{j['id']}: {time.time() - t1:.1f}s", flush=True)
    for j in q.list():
        print(j["id"], j["name"], j["status"], j["message"], j["output"], j["error_code"])
    return 0 if all(j["status"] == "done" for j in q.list()) else 1


if __name__ == "__main__":
    sys.exit(main())
