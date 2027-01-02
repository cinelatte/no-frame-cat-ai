"""프로젝트 파일 (.nfcp, JSON).

- 저장은 '임시 파일에 다 쓴 뒤 이름 바꾸기'라서 쓰는 도중 꺼져도 원래 파일이 깨지지 않는다.
- 직전 저장본은 .bak으로 남긴다.
- 소재 위치는 절대 경로와 프로젝트 기준 상대 경로를 함께 적어, 폴더를 통째로 옮겨도 찾는다.
- 자동 저장은 따로 폴더에 여러 개를 돌려 가며 남긴다.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .model import Project, to_dict

SCHEMA = 1
EXT = ".nfcp"

# 옛 형식 → 다음 형식으로 올리는 함수들. {옛 번호: 함수(dict) → dict}
MIGRATIONS = {}


def dumps(project: Project, base=None):
    d = to_dict(project)
    if base:
        for m in d["media"]:
            try:
                m["rel"] = os.path.relpath(m["path"], base).replace("\\", "/")
            except ValueError:      # 다른 드라이브
                pass
    return json.dumps({"schema": SCHEMA, "app": "NO FRAME CAT", "project": d}, ensure_ascii=False, indent=1)


def loads(text, base=None):
    doc = json.loads(text)
    ver = doc.get("schema", 0)
    if ver > SCHEMA:
        raise ValueError("더 새 버전의 NO FRAME CAT으로 만든 프로젝트입니다. 프로그램을 업데이트해 주세요.")
    d = doc["project"]
    while ver < SCHEMA:
        d = MIGRATIONS[ver](d)
        ver += 1
    if base:
        for m in d.get("media", ()):
            rel = m.get("rel")
            if rel and not os.path.exists(m["path"]) and os.path.exists(os.path.join(base, rel)):
                m["path"] = os.path.normpath(os.path.join(base, rel))
    return Project.load(d)


def _write_atomic(path: Path, text):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save(project: Project, path):
    path = Path(path)
    text = dumps(project, base=str(path.parent))
    if path.exists():
        os.replace(path, path.with_name(path.name + ".bak"))
    _write_atomic(path, text)


def load(path):
    path = Path(path)
    return loads(path.read_text(encoding="utf-8"), base=str(path.parent))


def autosave(project: Project, folder, keep=10):
    """자동 저장본을 하나 더 쓰고, 오래된 것은 keep개만 남기고 지운다."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{project.id}-{time.strftime('%Y%m%d-%H%M%S')}{EXT}"
    _write_atomic(path, dumps(project))
    for old in sorted(folder.glob(f"{project.id}-*{EXT}"))[:-keep]:
        old.unlink(missing_ok=True)
    return path


def autosaves(folder, project_id=None):
    """복구할 수 있는 자동 저장본 (최신이 앞)."""
    pat = f"{project_id or '*'}-*{EXT}"
    return sorted(Path(folder).glob(pat), reverse=True)


def missing_media(project: Project):
    """파일을 찾을 수 없는 소재들 (다시 연결이 필요한 것)."""
    return [m for m in project.media if not m.origin.get("gfx") and not os.path.exists(m.path)]
