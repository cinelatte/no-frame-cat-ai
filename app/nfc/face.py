"""얼굴 찾기 (OpenCV만 씀): 화면에서 얼굴 자리를 찾고, 얼굴마다 윤곽점 468개를 잰다.

모델은 MediaPipe의 작은 두 파일(assets/models, 합쳐 1.4MB, Apache-2.0)을 OpenCV dnn으로 읽는다. 인터넷을 쓰지 않는다.
어두운 장면이 많아 찾을 때만 밝게 해서 본다. 작은 얼굴은 화면을 나눠 크게 해서 본다.
"""
from __future__ import annotations

import os
import threading

import cv2
import numpy as np

MODELS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "models")
DET, MESH = os.path.join(MODELS, "face_detection.tflite"), os.path.join(MODELS, "face_landmark.tflite")
EYES = (33, 263)             # 두 눈 바깥 끝


def ready():
    return os.path.exists(DET) and os.path.exists(MESH) and hasattr(cv2.dnn, "readNetFromTFLite")


def _anchors():
    out = []
    for n, k in ((16, 2), (8, 6)):
        c = (np.arange(n) + .5) / n
        g = np.stack(np.meshgrid(c, c), -1).reshape(-1, 1, 2)
        out.append(np.repeat(g, k, 1).reshape(-1, 2))
    return np.concatenate(out).astype(np.float32)


class Faces:
    """얼굴 찾기 하나 (쓰레드 하나씩 쓰게 잠근다)."""

    def __init__(self):
        # 윈도우의 OpenCV는 한글이 든 경로를 못 여므로 내용을 읽어서 넘긴다
        self.det, self.mesh = [cv2.dnn.readNetFromTFLite(np.fromfile(p, np.uint8)) for p in (DET, MESH)]
        self.anc = _anchors()
        self.lock = threading.Lock()

    @staticmethod
    def light(img):
        """찾기용으로 밝게 (어두운 장면). 이미 밝으면 그대로."""
        s = img[::8, ::8].max(2)
        p = float(np.percentile(s, 97))
        g = float(np.clip(215.0 / max(p, 1.0), 1.0, 3.0))
        return cv2.convertScaleAbs(img, alpha=g, beta=8 * (g - 1) / 2)

    def _detect(self, tiles):
        """정사각 조각들 [(x0, y0, 한 변, 128 화면)] → [(점수, 가운데 x, y, 크기, 기울기)]."""
        out = []
        for x0, y0, s, t in tiles:
            self.det.setInput(cv2.dnn.blobFromImage(t, 1 / 127.5, (128, 128), (127.5, 127.5, 127.5), swapRB=True))
            reg, cls = self.det.forward(["regressors", "classificators"])
            p = 1 / (1 + np.exp(-np.clip(cls.reshape(-1), -50, 50)))
            for i in np.nonzero(p > .5)[0]:
                r = reg.reshape(896, 16)[i] / 128
                c = r[:2] + self.anc[i]
                e0, e1 = r[4:6], r[6:8]
                out.append((float(p[i]), x0 + c[0] * s, y0 + c[1] * s, float(max(r[2], r[3]) * s), float(np.arctan2(e1[1] - e0[1], e1[0] - e0[0]))))
        out.sort(key=lambda q: -q[0])
        keep = []
        for q in out:
            if all(np.hypot(q[1] - k[1], q[2] - k[2]) > .4 * max(q[3], k[3]) for k in keep):
                keep.append(q)
        return keep

    def _tiles(self, g, fine):
        H, W = g.shape[:2]
        out, sizes = [], [(max(H, W), 1.0)] + ([(H, .5), (H * .5, .5), (H * .3, .6)] if fine else [(H, .5)])
        for s, step in sizes:
            s = int(s)
            xs = [(W - s) // 2] if s >= W else np.linspace(0, W - s, max(2, int(np.ceil((W - s) / (s * step))) + 1)).astype(int)
            ys = [(H - s) // 2] if s >= H else np.linspace(0, H - s, max(2, int(np.ceil((H - s) / (s * step))) + 1)).astype(int)
            for y0 in ys:
                for x0 in xs:
                    a, b, c, d = max(0, x0), max(0, y0), min(W, x0 + s), min(H, y0 + s)
                    q = g[b:d, a:c]
                    if (d - b, c - a) != (s, s):
                        q = cv2.copyMakeBorder(q, b - y0, y0 + s - d, a - x0, x0 + s - c, cv2.BORDER_CONSTANT)
                    out.append((int(x0), int(y0), s, cv2.resize(q, (128, 128), interpolation=cv2.INTER_AREA)))
        return out

    def _mesh(self, g, cx, cy, size, rot):
        """얼굴 자리 하나 → (윤곽점 468×2, 믿음)."""
        c, s, k = np.cos(rot), np.sin(rot), size / 192.0
        M = np.float32([[c * k, -s * k, cx - 96 * k * c + 96 * k * s], [s * k, c * k, cy - 96 * k * s - 96 * k * c]])
        q = cv2.warpAffine(g, M, (192, 192), flags=cv2.WARP_INVERSE_MAP | (cv2.INTER_AREA if k > 1.5 else cv2.INTER_LINEAR), borderMode=cv2.BORDER_REPLICATE)
        self.mesh.setInput(cv2.dnn.blobFromImage(q, 1 / 255., (192, 192), swapRB=True))
        a, b = self.mesh.forward(["conv2d_21", "conv2d_31"])
        if a.size < b.size:
            a, b = b, a
        L = a.reshape(468, 3)[:, :2]
        p = float(b.reshape(-1)[0])
        return (L @ M[:, :2].T + M[:, 2]).astype(np.float32), 1 / (1 + np.exp(-p)) if not 0 <= p <= 1 else p

    @staticmethod
    def _roi(L):
        lo, hi = L.min(0), L.max(0)
        d = L[EYES[1]] - L[EYES[0]]
        return (*((lo + hi) / 2), float((hi - lo).max()) * 1.5, float(np.arctan2(d[1], d[0])))

    def find(self, img, prev=(), search=True, fine=True):
        """화면 하나 → 얼굴 윤곽점들. prev: 바로 앞 화면의 결과(이어서 따라감), search: 새 얼굴도 찾기."""
        with self.lock:
            g = self.light(img)
            rois = [self._roi(L) for L in prev]
            if search:
                for p, x, y, s, r in self._detect(self._tiles(g, fine)):
                    if all(np.hypot(x - q[0], y - q[1]) > .35 * q[2] for q in rois):
                        rois.append((x, y, s * 1.5, r))
            out = []
            for i, (x, y, s, r) in enumerate(rois):
                if s < 24:
                    continue
                L, p = self._mesh(g, x, y, s, r)
                if p < .5:
                    continue
                if i >= len(prev):                            # 새로 찾은 얼굴은 한 번 더 맞춰서
                    L, p = self._mesh(g, *self._roi(L))
                    if p < .5:
                        continue
                if all(np.hypot(*(L.mean(0) - o.mean(0))) > .35 * float(np.ptp(o, 0).max()) for o in out):
                    out.append(L)
            return out
