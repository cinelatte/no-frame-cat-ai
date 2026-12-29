"""B 시험 2차: 눈 모델을 진짜 NFC 후보로 더 가르친다. 후보마다 가장 어색해 보이는 9장을 골라, 같은 이음새 안에서 더 어색한 쪽에 높은 값을 내게 한다.
    python lab/eye/tune.py <시작 모델> <후보 폴더> <섞을 가짜 재료> <결과.pt> [바퀴] [뺄 묶음 0/1, 없으면 -1]"""
import glob, json, os, sys, time  # noqa: E401
import numpy as np, torch, torch.nn.functional as F  # noqa: E401
from train import T, aug
from duel_eye import load


def wins(v, n):
    c, z0, z1 = v["cut"], v["z0"], v["z1"]; lo, hi = max(0, max(z0, c - 24) - 5), min(n - T, max(c, min(z1, c + 14)) - 3); return sorted(set(range(lo, max(lo, hi) + 1, 3)) | {min(max(c - 4, 0), n - T), min(max(c - 5, 0), n - T)})


if __name__ == "__main__":
    M, D, SY, OUT = sys.argv[1:5]; EP = int(sys.argv[5]) if len(sys.argv) > 5 else 5; FO = int(sys.argv[6]) if len(sys.argv) > 6 else -1
    torch.manual_seed(1); r = np.random.default_rng(1); net = load(M); z = np.load(SY + ".npz"); n = int(z["n"]); X, Y = np.load(SY + "_x.npy", mmap_mode="r"), z["y"]; J = []
    ids = sorted({os.path.basename(p)[:2] for p in glob.glob(D + "/*.json")}); out = {c for i, c in enumerate(ids) if i % 2 == FO}
    for p in sorted(glob.glob(D + "/*.json")):
        j = json.load(open(p))
        if j["hard"] or len(j["rows"]) < 2 or "awk" not in j["rows"][0] or j["cid"] in out: continue
        J.append((p[:-5] + ".npz", j["rows"]))          # 화면은 쓸 때만 읽는다 (모두 올리면 메모리가 모자란다)
    print("이음새", len(J), "뺀 장면", sorted(out), flush=True); opt = torch.optim.AdamW(net.parameters(), 4e-4, weight_decay=5e-3); sch = torch.optim.lr_scheduler.OneCycleLR(opt, 5e-4, total_steps=EP * len(J) + 1, pct_start=.1); t0 = time.time()
    for ep in range(EP):
        L = []
        for k in r.permutation(len(J)):
            p, R = J[k]; q = np.load(p); C = [(f, wins(R[i], len(f)), max(.5, R[i]["awk"])) for i in r.permutation(len(R))[:7] for f in [q[str(R[i]["id"])]]]; hard = []; net.eval()
            with torch.no_grad(), torch.autocast("cpu", torch.bfloat16):
                for f, w, _ in C: h = torch.cat([net(torch.from_numpy(np.stack([f[a:a + T] for a in w[i:i + 8]])).to(memory_format=torch.channels_last)).float() for i in range(0, len(w), 8)]); hard += [w[int(i)] for i in h.topk(1).indices]
            net.train()
            for m in net.modules():
                if isinstance(m, torch.nn.BatchNorm2d): m.eval()          # 두 재료의 밝기 통계가 달라 고정한다
            x = torch.from_numpy(np.stack([f[a:a + T] for (f, _, _), a in zip(C, hard)])).float(); g, b = float(r.uniform(.7, 1.4)), float(r.uniform(-15, 20)); x = (x * g + b).clamp(0, 255)
            if r.random() < .5: x = x.flip(3)
            if r.random() < .5: x = x.flip(1)
            i = np.sort(r.integers(0, n, 16)); xs, ys = aug(torch.from_numpy(X[i]), r), torch.from_numpy(1.0 - Y[i]).float() * .94 + .03; c = torch.tensor([np.log(a) for _, _, a in C]).float()
            with torch.autocast("cpu", torch.bfloat16): h, hs = net(x.to(memory_format=torch.channels_last)), net(xs.to(memory_format=torch.channels_last))
            h, hs = h.float(), hs.float(); d = c[:, None] - c[None]; W = d.clamp(0, 1.5) * (d > .12); l = (W * F.softplus(-(h[:, None] - h[None]))).sum() / W.sum().clamp(min=.5) + .3 * F.binary_cross_entropy_with_logits(h, ((c + .1) / .5).sigmoid()) + .3 * F.binary_cross_entropy_with_logits(hs, ys)
            opt.zero_grad(); l.backward(); torch.nn.utils.clip_grad_norm_(net.parameters(), 2.0); opt.step(); sch.step(); L.append(float(l.detach()))
        print(ep + 1, f"손실 {np.mean(L):.3f} {time.time() - t0:.0f}초", flush=True)
    torch.save(net.state_dict(), OUT)
