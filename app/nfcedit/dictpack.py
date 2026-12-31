"""사전 팩 읽기 (중간본 59). 한 파일(.nfcdict)에 암호를 걸어 담은 프롬프트 사전. 만드는 것은 dictmake.py이고, 배포용에는 그 파일을 넣지 않는다.

모양: "NFCDICT1" · 머리글 길이(4바이트) · 머리글(JSON: 이름·판·만든 날·항목 수·읽을 수 있는 NFC·소금·토막 길이) · 토막들.
토막마다 AES-256-GCM: 암호를 걸면서 바뀌었는지도 함께 확인한다. 머리글과 토막 순서도 확인에 넣어, 한 글자라도 바뀌면 읽지 않는다.
푼 내용은 메모리에만 두고 파일로 쓰지 않는다. 열쇠는 저장소·기록에 적지 않는다.
- 배포용: 만들 때만 넣는 파일 packkey.py (저장소에 없음, .gitignore)
- 만드는 사람의 PC: 자료 폴더의 dict/팩열쇠.key
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import zlib

from . import dictfind

MAGIC = b"NFCDICT1"
FORMAT = 1
EXT = ".nfcdict"
CHUNK = 4 << 20
KEYFILE = "팩열쇠.key"


class PackError(ValueError):
    pass


def _aes(key, nonce, aad):
    from Cryptodome.Cipher import AES
    c = AES.new(key, AES.MODE_GCM, nonce=nonce)
    c.update(aad)
    return c


def derive(key, salt):
    from Cryptodome.Hash import SHA256
    from Cryptodome.Protocol.KDF import HKDF
    return HKDF(key, 32, salt, SHA256, context=b"nfc-dict-pack-1")


def key_of(root):
    """이 프로그램이 가진 열쇠 (없으면 None)."""
    try:
        from . import packkey                    # 배포용을 만들 때만 넣는다
        return bytes.fromhex(packkey.KEY)
    except (ImportError, AttributeError, ValueError):
        pass
    try:
        with open(os.path.join(root, KEYFILE), encoding="ascii") as f:
            k = bytes.fromhex(f.read().strip())
        return k if len(k) == 32 else None
    except (OSError, ValueError):
        return None


def head(path):
    """머리글만 (열쇠 없이도 보이는 것: 이름, 판, 만든 날, 항목 수)."""
    try:
        with open(path, "rb") as f:
            if f.read(8) != MAGIC:
                raise PackError("NFC 사전 팩이 아닙니다")
            n = struct.unpack("<I", f.read(4))[0]
            if n > 1 << 20:
                raise PackError("사전 팩이 손상되었습니다")
            raw = f.read(n)
        h = json.loads(raw)
    except (OSError, struct.error, UnicodeDecodeError, json.JSONDecodeError):
        raise PackError("사전 팩을 읽을 수 없습니다") from None
    if h.get("format") != FORMAT:
        raise PackError("이 사전 팩은 더 새로운 NFC에서 읽을 수 있습니다")
    return h, raw


def read(path, key):
    """팩 → Content. 열쇠가 다르거나 한 글자라도 바뀌었으면 PackError."""
    h, raw = head(path)
    if not key:
        raise PackError("이 프로그램에는 사전 팩을 여는 열쇠가 없습니다")
    try:
        k, tag = derive(key, bytes.fromhex(h["salt"])), hashlib.sha256(raw).digest()
        parts = []
        with open(path, "rb") as f:
            f.seek(12 + len(raw))
            for i, n in enumerate(h["blocks"]):
                b = f.read(n)
                if len(b) != n:
                    raise PackError("사전 팩이 끝까지 받아지지 않았습니다")
                parts.append(_aes(k, b[:12], tag + struct.pack("<I", i)).decrypt_and_verify(b[12:-16], b[-16:]))
            if f.read(1):
                raise PackError("사전 팩이 손상되었습니다")
        d = json.loads(zlib.decompress(b"".join(parts)))
    except PackError:
        raise
    except (OSError, ValueError, KeyError, TypeError, zlib.error):
        raise PackError("사전 팩이 바뀌었거나 이 프로그램용이 아닙니다") from None
    return dictfind.Content(d["items"], d["lst"], d["idx"], d["tables"], d["scenes"], {k: h[k] for k in ("name", "version", "made", "count", "scope") if k in h})
