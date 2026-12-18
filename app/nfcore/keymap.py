"""단축키. 기본은 캠타시아에 맞추고, 프레임 단위 조작은 프리미어 방식을 더했다.

값은 화면이 실행할 '명령 이름'이다. 사용자 설정에서 덮어쓸 수 있다.
"""
from __future__ import annotations

CAMTASIA = {
    # 자르기·지우기 (캠타시아)
    "S": "split",                    # 고른 클립을 재생 위치에서 자르기
    "Ctrl+Shift+S": "split_all",     # 모든 트랙을 재생 위치에서 자르기
    "Delete": "delete",              # 고른 클립과 그 소리만 지우기 (빈자리 남김) · 고른 구간 지우기
    "Ctrl+Delete": "ripple_delete",  # 그 시간을 모든 트랙에서 잘라 내고 당겨 붙이기
    "Shift+S": "silence",            # 고른 구간을 무음으로
    "Ctrl+Z": "undo", "Ctrl+Y": "redo", "Ctrl+Shift+Z": "redo",
    "Ctrl+S": "save", "Ctrl+E": "export", "Ctrl+C": "copy", "Ctrl+X": "cut", "Ctrl+V": "paste",
    "Space": "play_pause",
    # 프레임 단위 (프리미어)
    "Left": "step_-1", "Right": "step_+1",
    "Shift+Left": "step_-10", "Shift+Right": "step_+10",
    "I": "mark_in", "O": "mark_out", "Alt+X": "clear_marks",
    "J": "shuttle_back", "K": "shuttle_stop", "L": "shuttle_forward",
    "Up": "prev_edit", "Down": "next_edit",
    "Home": "go_start", "End": "go_end",
    "Q": "ripple_trim_in_to_playhead", "W": "ripple_trim_out_to_playhead",
    "M": "add_marker", "T": "trim_view",
    "N": "insert_media",             # 미디어 목록에서 고른 영상을 재생 위치에서 갈라 끼우기
    "Ctrl+D": "add_transition",      # 재생 위치에서 가까운 경계에 디졸브 (캠타시아)
    "Ctrl+=": "zoom_in", "Ctrl+-": "zoom_out", "Shift+Z": "zoom_fit",
}

PRESETS = {"camtasia": CAMTASIA}


def build(preset="camtasia", overrides=None):
    """사용자가 바꾼 것을 덮어쓴 단축키 표. 같은 명령의 옛 키는 지운다."""
    km = dict(PRESETS[preset])
    for key, cmd in (overrides or {}).items():
        km = {k: c for k, c in km.items() if c != cmd}
        if cmd:
            km[key] = cmd
    return km
