"""B 시험 2단계: 9장을 보고 '어색함'을 내는 작은 눈 모델. 멈췄다 이어 할 수 있다.
    python lab/eye/train.py <재료> <검증 재료> <결과.pt> [바퀴 수] [시간 재기만: 초]"""
import os, sys, time
import numpy as np, torch, torch.nn as nn, torch.nn.functional as F  # noqa: E401
T = 9


class R(nn.Module):
    def __init__(s, c):
        super().__init__(); s.a, s.b, s.n, s.m = nn.Conv2d(c, c, 3, 1, 1, bias=False), nn.Conv2d(c, c, 3, 1, 1, bias=False), nn.BatchNorm2d(c), nn.BatchNorm2d(c)
    def forward(s, x): return F.relu(x + s.m(s.b(F.relu(s.n(s.a(x))))))  # noqa: E301


class Eye(nn.Module):
    """입력: 회색 9장(0~255) → 어색함 (클수록 어색). 화면 어디든 가장 어색한 자리가 답을 정한다."""
    def __init__(s, w=(24, 40, 64, 96)):  # noqa: E301
        super().__init__(); d = lambda i, o, k=3: nn.Sequential(nn.Conv2d(i, o, k, 2, k // 2, bias=False), nn.BatchNorm2d(o), nn.ReLU())  # noqa: E731
        s.f = nn.Sequential(d(2 * T - 1, w[0], 5), d(w[0], w[1]), R(w[1]), d(w[1], w[2]), R(w[2]), R(w[2]), d(w[2], w[3]), R(w[3]), nn.Dropout2d(.1), nn.Conv2d(w[3], 1, 1))
    def maps(s, x):  # noqa: E301
        x = x.float(); m = x.mean((1, 2, 3), keepdim=True); v = x.std((1, 2, 3), keepdim=True).clamp(12, 70); z = (x - m) / v
        return s.f(torch.cat([z, (x[:, 1:] - x[:, :-1]) / 8.0], 1))[:, 0]
    def forward(s, x): h = s.maps(x).flatten(1); return torch.logsumexp(h * 2, 1) / 2 - np.log(h.shape[1]) / 2 * .5  # noqa: E301,E704


def aug(x, r):
    x = x.float()
    if r.random() < .5: x = x.flip(3)
    if r.random() < .5: x = x.flip(1)                       # 거꾸로 돌린 영상
    n = len(x); g = torch.empty(n, 1, 1, 1).uniform_(.65, 1.45); b = torch.empty(n, 1, 1, 1).uniform_(-20, 25); x = (x * g + b).clamp(0, 255)
    return x + torch.randn_like(x) * torch.empty(n, 1, 1, 1).uniform_(0, 2.0)


def auc(s, y):
    o = np.argsort(s); k = np.empty(len(s)); k[o] = np.arange(1, len(s) + 1); p = y == 1; return (k[p].sum() - p.sum() * (p.sum() + 1) / 2) / max(1, p.sum() * (~p).sum())


def test(net, X, y, k):
    import synth as S
    net.eval(); out = []
    with torch.no_grad():
        for i in range(0, len(y), 64): 
            with torch.autocast("cpu", torch.bfloat16): h = net(torch.from_numpy(np.array(X[i:i + 64])))
            out.append(h.float().numpy())
    s = np.concatenate(out); bad = (y == 0).astype(int); return s, auc(s, bad), {S.KINDS[j]: round(float(((s > 0) == (bad == 1))[k == j].mean()), 2) for j in np.unique(k)}


if __name__ == "__main__":
    tr, va, out = sys.argv[1:4]; EP = int(sys.argv[4]) if len(sys.argv) > 4 else 12; LIM = float(sys.argv[5]) if len(sys.argv) > 5 else 0
    torch.set_num_threads(2); torch.manual_seed(0); r = np.random.default_rng(0); D = np.load(tr + ".npz"); n = int(D["n"]); X, y = np.load(tr + "_x.npy", mmap_mode="r"), D["y"]; V = np.load(va + ".npz"); vx, vy, vk = np.load(va + "_x.npy", mmap_mode="r")[:int(V["n"])], V["y"], V["k"]
    net = Eye().to(memory_format=torch.channels_last); BS = 32; opt = torch.optim.AdamW(net.parameters(), 2e-3, weight_decay=2e-3); tot = EP * (n // BS); sch = torch.optim.lr_scheduler.OneCycleLR(opt, 3e-3, total_steps=tot + 1, pct_start=.15); e0, best = 0, 0
    print("수", sum(p.numel() for p in net.parameters()), "예", n, flush=True)
    if os.path.exists(out + ".state"): z = torch.load(out + ".state", weights_only=False); net.load_state_dict(z["net"]); opt.load_state_dict(z["opt"]); sch.load_state_dict(z["sch"]); e0, best = z["ep"], z["best"]; print("이어 하기", e0)
    t0 = time.time()
    for ep in range(e0, EP):
        net.train(); L = []
        for b, i in enumerate(np.array_split(r.permutation(n)[:n // BS * BS], n // BS)):
            i = np.sort(i); x = aug(torch.from_numpy(X[i]), r).to(memory_format=torch.channels_last); t = torch.from_numpy(1.0 - y[i]).float() * .94 + .03
            
            with torch.autocast("cpu", torch.bfloat16): h = net(x)
            l = F.binary_cross_entropy_with_logits(h.float(), t); opt.zero_grad(); l.backward(); opt.step(); sch.step(); L.append(float(l.detach()))
            if LIM and time.time() - t0 > LIM: print(f"{(b + 1) * BS / (time.time() - t0):.1f}개/초 · 한 바퀴 {n / ((b + 1) * BS / (time.time() - t0)) / 60:.1f}분 · 손실 {np.mean(L[-10:]):.2f}"); sys.exit()
        s, a, kk = test(net, vx, vy, vk); print(f"{ep + 1}바퀴 손실 {np.mean(L):.3f} 검증 AUC {a:.4f} 맞음 {float(((s > 0) == (vy == 0)).mean()):.3f} {kk} {time.time() - t0:.0f}초", flush=True)
        if a > best: best = a; torch.save(net.state_dict(), out)
        torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "sch": sch.state_dict(), "ep": ep + 1, "best": best}, out + ".state")
