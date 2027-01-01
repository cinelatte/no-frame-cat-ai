"""가짜 Higgsfield 공식 연결 (시험용): 로그인(OAuth, PKCE)과 기록 목록. 진짜의 답 모양(글로 적은 표, next_cursor)을 흉내 낸다.
    s = Fake(rows); s.url → NFC_HF_MCP. rows = [{"id", "url", "at"}…]. s.mode: {"refuse", "deny", "gone", "old", "json"}"""
import base64, hashlib, json, threading, urllib.parse, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Fake:
    def __init__(self, rows=()):
        me = self
        self.rows, self.mode, self.log, self.codes, self.ok, self.refresh, self.sid, self.clients = list(rows), set(), [], {}, set(), set(), "", {}

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a): pass

            def out(self, st, body=b"", ct="application/json", **h):
                body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
                self.send_response(st); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(body)))
                for k, v in h.items(): self.send_header(k.replace("_", "-"), v)
                self.end_headers(); self.wfile.write(body)

            def do_GET(self):
                u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
                if u.path != "/oauth/authorize": return self.out(404)
                assert q["client_id"] in me.clients and q["redirect_uri"] in me.clients[q["client_id"]] and q["code_challenge_method"] == "S256" and q["resource"].endswith("/mcp"), q
                me.log.append("authorize"); c = uuid.uuid4().hex; me.codes[c] = q
                r = {"error": "access_denied"} if "deny" in me.mode else {"code": c}
                self.out(302, b"", Location=q["redirect_uri"] + "?" + urllib.parse.urlencode({**r, "state": q["state"]}))

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                if self.path == "/oauth/register":
                    me.log.append("register")
                    if "refuse" in me.mode: return self.out(400, {"error": "invalid_client_metadata"})
                    c = "cl_" + uuid.uuid4().hex[:8]; me.clients[c] = json.loads(raw)["redirect_uris"]; return self.out(201, {"client_id": c})
                if self.path == "/oauth/token/revoke": me.log.append("revoke"); me.refresh.discard(dict(urllib.parse.parse_qsl(raw))["token"]); return self.out(200, {})
                if self.path == "/oauth/token":
                    q = dict(urllib.parse.parse_qsl(raw)); me.log.append("token:" + q["grant_type"])
                    if q["grant_type"] == "authorization_code":
                        a = me.codes.pop(q["code"], None)
                        if not a or base64.urlsafe_b64encode(hashlib.sha256(q["code_verifier"].encode()).digest()).rstrip(b"=").decode() != a["code_challenge"]: return self.out(400, {"error": "invalid_grant"})
                    elif q["refresh_token"] not in me.refresh: return self.out(400, {"error": "invalid_grant"})
                    else: me.refresh.discard(q["refresh_token"])
                    t, r = uuid.uuid4().hex, uuid.uuid4().hex; me.ok.add(t); me.refresh.add(r); return self.out(200, {"access_token": t, "refresh_token": r, "expires_in": 3600, "token_type": "bearer"})
                if (self.headers.get("Authorization") or "")[7:] not in me.ok: return self.out(401, {"error": "Unauthorized"})
                d = json.loads(raw); me.log.append(d["method"] + (":" + d["params"]["name"] if d["method"] == "tools/call" else ""))
                if d["method"] == "initialize": me.sid = uuid.uuid4().hex; return self.sse(d["id"], {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake"}}, Mcp_Session_Id=me.sid)
                if self.headers.get("Mcp-Session-Id") != me.sid: return self.out(404, {"error": "session"})
                if d["method"].startswith("notifications/"): return self.out(202)
                if "gone" in me.mode: me.mode.discard("gone"); me.sid = ""; return self.out(404, {"error": "session"})
                a = d["params"]["arguments"]; assert d["params"]["name"] == "show_generations" and a["type"] == "video", d
                left = sorted((r for r in me.rows if r["at"] < a["cursor"]), key=lambda r: -r["at"]); rs = left[:a["size"]]; nxt = rs[-1]["at"] if len(left) > len(rs) else None
                if "json" in me.mode: return self.sse(d["id"], {"content": [], "structuredContent": {"items": [{"id": r["id"], "type": "video", "status": "completed", "model": "seedance_2_5", "createdAt": r["at"], "params": {"prompt": "p", "duration": 5, "medias": [{"url": "http://127.0.0.1:1/other.mp4"}]}, "results": {"rawUrl": r["url"], "minUrl": r["url"].replace(".mp4", "_min.mp4")}} for r in rs], "next_cursor": nxt}})
                t = f"items[{len(rs)}]{{id,type,status,model,url,file_name,createdAt}}:\n" + "".join(f'  {r["id"]},video,completed,seedance_2_5,"{r["url"]}",{r["url"].rsplit("/", 1)[-1]},{r["at"]}\n' for r in rs) + (f"next_cursor: {nxt}" if nxt else "next_cursor: null")
                self.sse(d["id"], {"content": [{"type": "text", "text": t}]})

            def sse(self, rid, res, **h): self.out(200, f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'id': rid, 'result': res}, ensure_ascii=False)}\n\n".encode(), "text/event-stream", **h)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H); self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self): self.srv.shutdown(); self.srv.server_close()
