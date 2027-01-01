"""가짜 Higgsfield CLI (시험용). 공식 문서(1.2.5)에 적힌 명령과 답의 모양을 흉내 낸다. 상태는 NFC_FAKE_HF 폴더에.
    환경: NFC_FAKE_HF=폴더 · NFC_FAKE_HF_VIDEO=돌려줄 영상들(|로 나눔) · mode.txt에 login|workspace|poor|nsfw2|blood|deny|net|slow (여러 개는 쉼표)"""
import json, os, sys, time, uuid
D = os.environ["NFC_FAKE_HF"]; os.makedirs(D, exist_ok=True); F = os.path.join(D, "s.json")
try: S = json.load(open(F, encoding="utf-8"))
except Exception: S = {"jobs": {}, "up": {}, "credits": 4331.09, "log": []}
try: M = set(open(os.path.join(D, "mode.txt")).read().split(","))
except OSError: M = set()
a = [x for x in sys.argv[1:] if x not in ("--json", "--no-color")]
def end(o=None, rc=0, err=""):
    json.dump(S, open(F, "w", encoding="utf-8"), ensure_ascii=False)
    if err: print(err, file=sys.stderr)
    if o is not None: print(json.dumps(o))
    sys.exit(rc)
def flags(x):
    out = {}
    for k, v in zip(x[0::2], x[1::2]): out.setdefault(k.lstrip("-").replace("-", "_"), []).append(v)
    return out
S["log"].append(a if a[:2] != ["auth", "login"] else a)
if a[:2] == ["auth", "login"]: time.sleep(1); M.discard("login"); open(os.path.join(D, "mode.txt"), "w").write(",".join(M)); end(None)
if "login" in M and a[0] == "workspace": end(rc=2, err="Error: Not authenticated.\nHint: Run: hf auth login")
if "login" in M: end(rc=4, err="Error: No workspace selected.\nHint: Run: hf workspace set <workspace_id>")      # 진짜 CLI도 로그인 전에 이 오류를 먼저 낸다
if a[:2] == ["workspace", "list"]: end([{"id": "11111111-1111-4111-8111-111111111111", "name": "내 작업 공간"}, {"id": "22222222-2222-4222-8222-222222222222", "name": "cinelatte"}])
if a[:2] == ["workspace", "set"]: M.discard("workspace"); open(os.path.join(D, "mode.txt"), "w").write(",".join(M)); end({})
if "workspace" in M: end(rc=4, err="Error: No workspace selected.\nHint: Run: hf workspace set <workspace_id>")
if "net" in M and a[:2] != ["generate", "create"]: end(rc=1, err="Error: higgsfield: request failed (no response received)")
if a[:2] == ["account", "status"]: end({"email": "secret@example.com", "credits": S["credits"], "subscription_plan_type": "ultra"})
SCH = {"seedance_2_5": {"parameters": [{"name": "prompt"}, {"name": "mode", "options": ["t2v", "omni_reference", "video_edit", "video_extension"]}, {"name": "duration"}, {"name": "resolution", "options": ["480p", "720p", "1080p", "4k"]}, {"name": "generate_audio"},
        {"name": "extension_mode", "options": ["backward", "forward"]}, {"name": "draft_job_id"}, {"name": "aspect_ratio"}], "medias": [{"name": "medias", "roles": ["start_image", "end_image", "image_references", "video_references", "audio_references"]}]}}
if a[:2] == ["model", "get"]:
    if a[2] not in SCH: end(rc=1, err=f"Error: Unknown model {a[2]!r}.")
    end(dict(SCH[a[2]], id=a[2]))
if a[:2] == ["upload", "create"]:
    if not os.path.isfile(a[2]): end(rc=1, err="Error: file not found")
    u = str(uuid.uuid4()); S["up"][u] = os.path.basename(a[2]); end({"id": u, "type": "video"})
if a[0] == "generate" and a[1] in ("cost", "create"):
    f = flags(a[3:]); fin = "draft_job_id" in f
    for k in ("image_references", "video_references", "audio_references", "start_image", "end_image"):
        for v in f.get(k, []):
            if v not in S["up"]: end(rc=1, err=f"Error: media {v} not found")
    if fin and "mode" not in f and "strict" in M: end(rc=1, err="Error: Missing required params: mode")
    if not fin and f.get("mode") == ["video_extension"] and (not f.get("video_references") or not f.get("extension_mode")): end(rc=1, err="Error: extension needs a video")
    c = {"480p": 3, "720p": 8, "1080p": 16, "4k": 28}[f["resolution"][0]] * int(f.get("duration", ["4"])[0])
    if a[1] == "cost": end({"credits": c, "credits_exact": float(c)})
    if "poor" in M: end(rc=1, err="Error: Higgsfield API error (HTTP 402): insufficient credits")
    if "deny" in M: end(rc=1, err="Error: Higgsfield API error (HTTP 422): prompt flagged by content moderation")
    if "net" in M: end(rc=1, err="Error: higgsfield: request failed (no response received)")
    j = str(uuid.uuid4()); n = len(S["jobs"]); S["credits"] -= c
    S["jobs"][j] = {"at": time.time(), "n": n, "args": a, "wait": 1.0 + .8 * (n % 4) + (30 if "slow" in M else 0)}; end([j])
H = json.load(open(os.path.join(D, "hist.json"), encoding="utf-8")) if os.path.exists(os.path.join(D, "hist.json")) else []      # 웹에서 만든 기록 (60-1)
if a[:2] == ["generate", "list"]:
    f = flags([x for x in a[2:] if x != "--video"]); n = int(f.get("size", ["20"])[0])
    if "slowlist" in M: time.sleep(2)
    end([dict(x, params=dict(x["params"], prompt=x["params"]["prompt"][:60], prompt_truncated=True)) for x in H[:min(n, 100)]])
if a[:2] == ["generate", "get"] and any(x["id"] == a[2] for x in H): end(next(x for x in H if x["id"] == a[2]))
if a[:2] == ["generate", "get"]:
    j = S["jobs"].get(a[2])
    if not j: end(rc=1, err="Error: job not found")
    o = {"id": a[2], "job_type": "seedance_2_5", "status": "in_progress", "params": {}}
    if time.time() - j["at"] > j["wait"]:
        if "nsfw2" in M and j["n"] % 4 == 1 or "blood" in M and "blood" in " ".join(j["args"]): o["status"] = "nsfw"
        else:
            vs = os.environ["NFC_FAKE_HF_VIDEO"].split("|"); o.update(status="completed", result_url=f"http://127.0.0.1:{os.environ['NFC_FAKE_HF_PORT']}/" + os.path.basename(vs[j["n"] % len(vs)]))
    end(o)
end(rc=1, err="Error: unknown command " + " ".join(a[:3]))
