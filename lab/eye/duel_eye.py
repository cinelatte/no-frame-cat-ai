"""눈 모델로 이음새 하나 보기 (9장씩 훑어 가장 어색한 곳의 값)."""
import os, numpy as np, torch  # noqa: E401
from train import Eye, T


def load(M):
    torch.set_num_threads(2); n = Eye().to(memory_format=torch.channels_last); n.load_state_dict(torch.load(M, weights_only=True)); n.eval(); n.tag = os.path.basename(M) + str(int(os.path.getmtime(M))); return n


def eye(net, f, cut, z0, z1):
    lo, hi = max(0, max(z0, cut - 24) - 5), min(len(f) - T, max(cut, min(z1, cut + 14)) - 3); w = sorted(set(range(lo, max(lo, hi) + 1, 2)) | {min(max(cut - 4, 0), len(f) - T), min(max(cut - 5, 0), len(f) - T)}); out = []
    with torch.no_grad(), torch.autocast("cpu", torch.bfloat16):
        for i in range(0, len(w), 8): out.append(net(torch.from_numpy(np.stack([f[k:k + T] for k in w[i:i + 8]])).to(memory_format=torch.channels_last)).float().numpy())
    return float(np.concatenate(out).max())
