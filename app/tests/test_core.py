"""편집 뼈대(nfcore) 시험.  실행:  cd app && python -m unittest tests.test_core -v"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time as _time
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nfcore import bridge, diagnose, interchange, keymap, ops, project, resolve  # noqa: E402
from nfcore.editor import Editor  # noqa: E402
from nfcore.history import History  # noqa: E402
from nfcore.jobs import Queue  # noqa: E402
from nfcore.model import Clip, Fx, Media, new_project  # noqa: E402
from nfcore.time import TPS, f2t, fps_ticks, parse_tc, snap, t2f, tc  # noqa: E402

FPS = (24, 1)
F = fps_ticks(FPS)


def media(i, frames=120, audio=True):
    return Media(id=f"m{i}", path=f"C:\\film\\scene{i}.mp4", dur=f2t(frames, FPS), fps=FPS,
                 size=(1920, 1080), audio=audio, sig=f"sig{i}")


def editor(n=3, frames=120):
    ed = Editor(new_project("시험"))
    for i in range(1, n + 1):
        ed.add_media(media(i, frames))
    return ed


def vclips(tl):
    return tl.track("v1").clips


def aclips(tl):
    return tl.track("a1").clips


class TimeTest(unittest.TestCase):
    def test_rates_are_exact(self):
        for fps in [(24, 1), (25, 1), (30, 1), (60, 1), (24000, 1001), (30000, 1001), (60000, 1001)]:
            self.assertEqual(fps_ticks(fps) * fps[0], TPS * fps[1])
        for hz in (44100, 48000):
            self.assertEqual(TPS % hz, 0)

    def test_timecode(self):
        t = f2t(24 * 3723 + 5, FPS)
        self.assertEqual(tc(t, FPS), "01:02:03:05")
        self.assertEqual(parse_tc("01:02:03:05", FPS), t)
        self.assertEqual(parse_tc("120", FPS), f2t(24 + 20, FPS))      # 1초 20프레임
        self.assertEqual(parse_tc("2:10", FPS), f2t(2 * 24 + 10, FPS))
        self.assertEqual(parse_tc("1.5", FPS), f2t(36, FPS))
        self.assertEqual(snap(F + 1, FPS), F)
        self.assertEqual(snap(F + 1, FPS, "ceil"), 2 * F)
        self.assertEqual(t2f(2 * F - 1, FPS), 1)
        with self.assertRaises(ValueError):
            parse_tc("abc", FPS)


class OpsTest(unittest.TestCase):
    def test_append_links_video_and_audio(self):
        tl = editor().timeline
        self.assertEqual([c.start // F for c in vclips(tl)], [0, 120, 240])
        for v, a in zip(vclips(tl), aclips(tl)):
            self.assertTrue(v.link and v.link == a.link)
        ops.check(tl)

    def test_split_all_and_relink(self):
        tl = ops.split(editor().timeline, 50 * F)
        v, a = vclips(tl), aclips(tl)
        self.assertEqual([(c.start // F, c.dur // F, c.src_in // F) for c in v[:2]], [(0, 50, 0), (50, 70, 50)])
        self.assertEqual(v[0].link, a[0].link)
        self.assertEqual(v[1].link, a[1].link)
        self.assertNotEqual(v[0].link, v[1].link)      # 잘린 뒤 앞뒤는 따로 움직인다
        self.assertIs(ops.split(tl, 50 * F), tl)        # 경계에서는 아무 일도 없다

    def test_split_selected_only(self):
        tl0 = editor().timeline
        tl = ops.split(tl0, 130 * F, clip_ids=[vclips(tl0)[1].id])
        self.assertEqual(len(vclips(tl)), 4)
        self.assertEqual(len(aclips(tl)), 4)            # 연결된 소리도 함께
        tl = ops.split(tl0, 130 * F, clip_ids=[vclips(tl0)[1].id], linked=False)
        self.assertEqual((len(vclips(tl)), len(aclips(tl))), (4, 3))

    def test_delete_range_gap_and_ripple(self):
        tl0 = editor().timeline
        gap = ops.delete_range(tl0, 100 * F, 140 * F)
        self.assertEqual([(c.start // F, c.dur // F, c.src_in // F) for c in vclips(gap)],
                         [(0, 100, 0), (140, 100, 20), (240, 120, 0)])
        rip = ops.delete_range(tl0, 100 * F, 140 * F, ripple=True)
        self.assertEqual([(c.start // F, c.dur // F, c.src_in // F) for c in vclips(rip)],
                         [(0, 100, 0), (100, 100, 20), (200, 120, 0)])
        self.assertEqual(rip.end, tl0.end - 40 * F)
        self.assertEqual([c.start for c in aclips(rip)], [c.start for c in vclips(rip)])
        mid = ops.delete_range(tl0, 10 * F, 20 * F, ripple=True)     # 한 클립 안쪽
        self.assertEqual([(c.start // F, c.dur // F, c.src_in // F) for c in vclips(mid)[:2]],
                         [(0, 10, 0), (10, 100, 20)])
        only_a = ops.delete_range(tl0, 10 * F, 20 * F, track_ids=["a1"])
        self.assertEqual(len(vclips(only_a)), 3)
        self.assertEqual(len(aclips(only_a)), 4)

    def test_delete_clips(self):
        tl0 = editor().timeline
        mid = vclips(tl0)[1].id
        tl = ops.delete_clips(tl0, [mid])
        self.assertEqual([c.start // F for c in vclips(tl)], [0, 240])
        self.assertEqual(len(aclips(tl)), 2)
        tl = ops.delete_clips(tl0, [mid], ripple=True)
        self.assertEqual([c.start // F for c in vclips(tl)], [0, 120])
        self.assertEqual([c.start // F for c in aclips(tl)], [0, 120])

    def test_ripple_delete_clip_cuts_every_track(self):
        tl = editor().timeline
        tl = ops.add_track(tl, "audio", track_id="a2")
        tl = ops.add_track(tl, "text", track_id="s1")
        tl = ops.place(tl, "a2", Clip("bgm", 0, 360 * F, media="m9"))                       # 배경 소리 0~15초
        for cid, a, b in (("sub_in", 130, 150), ("sub_over", 230, 260), ("sub_after", 300, 320), ("sub_before", 10, 20)):
            tl = ops.place(tl, "s1", Clip(cid, a * F, (b - a) * F, kind="text", data={"text": cid}))
        mid = vclips(tl)[1].id                                                              # 120~240 프레임
        rep = {r["clip"]: r["action"] for r in ops.span_report(tl, [mid])}
        self.assertEqual(rep, {"bgm": "cut", "sub_in": "removed", "sub_over": "shortened"})
        out = ops.ripple_delete_clips(tl, [mid])
        ops.check(out)
        self.assertEqual([(c.start // F, c.dur // F) for c in vclips(out)], [(0, 120), (120, 120)])
        self.assertEqual([(c.start // F, c.dur // F) for c in aclips(out)], [(0, 120), (120, 120)])
        bgm = out.track("a2").clips
        self.assertEqual([(c.start // F, c.dur // F, c.src_in // F) for c in bgm], [(0, 120, 0), (120, 120, 240)])
        xf = [s for s in out.seams if s.kind == "xfade"]
        self.assertEqual((len(xf), xf[0].left, xf[0].right), (1, bgm[0].id, bgm[1].id))  # 잘린 자리를 겹쳐 잇는다
        subs = {c.id: (c.start // F, c.dur // F) for c in out.track("s1").clips}
        self.assertEqual(subs, {"sub_before": (10, 10), "sub_over": (120, 20), "sub_after": (180, 20)})
        self.assertEqual(out.end, tl.end - 120 * F)
        locked = ops.ripple_delete_clips(ops.set_track(tl, "a2", lock=True), [mid])      # 잠근 배경 음악은 그대로
        self.assertEqual(locked.track("a2").clips, tl.track("a2").clips)
        with self.assertRaises(ops.EditError):
            ops.ripple_delete_clips(ops.set_track(tl, "v1", lock=True), [mid])
        self.assertIs(ops.ripple_delete_clips(tl, []), tl)

    def test_ripple_delete_offgrid_audio_only_moves_audio(self):
        tl = ops.add_track(editor().timeline, "audio", track_id="a2")
        tl = ops.place(tl, "a2", Clip("fx", 50 * F + 123, 10 * F, media="m9"))
        out = ops.ripple_delete_clips(tl, ["fx"])
        self.assertEqual(vclips(out), vclips(tl))                  # 프레임 경계가 아니면 영상은 건드리지 않는다
        self.assertEqual(out.track("a2").clips, ())
        ops.check(out)

    def test_trim_stops_at_limits(self):
        ed = editor()
        tl0, md = ed.timeline, ed.media_dur()
        c = vclips(tl0)[1]
        tl = ops.trim(tl0, c.id, "in", 150 * F, media_dur=md)
        v, a = vclips(tl)[1], aclips(tl)[1]
        self.assertEqual((v.start // F, v.dur // F, v.src_in // F), (150, 90, 30))
        self.assertEqual((a.start, a.dur, a.src_in), (v.start, v.dur, v.src_in))
        self.assertIs(ops.trim(tl0, c.id, "in", 0, media_dur=md), tl0)            # 앞 클립·소재 시작에 막힘
        self.assertIs(ops.trim(tl0, c.id, "out", 999 * F, media_dur=md), tl0)     # 뒤 클립·소재 끝에 막힘
        tl = ops.trim(tl0, c.id, "out", 0, media_dur=md)                           # 최소 1프레임
        self.assertEqual(vclips(tl)[1].dur, F)
        tl = ops.trim(tl0, c.id, "out", 200 * F, ripple=True, media_dur=md)        # 줄이고 뒤를 당김
        self.assertEqual([x.start // F for x in vclips(tl)], [0, 120, 200])
        self.assertEqual([x.start // F for x in aclips(tl)], [0, 120, 200])
        back = ops.trim(tl, c.id, "out", 999 * F, ripple=True, media_dur=md)       # 다시 늘리면 소재 끝까지만
        self.assertEqual([(x.start, x.dur) for x in vclips(back)], [(x.start, x.dur) for x in vclips(tl0)])

    def test_move_and_overlap(self):
        tl0 = editor().timeline
        last = vclips(tl0)[2].id
        tl = ops.move(tl0, [last], 24 * F)
        self.assertEqual(vclips(tl)[2].start // F, 264)
        self.assertEqual(aclips(tl)[2].start // F, 264)
        with self.assertRaises(ops.EditError):
            ops.move(tl0, [last], -24 * F)
        tl2 = ops.add_track(tl0, "video", track_id="v2")
        tl2 = ops.move(tl2, [last], -24 * F, to_track={last: "v2"}, linked=False)
        self.assertEqual(tl2.track("v2").clips[0].start // F, 216)
        with self.assertRaises(ops.EditError):
            ops.move(tl2, [last], 0, to_track={last: "a1"}, linked=False)

    def test_drop_free_space_is_plain_move(self):
        tl0 = editor().timeline
        last = vclips(tl0)[2].id
        tl = ops.drop_clips(tl0, [last], 24 * F)
        self.assertEqual([c.start // F for c in vclips(tl)], [0, 120, 264])

    def test_drop_push_reorders_scenes(self):
        tl0 = editor(4).timeline                                  # A B C D, 각 120프레임
        a, b, c, d = vclips(tl0)
        tl = ops.drop_clips(tl0, [c.id], -110 * F)               # C를 B 안쪽(앞쪽)에 놓기 → B 앞에 끼움
        self.assertEqual([x.id for x in vclips(tl)], [a.id, c.id, b.id, d.id])
        self.assertEqual([x.start // F for x in vclips(tl)], [0, 120, 240, 360])
        self.assertEqual([x.media for x in aclips(tl)], [x.media for x in vclips(tl)])     # 소리도 같은 순서
        self.assertEqual(tl.end, tl0.end)
        tl = ops.drop_clips(tl0, [a.id], 330 * F)                # A를 C 끝 가까이 → C 뒤로
        self.assertEqual([x.id for x in vclips(tl)], [b.id, c.id, a.id, d.id])
        self.assertEqual([x.start // F for x in vclips(tl)], [0, 120, 240, 360])
        ops.check(tl)

    def test_drop_push_leaves_other_tracks(self):
        tl0 = ops.add_track(editor(3).timeline, "audio", track_id="a2")
        tl0 = ops.place(tl0, "a2", Clip("bgm", 0, 360 * F, media="m9"))
        a, b, c = vclips(tl0)
        tl = ops.drop_clips(tl0, [c.id], -200 * F)
        self.assertEqual([x.id for x in vclips(tl)], [c.id, a.id, b.id])
        self.assertEqual(tl.track("a2").clips, tl0.track("a2").clips)      # 배경 소리는 그대로

    def test_drop_overwrite(self):
        tl0 = editor(3).timeline
        a, b, c = vclips(tl0)
        tl = ops.drop_clips(tl0, [c.id], -180 * F, mode="overwrite")       # C를 60~180에 덮어쓰기
        self.assertEqual([(x.id, x.start // F, x.dur // F) for x in vclips(tl)],
                         [(a.id, 0, 60), (c.id, 60, 120), (vclips(tl)[2].id, 180, 60)])
        self.assertEqual(vclips(tl)[2].src_in // F, 60)                    # B의 뒤 절반이 남음
        self.assertEqual(tl.end // F, 240)                                 # C가 있던 자리는 비고 끝이 당겨짐
        ops.check(tl)

    # ── 끌어 옮기기 (중간본 46) ──
    def starts(self, tl, tid="v1"):
        return [(c.media, c.start // F) for c in tl.track(tid).clips]

    def test_drag_lands_where_dropped(self):
        tl0 = editor(3).timeline
        a, b, c = vclips(tl0)
        tl = ops.drag_clips(tl0, [b.id], 24 * F)                            # 옆 클립에 붙어 있어도 튕기지 않는다: 뒤가 겹친 만큼 밀린다
        self.assertEqual(self.starts(tl), [("m1", 0), ("m2", 144), ("m3", 264)])
        self.assertEqual(self.starts(tl, "a1"), self.starts(tl))
        tl = ops.drag_clips(tl0, [c.id], 480 * F)                           # 멀리 놓으면 빈자리를 두고 그 자리에
        self.assertEqual(self.starts(tl), [("m1", 0), ("m2", 120), ("m3", 720)])
        tl = ops.drag_clips(tl0, [b.id], -24 * F, pt=130 * F)               # 앞 클립과 겹치면 그 끝에 붙는다
        self.assertEqual(tl, tl0)
        ops.check(tl)

    def test_drag_reorders_and_follows_preview(self):
        tl0 = editor(4).timeline
        a, b, c, d = vclips(tl0)
        kw = dict(clip_ids=[d.id], dt=-300 * F, pt=100 * F)                 # 커서가 1번 뒤쪽 절반 위 → 1번 뒤에
        tl = ops.drag_clips(tl0, **kw)
        self.assertEqual(self.starts(tl), [("m1", 0), ("m4", 120), ("m2", 240), ("m3", 360)])
        self.assertEqual(self.starts(tl, "a1"), self.starts(tl))
        pv = ops.drag_preview(tl0, **kw)
        self.assertEqual(pv["how"], "order")
        self.assertEqual({k: v[0] for k, v in pv["moves"].items()},
                         {x.id: x.start for _, x in tl.clips() if x.start != {y.id: y.start for _, y in tl0.clips()}[x.id]})
        tl = ops.drag_clips(tl0, [a.id], 400 * F, pt=470 * F)               # 맨 뒤로
        self.assertEqual(self.starts(tl), [("m2", 0), ("m3", 120), ("m4", 240), ("m1", 360)])

    def test_drag_to_new_track_and_line(self):
        """맨 위 빈 곳에 놓으면 새 트랙. 영상만 올라가고 소리는 제 트랙에 남는다. 끼워 넣을 자리의 선은 지금 화면의 경계 (중간본 61)."""
        tl0 = editor(3).timeline
        a, b, c = vclips(tl0)
        kw = dict(clip_ids=[b.id], dt=0, to_track={b.id: "+"})
        pv, tl = ops.drag_preview(tl0, **kw), ops.drag_clips(tl0, **kw)
        ops.check(tl)
        self.assertEqual((pv["how"], pv["room"], len(pv["fresh"]), len(tl.tracks)), ("free", 1, 1, len(tl0.tracks) + 1))
        tr, x = tl.find(b.id)
        self.assertEqual((tr.id, x.start), (tl.tracks[-1].id, b.start))
        self.assertEqual(self.starts(tl), [("m1", 0), ("m3", 240)])                # 원래 자리는 비워 둔다
        self.assertEqual(self.starts(tl, "a1"), self.starts(tl0, "a1"))
        pv = ops.drag_preview(tl0, clip_ids=[c.id], dt=-200 * F, pt=10 * F)
        self.assertEqual((pv["line"]["edge"], pv["line"]["after"], pv["line"]["before"]), (0, "", a.id))
        pv = ops.drag_preview(tl0, clip_ids=[a.id], dt=200 * F, pt=200 * F)
        self.assertEqual((pv["line"]["edge"], pv["line"]["after"], pv["line"]["before"]), (b.end, b.id, c.id))
        self.assertIsNone(ops.drag_preview(tl0, clip_ids=[c.id], dt=400 * F)["line"])

    def test_sounds_stack_on_movies(self):
        """소리 파일은 놓은 시간 그대로 층층이, 무비는 밀리지 않는다. 무비를 더 끼워도 배경음악은 갈라지지 않는다 (중간본 61-1)."""
        tl0 = editor(3).timeline
        sm = lambda n, d: Media(id=n, path=n + ".wav", kind="audio", dur=d * F, audio=True)
        movie = lambda t: [(x.id, c.media, c.start) for x in t.tracks[:2] for c in x.clips]
        where = lambda t, m: next((x.id, c.start // F, c.dur // F) for x, c in t.clips() if c.media == m)
        tl = ops.place_sound(tl0, sm("bgm", 300), 0, "v1")                            # 무비 위에 놓기 → 그 위 새 트랙
        self.assertEqual((movie(tl), len(tl.tracks)), (movie(tl0), 3))
        tl = ops.place_sound(tl, sm("s1", 30), 130 * F, "a1")                         # 무비 소리가 있는 자리 → 위층, 음악이 있으니 또 새 트랙
        self.assertEqual((where(tl, "s1")[1:], len(tl.tracks)), ((130, 30), 4))
        tl = ops.place_sound(tl, sm("s2", 30), 200 * F, "v1")                         # 비어 있는 층을 쓴다
        self.assertEqual((where(tl, "s2")[0], len(tl.tracks)), (where(tl, "s1")[0], 4))
        tl = ops.place_sound(tl, sm("s3", 30), 140 * F, where(tl, "s1")[0])
        tl = ops.place_sound(tl, sm("s4", 30), 200 * F, "+")
        self.assertEqual((movie(tl), len(tl.tracks), where(tl, "s3")[1]), (movie(tl0), 6, 140))
        t2 = ops.place_sound(tl, sm("s5", 30), 320 * F, where(tl, "bgm")[0])          # 놓은 소리 트랙이 비었으면 거기
        self.assertEqual(where(t2, "s5")[0], where(tl, "bgm")[0])
        many = tl
        for k in range(20):
            many = ops.place_sound(many, sm(f"n{k}", 30), 10 * F, "v1")
        self.assertEqual(movie(many), movie(tl0))
        ins = [("v1", Clip("nv", 0, 48 * F, media="m1", src_in=0, link="L")), ("a1", Clip("na", 0, 48 * F, media="m1", src_in=0, link="L"))]
        t3 = ops.insert_movie(tl, 120 * F, ins)                                       # 1번 뒤에 무비 끼우기
        self.assertEqual((where(t3, "bgm")[1:], where(t3, "s1")[1], where(t3, "s2")[1]), ((0, 300), 178, 248))
        self.assertEqual([c.start // F for c in vclips(t3)], [0, 120, 168, 288])
        end = 360 * F
        long = ops.place_sound(tl, sm("tail", 30), 400 * F, "v1")
        t4 = ops.insert_movie(long, end, ins)                                         # 맨 뒤에 붙이면 아무것도 밀리지 않는다
        self.assertEqual((where(t4, "tail")[1], where(t4, "bgm")[1:]), (400, (0, 300)))
        t5 = ops.place_sound(ops.place_sound(tl0, sm("x", 30)), sm("y", 30))          # 불러오기: 쌓는 트랙에 차례로
        self.assertEqual((movie(t5), where(t5, "x")[1], where(t5, "y")[1], len(t5.tracks)), (movie(tl0), 0, 30, 3))
        for t in (tl, t2, many, t3, t4, t5):
            self.assertEqual(ops.pin_base(t), t)

    def test_duck_plan(self):
        """배경음악 낮추기: 소리가 나는 곳만, 나눠도 따라가고, 낮추지 않기로 한 곳·직접 맞춘 구간·끈 클립은 그대로 (중간본 61)."""
        from nfcore import duck, resolve
        ed = editor(2)
        ed.do("add_track", kind="audio", track_id="bgm")
        ed.history.commit(replace(ed.project, timeline=ops.place(ed.timeline, "bgm", Clip("mu", 0, 120 * F, media="m1", src_in=0))), "음악")
        v = ed.timeline.track("a1").clips[0]
        self.assertEqual(duck.targets(ed.timeline, v, "a1"), ["bgm"])
        p = {"db": -12, "in": 5 * F, "out": 10 * F, "to": ["bgm"], "on": [[v.src_in + 20 * F, v.src_in + 40 * F], [v.src_in + 80 * F, v.src_in + 90 * F]]}
        ed.do("set_duck", clip_ids=[v.id], p={v.id: p})
        rows = lambda: [[round(x / F) for x in r[:4]] for r in duck.plan(ed.timeline)[0].get("mu", [])]
        self.assertEqual(rows(), [[20, 40, 5, 10], [80, 90, 5, 10]])
        fx = [dict(g.fx) for g in resolve.audio_layout(ed.timeline) if g.track == "bgm"]
        self.assertTrue(all("duck" in f for f in fx))
        self.assertFalse(any(k in ("duck", "noduck") for g in resolve.audio_layout(ed.timeline) if g.track == "a1" for k, _ in g.fx))
        ed.do("set_duck", clip_ids=[v.id], p={v.id: {"out": 30 * F}})                                       # 금세 다시 내려갈 사이는 계속 낮춰 둔다
        self.assertEqual(rows(), [[20, 90, 5, 30]])
        ed.undo()
        ed.do("split", t=30 * F)
        self.assertEqual(sorted(rows())[0][:2], [20, 30])
        ed.undo()
        ed.do("duck_skip", clip_id=v.id, s0=p["on"][0][0], s1=p["on"][0][1])
        self.assertEqual(rows(), [[80, 90, 5, 10]])
        self.assertEqual([m["skip"] for m in duck.plan(ed.timeline)[1]], [True, False])
        ed.do("duck_skip", clip_id=v.id, s0=p["on"][0][0], s1=p["on"][0][1], skip=False)
        self.assertEqual(len(rows()), 2)
        ed.do("set_audio", clip_id="mu", pts=[[20 * F, 0], [22 * F, 3], [60 * F, 3], [62 * F, 0]])          # 직접 맞춘 구간
        self.assertEqual(rows(), [[80, 90, 5, 10]])
        ed.undo()
        ed.do("set_noduck", clip_id="mu")
        self.assertEqual(rows(), [])
        ed.undo()
        ed.do("silence", t0=20 * F, t1=30 * F, track_ids=["a1"])                                            # 무음으로 한 말에는 낮추지 않는다
        self.assertEqual(rows()[0][:2], [30, 40])
        ed.undo()
        ed.do("drag_clips", clip_ids=["mu"], dt=0, to_track={"mu": "+"})
        self.assertEqual(len(rows()), 2)
        ed.do("set_duck", clip_ids=[v.id], p=None)
        self.assertEqual(rows(), [])

    def test_duck_finds_sound(self):
        from nfcedit import duckfind
        w = bytearray([6] * 3000)
        for a, b in ((300, 420), (440, 500), (1500, 1503), (2000, 2200)):
            w[a:b] = bytes([180] * (b - a))
        got = [[round(x / TPS, 2) for x in r] for r in duckfind.spans(bytes(w))]
        self.assertEqual(len(got), 2)                                           # 가까운 두 마디는 하나로, 툭 튄 소리는 버림
        for g, q in zip(got, ((3.0, 5.0), (20.0, 22.0))):
            self.assertTrue(all(abs(x - y) < .15 for x, y in zip(g, q)), got)
        self.assertEqual(duckfind.spans(bytes(500)), [])
        self.assertEqual(len(duckfind.spans(bytes([150] * 500))), 1)            # 처음부터 끝까지 고른 소리

    def test_drag_split_piece(self):
        tl0 = ops.split(editor(2).timeline, 60 * F)
        self.assertEqual([x.start // F for x in vclips(tl0)], [0, 60, 120])
        tl = ops.drag_clips(tl0, [vclips(tl0)[1].id], 150 * F, pt=230 * F)
        self.assertEqual(self.starts(tl), [("m1", 0), ("m2", 60), ("m1", 180)])
        self.assertEqual(self.starts(tl, "a1"), self.starts(tl))

    def test_drag_shift_moves_everything_after(self):
        tl0 = editor(4).timeline
        a, b, c, d = vclips(tl0)
        tl = ops.drag_clips(tl0, [b.id], 48 * F, shift=True)
        self.assertEqual(self.starts(tl), [("m1", 0), ("m2", 168), ("m3", 288), ("m4", 408)])
        self.assertEqual(self.starts(tl, "a1"), self.starts(tl))
        back = ops.drag_clips(tl, [b.id], -500 * F, shift=True)             # 앞 클립에 닿을 때까지만
        self.assertEqual(self.starts(back), self.starts(tl0))

    def test_drag_audio_alone(self):
        tl0 = editor(3).timeline
        s = aclips(tl0)[1]
        tl = ops.drag_clips(tl0, [s.id], 24 * F, linked=False)              # 다른 영상의 소리와 겹치면 빈 소리 트랙으로
        self.assertEqual(self.starts(tl), self.starts(tl0))
        got = next((tr, x) for tr, x in tl.clips() if x.id == s.id)
        self.assertEqual((got[1].start // F, got[0].kind, got[0].id != "a1"), (144, "audio", True))
        self.assertEqual([x[1] for x in self.starts(tl, "a1")], [0, 240])
        tl2 = ops.add_track(tl0, "audio", track_id="a2")
        tl2 = ops.place(tl2, "a2", Clip("bg", 0, 48 * F, media="m9"))
        tl2 = ops.drag_clips(tl2, ["bg"], 30 * F)                            # 배경 소리는 그 트랙에서 자유롭게
        self.assertEqual(tl2.track("a2").clips[0].start // F, 30)
        self.assertEqual(self.starts(tl2), self.starts(tl0))

    def test_drag_on_upper_tracks_keeps_others(self):
        tl = ops.add_track(editor(4).timeline, "audio", track_id="a2")
        for i, (at, n) in enumerate([(0, 48), (48, 24), (200, 48), (300, 48)]):
            tl = ops.place(tl, "a2", Clip(f"b{i}", at * F, n * F, media="m9"))
        at2 = lambda x: [(c.id, c.start // F) for c in x.track("a2").clips]
        self.assertEqual(at2(ops.drag_clips(tl, ["b1"], -40 * F, pt=10 * F)), [("b1", 0), ("b0", 24), ("b2", 200), ("b3", 300)])
        self.assertEqual(at2(ops.drag_clips(tl, ["b0"], 200 * F, pt=240 * F)), [("b1", 48), ("b2", 200), ("b0", 248), ("b3", 300)])

    def test_drag_tells_broken_seams(self):
        tl0 = editor(4).timeline
        a, b, c, d = vclips(tl0)
        tl0 = ops.set_seam(tl0, left=a.id, right=b.id, kind="morph", pre=2 * F, post=2 * F)
        self.assertEqual(ops.drag_preview(tl0, clip_ids=[b.id], dt=24 * F)["lost"], 1)
        self.assertEqual(ops.drag_preview(tl0, clip_ids=[a.id, b.id], dt=600 * F)["lost"], 0)     # 둘을 함께 옮기면 연결은 그대로
        self.assertEqual(ops.drag_preview(tl0, clip_ids=[d.id], dt=24 * F)["lost"], 0)
        self.assertEqual(ops.drag_preview(tl0, clip_ids=[a.id], dt=24 * F, shift=True)["lost"], 0)

    def test_magnet_track(self):
        ed = editor(4)
        ids = [c.id for c in vclips(ed.timeline)]
        ed.do("drag_clips", clip_ids=[ids[3]], dt=240 * F)
        self.assertEqual(vclips(ed.timeline)[3].start // F, 600)
        ed.do("set_track", track_id="v1", magnet=True)                      # 켜면 빈틈이 닫힌다
        self.assertEqual([c.start // F for c in vclips(ed.timeline)], [0, 120, 240, 360])
        self.assertEqual(self.starts(ed.timeline, "a1"), self.starts(ed.timeline))
        ed.do("drag_clips", clip_ids=[ids[0]], dt=900 * F)                  # 멀리 놓아도 순서만 바뀐다
        self.assertEqual(self.starts(ed.timeline), [("m2", 0), ("m3", 120), ("m4", 240), ("m1", 360)])
        ed.do("delete_clips", clip_ids=[ids[2]], ripple=False)              # 지워도 빈틈이 없다
        self.assertEqual(self.starts(ed.timeline), [("m2", 0), ("m4", 120), ("m1", 240)])
        self.assertEqual(self.starts(ed.timeline, "a1"), self.starts(ed.timeline))
        with tempfile.TemporaryDirectory() as d:                              # 저장했다 열어도 자석이 그대로
            ed.save(os.path.join(d, "a.nfcp"))
            self.assertEqual(Editor.open(os.path.join(d, "a.nfcp")).timeline, ed.timeline)
        for _ in range(4):
            ed.undo()
        self.assertEqual([c.id for c in vclips(ed.timeline)], ids)

    def test_volume_points(self):
        import numpy as np
        from nfcedit import prep
        tl0 = editor(2).timeline
        s0, s1 = aclips(tl0)
        tl = ops.set_audio(tl0, s0.id, pts=[[48 * F, 6], [0, -60], [48 * F, 3]])
        g = aclips(tl)[0].fx[0].p
        self.assertEqual(g["pts"], [[0, -60.0], [48 * F, 3.0]])              # 시간 순서, 같은 자리는 하나
        tl = ops.shift_audio(tl, [s0.id, s1.id], 2)                           # 함께: 무음은 무음 그대로
        self.assertEqual(aclips(tl)[0].fx[0].p["pts"], [[0, -60.0], [48 * F, 5.0]])
        self.assertEqual(aclips(tl)[1].fx[0].p["db"], 2)
        cut = ops.split(tl, 24 * F)
        self.assertEqual(aclips(cut)[0].fx[0].p, aclips(cut)[1].fx[0].p)      # 점은 소재 시간이라 잘라도 그대로
        self.assertEqual(resolve.audio_layout(cut), resolve.audio_layout(tl))
        tl = ops.set_audio(tl, s0.id, db=0)
        self.assertEqual(aclips(tl)[0].fx, ())
        c = prep.gain_curve([[0, -60], [100, 0], [200, 12]], np.array([-5, 0, 100, 200, 900]))
        np.testing.assert_allclose(c, [0, 0, 1, 10 ** .6, 10 ** .6], atol=1e-5)

    def test_split_keeps_playlist(self):
        """나누기만 하면 재생 목록과 소리 배치가 그대로 (화면을 다시 불러오지 않아 깜박이지 않음)."""
        ed = editor(1)
        tl = ed.timeline
        self.assertEqual(len(vclips(tl)), 1)
        self.assertTrue(resolve.audio_layout(tl))
        path = lambda g: "/x/" + g.ref
        before = (resolve.mpv_edl(resolve.video_segments(tl), path, "/gap"), resolve.audio_layout(tl))
        cut = ops.split(tl, 50 * F)
        self.assertEqual(len(vclips(cut)), 2)
        after = (resolve.mpv_edl(resolve.video_segments(cut), path, "/gap"), resolve.audio_layout(cut))
        self.assertEqual(before, after)
        moved = ops.ripple_delete_clips(cut, [vclips(cut)[0].id]) if hasattr(ops, "ripple_delete_clips") else cut
        self.assertNotEqual(resolve.mpv_edl(resolve.video_segments(moved), path, "/gap"), before[0])

    def test_transition(self):
        ed = editor(2)
        tl = ed.timeline
        a, b = vclips(tl)
        tl = ops.set_transition(tl, a.id, b.id, "tr_dissolve")
        s = tl.seams[0]
        self.assertEqual((s.kind, s.pre + s.post), ("tr_dissolve", 24 * F))     # 처음 1초, 양쪽 반씩
        self.assertEqual(s.pre, 12 * F)
        # 노란 영역 한쪽만 늘이기
        tl = ops.set_transition(tl, a.id, b.id, "tr_dissolve", pre=30 * F, post=6 * F)
        self.assertEqual((tl.seams[0].pre, tl.seams[0].post), (30 * F, 6 * F))
        # 다른 효과로 바꾸면 길이는 그대로
        tl = ops.set_transition(tl, a.id, b.id, "tr_white")
        self.assertEqual((len(tl.seams), tl.seams[0].kind, tl.seams[0].pre), (1, "tr_white", 30 * F))
        with self.assertRaises(ops.EditError):
            ops.set_transition(tl, a.id, b.id, "tr_black", pre=121 * F, post=0)
        # 클립 맨 뒤: 페이드 아웃 (디졸브는 검은 화면으로)
        tl2 = ops.set_transition(tl, b.id, "", "tr_dissolve")
        out = [x for x in tl2.seams if x.right == ""][0]
        self.assertEqual((out.kind, out.pre, out.post), ("tr_black", 24 * F, 0))
        # 맨 앞 페이드 인
        tl2 = ops.set_transition(tl2, "", a.id, "tr_black")
        self.assertEqual(len(tl2.seams), 3)
        ops.check(tl2, ed.media_dur())
        # 클립을 짧게 다듬으면 전환도 클립 안으로 줄어든다
        tl3 = ops.trim(tl2, a.id, "out", a.end - 100 * F, ripple=True)
        a3 = vclips(tl3)[0]
        sx = [x for x in tl3.seams if x.left == a3.id and x.right][0]
        self.assertLessEqual(sx.pre, a3.dur)
        ops.check(tl3, ed.media_dur())
        # 떼어 놓으면 두 클립 사이 전환은 사라지고, 앞뒤 페이드는 남는다
        tl4 = ops.delete_clips(tl2, [b.id], ripple=False, linked=False)
        self.assertEqual(sorted(x.kind for x in tl4.seams), ["tr_black"])
        # 지우기
        tl5 = ops.remove_seam(tl2, tl2.seams[0].id)
        self.assertEqual(len(tl5.seams), 2)
        # 나누면 끝 쪽 전환은 오른쪽 조각으로
        tl6 = ops.split(tl2, 60 * F)
        right = vclips(tl6)[1]
        self.assertTrue(any(x.left == right.id and x.right == b.id for x in tl6.seams))
        self.assertTrue(any(x.right == vclips(tl6)[0].id and not x.left for x in tl6.seams))

    def test_transition_zone(self):
        ed = editor(2)
        a, b = vclips(ed.timeline)
        tl = ops.set_transition(ed.timeline, a.id, b.id, "tr_dissolve", pre=10 * F, post=4 * F)
        segs = resolve.video_segments(tl, {"m1": "s1", "m2": "s2"}, cached=lambda k: True)
        cache = [g for g in segs if g.kind == "cache"]
        self.assertEqual((cache[0].start, cache[0].dur), (110 * F, 14 * F))
        self.assertEqual(sum(g.dur for g in segs), tl.end)
        # 결과 규격이 바뀌면 열쇠가 바뀐다
        k1 = cache[0].ref
        tl2 = replace(tl, size=(1280, 720))
        k2 = [g for g in resolve.video_segments(tl2, {"m1": "s1", "m2": "s2"}, cached=lambda k: True) if g.kind == "cache"][0].ref
        self.assertNotEqual(k1, k2)

    def test_nfc_zone_fallback(self):
        """옆 클립 색감이 바뀌어 처리 화면을 다시 만드는 동안: 자리가 같으면 바로 전 처리 화면을 튼다."""
        ed = editor(2)
        a, b = vclips(ed.timeline)
        tl = ops.set_nfc_seam(ed.timeline, a.id, b.id, a.src_in + a.dur, b.src_in, pre=6 * F, post=6 * F,
                              p={"method": "morph", "cand": {"a": 1}})
        sigs, have, prev = {"m1": "s1", "m2": "s2"}, set(), {}
        segs = resolve.video_segments(tl, sigs, cached=lambda k: k in have, prev=prev)
        k1 = next(g.wait for g in segs if g.wait)
        have.add(k1)
        segs = resolve.video_segments(tl, sigs, cached=lambda k: k in have, prev=prev)
        self.assertTrue(any(g.kind == "cache" and g.ref == k1 for g in segs))
        _, b2 = tl.find(b.id)
        tl2 = ops._map_clip(tl, b.id, lambda c: replace(c, fx=c.fx + (Fx("color_match", "cm", p={"x": 1}),)))
        segs = resolve.video_segments(tl2, sigs, cached=lambda k: k in have, prev=prev)
        z = next(g for g in segs if g.kind == "cache")
        self.assertEqual(z.ref, k1)                 # 전 화면
        self.assertTrue(z.wait and z.wait != k1)    # 새 화면은 계속 만든다
        # 자른 자리가 바뀌면 전 화면을 쓰지 않는다
        tl3 = ops.set_nfc_seam(tl, a.id, b.id, a.src_in + a.dur - 2 * F, b.src_in, pre=6 * F, post=6 * F,
                               p={"method": "morph", "cand": {"a": 1}})
        segs = resolve.video_segments(tl3, sigs, cached=lambda k: k in have, prev=prev)
        self.assertFalse(any(g.kind == "cache" and g.ref == k1 for g in segs))

    def test_seam_score(self):
        """점수: 이어진 화면은 0에 가깝고, 두 화면이 겹쳐 비친 디졸브는 벌점. 순위는 거의 같으면 바로 붙이기가 먼저."""
        import numpy as np
        import cv2
        from nfcedit import seamscore as sc
        from nfcedit.seams import SeamDesk
        rng = np.random.default_rng(3)
        base = cv2.GaussianBlur(rng.integers(0, 255, (270, 480)).astype(np.float32), (0, 0), 1.5) * 2 - 128

        def at(x):
            m = np.float32([[1, 0, x], [0, 1, 0]])
            return np.clip(cv2.warpAffine(base, m, (480, 270), borderMode=cv2.BORDER_WRAP) + rng.normal(0, 1, base.shape), 0, 255).astype(np.uint8)
        cut = [at(2.0 * i) for i in range(60)]
        s_cut = sc.score(cut, 30, 30)
        ghost = list(cut)
        for k, i in enumerate(range(30, 36)):        # 겹쳐 비침: 6장 동안 12px 어긋난 두 장을 섞음
            w = (k + 1) / 7
            ghost[i] = cv2.addWeighted(at(2.0 * i), 1 - w, at(2.0 * i + 12), w, 0)
        s_gh = sc.score(ghost, 30, 36)
        self.assertLess(s_cut["total"], 0.3)
        self.assertGreater(s_gh["blur"], 0.5)
        mk = lambda key, t, r=0: {"key": key, "pick": 0, "rank": r, "label": key, "opts": {}, "where": "", "score": {"total": t}}
        rk = SeamDesk._ranking([mk("morph", 0.20), mk("dissolve", 0.22), mk("cut", 0.35)])
        self.assertEqual(rk[0]["key"], "cut")             # 거의 같으면 화면을 덜 건드리는 쪽
        rk = SeamDesk._ranking([mk("morph", 0.20), mk("cut", 1.5)])
        self.assertEqual(rk[0]["key"], "morph")           # 바로 붙이기가 확실히 나쁘면 그대로 모핑

    def test_seam_fit(self):
        """고정 보정: 가로·세로 크기가 다르게 찍힌 뒤 영상을 앞 영상에 맞춘다 / 같은 화면은 건드리지 않는다."""
        import numpy as np
        import cv2
        from nfcedit import seamfit as sf
        rng = np.random.default_rng(3)
        base = cv2.GaussianBlur((rng.random((540, 960)) * 255).astype(np.uint8), (0, 0), 3)
        a = cv2.cvtColor(cv2.normalize(base, None, 0, 255, cv2.NORM_MINMAX), cv2.COLOR_GRAY2BGR)
        M = np.array([[1 / 1.012, 0, 6], [0, 1 / 1.03, -4]], np.float32)          # 뒤 영상: 조금 작게·옮겨 찍힘
        b = cv2.warpAffine(a, M, (960, 540), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        f = sf.estimate(a, b)
        self.assertIsNotNone(f)
        self.assertAlmostEqual(f["sy"] / f["sx"], 1.03 / 1.012, delta=0.005)     # 가로·세로 크기 차이 (가장자리 확대 포함)
        self.assertLessEqual(f["zoom"], 1.02)
        self.assertLess(f["after"], f["before"] * 0.5)
        fixed = sf.apply(b, f["m"])
        c = (slice(60, 480), slice(100, 860))
        self.assertLess(np.abs(fixed[c].astype(float) - a[c]).mean(), np.abs(b[c].astype(float) - a[c]).mean() * 0.4)
        self.assertIsNone(sf.estimate(a, a.copy()))
        self.assertIn("가로", sf.describe(f))

    def test_seam_locate(self):
        """이어진 시점: 뒤 영상 첫 장이 앞 영상 몇 번과 같은 순간인지 → 되감김 장수."""
        import numpy as np
        import cv2
        from nfcedit import seamfit as sf
        rng = np.random.default_rng(5)
        big = cv2.GaussianBlur((rng.random((700, 1400)) * 255).astype(np.uint8), (0, 0), 4)
        big = cv2.cvtColor(cv2.normalize(big, None, 0, 255, cv2.NORM_MINMAX), cv2.COLOR_GRAY2BGR)
        frames = [np.ascontiguousarray(big[40:310, 10 + 9 * i:490 + 9 * i]) for i in range(40)]  # 화면이 옆으로 흐름
        loc = sf.locate(lambda i: frames[i], 39, 39, frames[20], back=30, fwd=0, step=4)
        self.assertEqual(loc["at"], 20)
        self.assertEqual(loc["delta"], 19)
        self.assertTrue(loc["clear"])

    def test_seam_check(self):
        """자체 검사: 컷에서 평소 움직임보다 크게 튀면 통과 못 함."""
        import numpy as np
        from nfcedit import seamscore as sc
        rng = np.random.default_rng(1)
        img = (rng.random((270, 480)) * 255).astype(np.uint8)
        smooth = [np.roll(img, k, axis=1) for k in range(40)]
        self.assertTrue(sc.check(smooth, 20, 20)["pass"])
        jump = smooth[:20] + [np.roll(x, 60, axis=0) for x in smooth[20:]]
        self.assertFalse(sc.check(jump, 20, 20)["pass"])
        # 처리 구간이 길어도 컷 뒤 SEAM_W걸음만 컷 연결로 본다: 그 뒤 뒤 영상이 빨라지는 것은 탓하지 않음
        fast = smooth[:30] + [np.roll(smooth[29], 3 * k, axis=1) for k in range(1, 30)]
        self.assertTrue(sc.check(fast, 20, 40)["pass"])
        # 거의 멈춘 영상: 평소 움직임이 0에 가까워도 변화 자체가 작으면 통과
        still = [img.copy() for _ in range(40)]
        still[21] = np.clip(img.astype(int) + 1, 0, 255).astype(np.uint8)
        self.assertTrue(sc.check(still, 20, 20)["pass"])

    def test_seam_fit_fx(self):
        """고정 보정 효과: 뒤 클립에 색감 맞춤보다 먼저 걸리고, 처리 전 비교 때는 꺼지고, 다시 적용하면 바뀐다."""
        ed = editor(2)
        a, b = vclips(ed.timeline)
        fit = {"m": [1.01, 0, -0.005, 0, 1.02, -0.01], "sx": 1.01, "sy": 1.02, "dx": 0.0, "dy": 0.0}
        tl = ops.set_nfc_seam(ed.timeline, a.id, b.id, a.src_in + a.dur, b.src_in, p={"method": "cut"},
                              grade={"gk": "g-x", "base": 0, "b": 0}, fit=fit)
        b2 = tl.find(b.id)[1]
        self.assertEqual([x.kind for x in b2.fx], ["fit", "grade"])
        k = resolve.fx_key("s2", b2.fx)
        self.assertIsNotNone(k)
        self.assertNotEqual(k, resolve.fx_key("s2", tuple(x for x in b2.fx if x.kind != "fit")))
        self.assertIsNone(resolve.fx_key("s2", b2.fx, bypass=True))
        tl2 = ops.set_nfc_seam(tl, a.id, b.id, a.src_in + a.dur, b.src_in, p={"method": "plain"})
        self.assertEqual(tl2.find(b.id)[1].fx, ())

    def test_sound_fx_ops(self):
        """소리 손질: 배경음악 없애기는 소리 클립에만 한 번에, 구간 채우기는 소재 시간으로 (트랙 지정), 끄고 되돌리기."""
        from nfcedit.sound import clip_spec, spec_of
        ed = editor(2)
        tl = ed.timeline
        a1, a2 = aclips(tl)
        t1 = ops.set_nobgm(tl, [a1.id, a2.id, vclips(tl)[0].id], {"strong": True, "x": 1})
        self.assertEqual([x.kind for x in aclips(t1)[0].fx], ["nobgm"])
        self.assertEqual(aclips(t1)[0].fx[0].p, {"strong": True, "voice": False, "denoise": False, "loud": False})
        self.assertEqual(vclips(t1)[0].fx, ())                                          # 영상 클립에는 붙지 않음
        fid = aclips(t1)[0].fx[0].id
        t1b = ops.set_nobgm(t1, [a1.id], {"strong": False})
        self.assertEqual(aclips(t1b)[0].fx[0].id, fid)                                   # 설정만 바뀌고 효과는 하나
        t2 = ops.fill_range(t1, 10 * F, 20 * F, track_ids=["a1"])
        f = next(x for x in aclips(t2)[0].fx if x.kind == "fill")
        self.assertEqual(f.p["ranges"], [[10 * F, 20 * F]])
        self.assertEqual(clip_spec(aclips(t2)[0])["fills"], [[10 * F, 20 * F]])
        self.assertEqual(clip_spec(aclips(t2)[0])["bgm"]["strong"], True)
        t3 = ops.unfill_range(t2, 12 * F, 14 * F, track_ids=["a1"])
        self.assertEqual(next(x for x in aclips(t3)[0].fx if x.kind == "fill").p["ranges"], [[10 * F, 12 * F], [14 * F, 20 * F]])
        self.assertIsNone(clip_spec(aclips(ops.set_nobgm(tl, [a1.id], None))[0]))
        lay = resolve.audio_layout(t2)
        self.assertTrue(spec_of(lay[0].fx))
        self.assertIsNone(spec_of(resolve.audio_layout(t2, bypass=True)[0].fx))       # 처리 전 비교는 손질을 뺀다
        with self.assertRaises(ops.EditError):
            ops.set_nobgm(tl, [vclips(tl)[0].id], {})
        from nfsound import clean
        k1 = clean.result_key("s", clip_spec(aclips(t2)[0]))
        k2 = clean.result_key("s", clip_spec(aclips(t3)[0]))
        self.assertNotEqual(k1, k2)
        self.assertEqual(clean.sep_key("s", {"strong": True}), clean.sep_key("s", {"strong": True, "voice": False}))

    def test_fill_hides_click(self):
        """구간 채우기: 고른 구간의 튀는 소리(딩)를 같은 소리의 비슷한 배경 소리로 덮는다. 구간 밖은 그대로."""
        import numpy as np
        from nfsound import fill
        sr = 48000
        rng = np.random.default_rng(3)
        n = sr * 6
        t = np.arange(n) / sr
        bg = (0.05 * rng.standard_normal(n) + 0.03 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        x = np.stack([bg, bg], axis=1)
        a, b = int(1.0 * sr), int(1.4 * sr)
        x[a:b] += (0.6 * np.sin(2 * np.pi * 1760 * t[a:b]) * np.exp(-(t[a:b] - 1.0) * 6))[:, None].astype(np.float32)
        plans = fill.plan(x, sr, [(a, b, "bg")])
        self.assertEqual(plans[0]["kind_used"], "bg")
        y = fill.apply(x, plans)
        rms = lambda v: float(np.sqrt((v ** 2).mean()))
        self.assertLess(rms(y[a:b]), 1.6 * rms(bg[a:b]))                                # 딩이 사라지고 배경 크기 정도
        self.assertGreater(rms(y[a:b]), 0.5 * rms(bg[a:b]))                             # 비워 두지 않음
        self.assertTrue(np.array_equal(y[: a - int(0.1 * sr)], x[: a - int(0.1 * sr)]))
        self.assertTrue(np.array_equal(y[b + int(0.1 * sr):], x[b + int(0.1 * sr):]))
        y2 = fill.apply(x, fill.plan(x, sr, [(a, b, "mute")]))
        self.assertLess(rms(y2[a + 2000:b - 2000]), 1e-6)
        short = x[: sr // 2]                                                              # 쓸 만한 곳이 없으면 무음으로
        p2 = fill.plan(short, sr, [(1000, sr // 2 - 1000, "bg")])
        self.assertEqual(p2[0]["kind_used"], "mute")

    def test_diag_checks_follow_edits(self):
        """진단: 측정값으로 흰 번쩍·튀는 소리를 찾고, 고침을 미리 보기(기록 없음)·적용(되돌리기 한 번)하면 위치를 따라간다."""
        try:
            import numpy  # noqa: F401
            from nfcedit import diagchecks  # noqa: F401
        except Exception:      # noqa: BLE001
            self.skipTest("numpy 없음")
        from nfcore import diagnose as dg
        ed = editor(2)
        mean = [100.0] * 120
        mean[50] = 250.0
        a_env = [-30.0] * 500
        a_peak = [-20.0] * 500
        for i in (300, 301):
            a_env[i], a_peak[i] = -5.0, -1.0
        data = {"sig1": {"v": {"mean": mean, "std": [30.0] * 120, "diff": [1.0] * 120}, "a": {"env": a_env, "peak": a_peak, "zero": []}}}
        probe = type("P", (), {"get": lambda self, m: data.get(m.sig) if m else None})()
        fs = dg.run(ed.project, probe=probe, only={"flash", "pop"})
        kinds = sorted(f.kind for f in fs)
        self.assertEqual(kinds, ["flash", "pop"])
        fl = next(f for f in fs if f.kind == "flash")
        self.assertEqual(dg.locate(ed.timeline, fl)[0]["t0"], 50 * F)
        prev = dg.preview(ed.timeline, fl, "cut", ed.media_dur())
        self.assertEqual(ed.timeline.end - prev.end, F)
        rev = ed.history.rev
        dg.apply(ed, fl, "cut")
        self.assertEqual(ed.history.rev, rev + 1)
        self.assertEqual(ed.project.diag[fl.id], "applied")
        self.assertEqual(dg.open_findings(ed.project, fs), [next(f for f in fs if f.kind == "pop")])
        ed.undo()
        self.assertEqual(len(dg.open_findings(ed.project, fs)), 2)

    def test_bypass_turns_off_color_match(self):
        """처리 전 비교(비교 화면 전·후): 색감·선명도 맞춤도 끈 모습이다. 다른 효과(펀치 인 등)는 그대로."""
        from nfcore import resolve
        from nfcore.model import Fx
        cm = Fx("color_match", "colormatch", p={"ck": "a", "strength": 1.0})
        self.assertIsNotNone(resolve.fx_key("s", (cm,)))
        self.assertIsNone(resolve.fx_key("s", (cm,), bypass=True))
        gr = Fx("speed", "p1", p={"z": 1.2})
        self.assertEqual(resolve.fx_key("s", (cm, gr), bypass=True), resolve.fx_key("s", (gr,)))

    def test_player_panel_hidden_offscreen(self):
        """재생 화면 패널: 숨길 때는 화면 밖으로도 옮기고, 영상을 넣은 뒤 다시 맞추면 숨긴 채로 남는다 (질문 창을 가리지 않게)."""
        from nfcedit.player import WinHost

        class P:
            def __init__(self, x=0, y=0):
                self.X, self.Y = x, y

        class Panel:
            Visible, Location, Size = False, None, None

            def BringToFront(self):
                self.front = True

        h = WinHost.__new__(WinHost)
        h.Point, h.Size = P, lambda w, hh: (w, hh)
        h.form = type("F", (), {"webview": type("W", (), {"Location": P(0, 0)})()})()
        h.ui = lambda fn: fn()
        h.panels, h.dpr, h.last = {"main": Panel()}, 1.0, {}
        pn = h.panels["main"]
        h.place("main", {"x": 10, "y": 20, "w": 640, "h": 360, "show": True})
        self.assertTrue(pn.Visible)
        self.assertEqual((pn.Location.X, pn.Location.Y), (10, 20))
        h.place("main", {"x": 10, "y": 20, "w": 640, "h": 360, "show": False})
        self.assertFalse(pn.Visible)
        self.assertLess(pn.Location.X, -10000)
        pn.Visible = True                      # 재생 엔진이 창을 다시 띄웠다고 치고
        h.reapply("main")
        self.assertFalse(pn.Visible)
        self.assertLess(pn.Location.X, -10000)
        self.assertEqual(pn.Size, (640, 360))
        h.place("main", {"x": 10, "y": 20, "w": 640, "h": 360, "show": True})
        h.place("main", {"x": 10, "y": 20, "w": 640, "h": 360})    # 보임 값이 빠지면(화면 쪽 빈 값) 숨김으로
        self.assertFalse(pn.Visible)

    def test_compare_off_at_start(self):
        """비교 화면은 프로그램을 켤 때 늘 꺼진 채로 (저장해 둔 값이 켜짐이어도)."""
        import json
        import tempfile
        from nfcedit.api import Api
        d = tempfile.mkdtemp()
        a = Api(d)
        a.set_setting("compare", True)
        a._save_settings()
        b = Api(d)
        self.assertFalse(b._settings["compare"])

    def test_task_bar_counts_follow_up(self):
        """진행 카드: 컷 연결 자리마다 한 장 — 그 자리의 뒷일(적용·선명도 맞춤 …)까지 끝나야 끝난다.
        노캣 말풍선은 묶음 전체에서 '끝난 곳 / 전체'."""
        from nfcedit.tasks import Tasks
        from nfcore.jobs import Job

        class Q:
            def __init__(self):
                self.jobs = []

            def pending(self):
                return [j for j in self.jobs if j.status in ("wait", "run")]

        class A:
            def __init__(self):
                self._q = Q()
                self._export = None
                self._sound = type("S", (), {"parts": {}, "st": {}})()

            def _notify(self, e):
                pass

        api = A()
        t = Tasks(api)

        def add(kind, i, tag):
            j = Job(id=i, kind=kind, fn=None, tag=tag)
            api._q.jobs.append(j)
            t.on_job(j, "add")
            return j

        def end(j):
            j.status = "done"
            t.on_job(j, "done")

        def card(tag):
            v = [x for x in t.view() if x["id"] == "cut:" + tag]
            return v[0] if v else None

        def bubble():
            v = [x for x in t.view() if x["id"] == "cutwork"]
            return v[0]["bubble"] if v else None

        a, b = add("seam", 1, "c1-c2"), add("seam", 2, "c2-c3")
        self.assertIsNotNone(card("c1-c2")); self.assertIsNotNone(card("c2-c3"))     # 자리마다 한 장
        self.assertEqual(bubble(), "Processing cuts 0/2")
        a.status = "run"; a.progress = 0.5
        self.assertGreater(card("c1-c2")["f"], 0.4)
        end(a)
        self.assertIsNone(card("c1-c2"))                 # 이 자리 끝 → 카드 끝 (화면은 Done!)
        self.assertEqual(bubble(), "Processing cuts 1/2")   # 말풍선 = 끝난 곳 수
        s1 = add("seamprep", 3, "c2-c3")
        end(b)
        c = card("c2-c3")
        self.assertIsNotNone(c)                          # 이음매는 끝났어도 뒷일이 남아 카드가 남음
        self.assertLess(c["f"], 0.99 + 1e-9)
        self.assertGreater(c["f"], 0.4)
        self.assertIn("처리 중", c["title"])
        s1.status = "run"
        self.assertIn("처리 화면 준비하는 중", card("c2-c3")["detail"])
        end(s1)
        self.assertIsNone(card("c2-c3"))
        self.assertIsNone(bubble())

    def test_sound_tab_ops(self):
        """소리 탭: 음량(무음~+12dB)·페이드(나누면 바깥쪽에만)·겹쳐 잇기(소재 여유만큼, 모자라면 안쪽에서)."""
        ed = editor(2)
        tl = ed.timeline
        a1, a2 = aclips(tl)
        t1 = ops.set_audio(tl, a1.id, db=20)
        self.assertEqual(next(x for x in aclips(t1)[0].fx if x.kind == "gain").p["db"], 12.0)
        self.assertEqual(aclips(ops.set_audio(t1, a1.id, db=0))[0].fx, ())               # 0dB면 효과를 뗀다
        t2 = ops.set_audio(tl, a1.id, fin=24 * F, fout=24 * F)
        f = next(x for x in aclips(t2)[0].fx if x.kind == "fade")
        self.assertEqual((f.p["fin"], f.p["fout"]), (24 * F, 24 * F))
        t2b = ops.set_audio(t2, a1.id, fin=200 * F)                                        # 겹치면 바꾼 쪽을 줄임
        f = next(x for x in aclips(t2b)[0].fx if x.kind == "fade")
        self.assertEqual(f.p["fin"] + f.p["fout"], a1.dur)
        t3 = ops.split(t2, 60 * F, clip_ids=[a1.id])
        l, r = [c for c in aclips(t3) if c.media == a1.media][:2]
        fl = next(x for x in l.fx if x.kind == "fade").p
        fr = next(x for x in r.fx if x.kind == "fade").p
        self.assertEqual((fl["fin"], fl["fout"], fr["fin"], fr["fout"]), (24 * F, 0, 0, 24 * F))
        with self.assertRaises(ops.EditError):
            ops.set_audio(tl, vclips(tl)[0].id, db=3)
        md = ed.media_dur()
        x = ops.set_xfade(tl, a1.id, a2.id, 12 * F, media_dur=md)                          # 두 영상 모두 처음부터 끝까지: 여유 없음
        s = next(y for y in x.seams if y.kind == "xfade")
        self.assertEqual((s.pre, s.post, s.p["len"], s.p["inner"]), (0, 0, 12 * F, 12 * F))
        e = resolve._audio_edges(x)
        self.assertEqual((e[a1.id]["fout"], e[a2.id]["fin"]), (6 * F, 6 * F))
        y = ops.set_xfade(t3, l.id, r.id, 12 * F, media_dur=md)                            # 한 클립을 나눈 두 조각: 여유 있음
        s = next(z for z in y.seams if z.kind == "xfade" and z.left == l.id)
        self.assertEqual((s.pre + s.post, s.p["inner"]), (12 * F, 0))
        self.assertEqual([z for z in ops.set_xfade(x, a1.id, a2.id, 0).seams if z.kind == "xfade"], [])
        lay = resolve.audio_layout(t2)
        self.assertEqual((lay[0].cstart, lay[0].cend), (a1.start, a1.end))
        self.assertEqual((resolve.audio_layout(tl)[0].cstart, resolve.audio_layout(tl)[0].cend), (0, 0))   # 페이드가 없으면 자리를 적지 않음

    def test_one_color_match_per_clip(self):
        """한 클립에 색 맞춤은 하나만: 컷 체크리스트(컷 연결) 색 맞춤과 우클릭 색감만 맞추기는 나중 것이 대신한다."""
        from nfcore.model import Fx
        ed = editor(2)
        tl = ed.timeline
        a, b = vclips(tl)
        md = ed.media_dur()
        user = Fx("color_match", ops.USER_MATCH, p={"ck": "c-u", "strength": 1.0, "sharp": 1.0})
        t1 = ops.set_fx(tl, b.id, user)
        m = {"ck": "c-s", "strength": 1.0, "sharp": 1.0}
        t2 = ops.set_nfc_seam(t1, a.id, b.id, 120 * F, 0, p={"method": "hardcut"}, match=m, media_dur=md)
        self.assertEqual([x.id for x in vclips(t2)[1].fx], [ops.SEAM_MATCH])            # 컷 체크리스트가 우클릭 것을 대신함
        t3 = ops.set_user_match(t2, b.id, user, drop=[ops.SEAM_MATCH])
        self.assertEqual([x.id for x in vclips(t3)[1].fx], [ops.USER_MATCH])            # 우클릭이 컷 체크리스트 것을 대신함
        t4 = ops.set_nfc_seam(t3, a.id, b.id, 120 * F, 0, p={"method": "plain"}, media_dur=md)
        self.assertEqual([x.id for x in vclips(t4)[1].fx], [ops.USER_MATCH])            # 색을 안 맞추는 처리는 그대로 둠
        t5 = ops.clear_nfc_seam(t2, a.id, b.id, 120 * F, 0, media_dur=md)
        self.assertEqual(vclips(t5)[1].fx, ())

    def test_match_fx_ramp(self):
        """이어짐 선명도 맞춤: 처리 구간이 끝난 뒤 정해진 장수 동안 서서히."""
        from nfcedit import seamwork as sw
        import numpy as np
        seen = []

        class R:
            def apply(s, f, i, color, sharp):
                seen.append(round(sharp, 2))
                return f
        mp = sw.MatchPlus(None, type("X", (), {"info": {"de_before": 1, "de_after": 2}, "apply": R().apply})(), 0)
        fx = sw.MatchFx(mp, 0.0, 1.0, ramp=[100, 24])
        for f in (90, 100, 112, 124, 200):
            fx(np.zeros((2, 2, 3), np.uint8), f)
        self.assertEqual(seen, [0.0, 0.0, 0.5, 1.0, 1.0])

    def test_match_plus_choice(self):
        """색감만 맞추기: 같은 물체 짝 방식이 색 차이를 줄이면 그 방식, 아니면 영역별, 둘 다 못 줄이면 색은 그대로."""
        from nfcedit import seamwork as sw
        import numpy as np

        class F:
            def __init__(s, info, add):
                s.info, s.add = info, add
            def apply(s, f, *a):
                return np.clip(f.astype(int) + s.add * (a[1] if len(a) > 1 else a[0]), 0, 255).astype(np.uint8)
        rm = F({"de_before": 3.0, "de_after": 1.0, "sharp": {"gain": 0.0}}, 1)
        f = np.full((4, 4, 3), 100, np.uint8)
        mp = sw.MatchPlus(F({"method": "pairs", "de_before": 2.0, "de_after": 1.0}, 10), rm, 5)
        self.assertEqual(mp.use, "objects")
        mp = sw.MatchPlus(F({"method": "pairs", "de_before": 2.0, "de_after": 2.1}, 10), rm, 5)
        self.assertEqual(mp.use, "region")
        mp = sw.MatchPlus(None, F({"de_before": 1.0, "de_after": 1.2, "sharp": {}}, 1), 5)
        self.assertEqual((mp.use, mp.info["de_after"]), ("none", 1.0))

    def test_region_match(self):
        """장면이 다른 숏의 색·선명도 맞추기: 색 차이가 줄고, 흐린 얼굴은 잔결을 키우며, 강도 0이면 그대로."""
        import cv2
        import numpy as np
        from nfc import regionmatch as RM

        def scene(skin, blur):
            img = np.zeros((270, 480, 3), np.uint8); img[:] = (60, 30, 20)                    # 밤 배경 (푸른 빛)
            cv2.rectangle(img, (0, 180), (480, 270), (40, 55, 75), -1)                          # 갈색 옷
            rng = np.random.default_rng(3)
            face = np.clip(np.array(skin, np.float32) + rng.normal(0, 14, (120, 100, 3)), 0, 255).astype(np.uint8)
            img[50:170, 190:290] = face
            return cv2.GaussianBlur(img, (0, 0), blur) if blur else img

        class Src:
            def __init__(self, fr):
                self.fr, self.n = fr, len(fr)

            def get(self, i):
                return self.fr[int(i)]
        ref = Src([scene((120, 140, 175), 0) for _ in range(48)])
        tgt = Src([scene((125, 130, 190), 2.0) for _ in range(48)])     # 더 붉은 피부 + 흐림
        rm = RM.RegionMatch(ref, tgt, threading.Event())   # 편집기는 is_set() 모양을 넘긴다
        self.assertLess(rm.info["de_after"], rm.info["de_before"])
        self.assertGreater(rm.info["sharp"]["gain"], 0.3)
        f = tgt.get(10)
        self.assertTrue(np.array_equal(rm.apply(f, 10, 0.0, 0.0), f))
        g = rm.apply(f, 10)
        self.assertEqual((g.shape, g.dtype), (f.shape, f.dtype))
        L = lambda x: cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(np.float32)
        det = lambda x: float(np.abs(L(x) - cv2.GaussianBlur(L(x), (0, 0), 1.0))[60:160, 200:280].mean())
        self.assertGreater(det(g), det(f) * 1.2)

    def test_seam_kind_bars(self):
        import numpy as np
        from nfcedit import seamkind as sk
        rng = np.random.default_rng(1)
        f = rng.integers(40, 200, (270, 480, 3), dtype=np.uint8)
        lb = f.copy(); lb[:35] = 0; lb[-35:] = 0
        self.assertEqual(sk.bars([lb, lb]), (35, 35, 0, 0))
        self.assertEqual(sk.bars([f, f]), (0, 0, 0, 0))
        dark = f.copy(); dark[:35] = 0                       # 한쪽만 어두운 것은 띠가 아님
        self.assertEqual(sk.bars([dark]), (0, 0, 0, 0))

    def test_seam_kind_transition(self):
        """전환 효과: 흰 화면에서 급히 어두워지는 시작(플래시)·검은 화면으로 끝나는 페이드는 전환, 그냥 밝은 화면은 아님."""
        import numpy as np
        from nfcedit import seamkind as sk
        mid = [np.full((27, 48), 60, np.uint8)] * 30
        flash = [np.full((27, 48), v, np.uint8) for v in (230, 170, 120, 80, 62)] + mid[:25]
        self.assertEqual(sk.transition(mid, flash)["side"], "b")
        self.assertEqual(sk.transition(mid, flash)["what"], "흰 화면")
        fade = mid[:25] + [np.full((27, 48), v, np.uint8) for v in (50, 35, 20, 8, 3)]
        self.assertEqual(sk.transition(fade, mid)["what"], "검은 화면")
        bright = [np.full((27, 48), 220, np.uint8)] * 30          # 내내 밝은 장면 (눈밭 등)은 전환이 아님
        self.assertIsNone(sk.transition(mid, bright))
        self.assertIsNone(sk.transition(mid, mid))

    def test_conform_text(self):
        """프레임 정리 결과 설명: 복사 프레임 뺌 / 한 장씩 뺌 / 24fps는 설명 없음."""
        from nfcedit import media as M
        dup = M.conform_info({"type": "dup", "fps_in": 30.0, "n_in": 150, "map": [(j, j, 0.0) for j in range(120)],
                              "dropped": 30})
        self.assertEqual((dup["n"], dup["dropped"]), (120, 30))
        self.assertIn("복사 프레임 30장", M.conform_text(dup))
        self.assertIn("실제 24fps", M.conform_text(dup, short=True))
        drop = M.conform_info({"type": "drop", "fps_in": 30.0, "map": [(j, j, 0.0) for j in range(120)]})
        self.assertIn("다섯 장 중 한 장", M.conform_text(drop))
        self.assertIn("끊겨", M.conform_text(dict(dup, skipped=True)))
        self.assertEqual(M.conform_text(dict(drop, skipped=True)), "")
        self.assertEqual(M.conform_text({"type": "24"}), "")
        self.assertEqual(M.conform_text({}), "")

    def test_fallback_audio(self):
        """섞은 소리가 준비되기 전 소리: 소리 없는 클립·무음 표시 자리는 무음으로 채워 뒤 클립 소리가 앞당겨지지 않는다."""
        ed = editor(2)
        tl = ed.timeline
        rows = resolve.fallback_audio(tl, lambda m: m != "m1")
        self.assertEqual(rows, [(None, 0, 120 * F), ("m2", 0, 120 * F)])
        self.assertEqual(sum(r[2] for r in rows), tl.end)
        tl2 = ops.silence(tl, 130 * F, 140 * F)
        rows = resolve.fallback_audio(tl2)
        self.assertEqual(rows, [("m1", 0, 120 * F), ("m2", 0, 10 * F), (None, 0, 10 * F), ("m2", 20 * F, 100 * F)])
        self.assertEqual(sum(r[2] for r in rows), tl2.end)

    def test_still_detect(self):
        """정지 찾기: 움직이다 멈춘 끝·멈췄다 움직이는 시작만 찾고, 원래 느린 장면은 멈춤으로 보지 않는다."""
        import numpy as np
        from nfcedit import stillcut as st
        import cv2
        rng = np.random.default_rng(1)
        base = cv2.GaussianBlur(rng.integers(0, 255, (st.H, st.W)).astype(np.float32), (0, 0), 2) * 3 - 255

        def clip(moving, still, speed=3.0):
            out = []
            for i in range(moving):
                m = np.float32([[1, 0, i * speed], [0, 1, 0]])
                out.append(cv2.warpAffine(base, m, (st.W, st.H), borderMode=cv2.BORDER_WRAP)
                           + rng.normal(0, 0.6, base.shape))
            for _ in range(still):
                out.append(out[-1] + rng.normal(0, 0.6, base.shape))
            return [np.clip(x, 0, 255).astype(np.uint8) for x in out]
        self.assertEqual(st.tail_still(clip(72, 24)), 25)
        self.assertEqual(st.tail_still(clip(96, 0)), 0)
        self.assertEqual(st.head_still(clip(72, 15)[::-1]), 16)
        slow = clip(96, 0, speed=0.15)                 # 아주 느리게 계속 움직이는 장면
        self.assertIn(st.tail_still(slow), (0, None))

        low = (base - 128) * 0.08 + 128                 # 실제 영상처럼 차이가 작은 화면

        def settle(moving, hold, speed=1.0, slow=0.4):
            out, x = [], 0.0
            for i in range(moving + hold):
                x += speed if i < moving else slow
                m = np.float32([[1, 0, x], [0, 1, 0]])
                out.append(cv2.warpAffine(low, m, (st.W, st.H), borderMode=cv2.BORDER_WRAP) + rng.normal(0, 0.6, base.shape))
            return [np.clip(f, 0, 255).astype(np.uint8) for f in out]
        k, level = st._info(settle(72, 28), True)      # 움직이다 거의 멈춰 머무는 끝 → 정지인지 물을 '머무는 동작'
        self.assertEqual(level, "hold")
        self.assertTrue(24 <= k <= 30, k)
        self.assertIsNone(st._info(settle(0, 100, slow=0.4), True))   # 처음부터 끝까지 느린 장면은 묻지 않는다
        self.assertEqual(st._info(clip(72, 24), True), (25, "still"))

    def test_image_clip(self):
        ed = editor(0)
        img = Media(id="i1", path="C:/a.png", kind="image", dur=ops.IMAGE_DUR, size=(800, 1200), sig="img")
        tl = ops.append_media(ed.timeline, img)
        c = vclips(tl)[0]
        self.assertEqual((c.dur, c.src_in), (ops.IMAGE_LEN, ops.IMAGE_IN))
        self.assertFalse(tl.track("a1").clips)                     # 소리 클립 없음
        md = {"i1": ops.IMAGE_DUR}
        tl = ops.trim(tl, c.id, "out", c.start + 600 * F)        # 길게 늘이기
        tl = ops.trim(tl, vclips(tl)[0].id, "in", -0)              # 앞쪽은 0에서 멈춤
        ops.check(tl, md)
        self.assertEqual(vclips(tl)[0].dur, 600 * F)

    def test_nfc_seam_retrim(self):
        ed = editor(3)
        tl0 = ed.timeline
        a, b, c = vclips(tl0)
        img = Media(id="i1", path="C:/a.png", kind="image", dur=ops.IMAGE_DUR, size=(300, 200), sig="img")
        tl = ops.place_image(tl0, img, 110 * F, track_id="v1", clip_id="im1")        # 컷(120F)에 걸친 이미지
        tl = ops.set_transition(tl, right=a.id, kind="tr_black", post=12 * F)          # 앞 클립 맨 앞 페이드
        md = {**ed.media_dur(), "i1": ops.IMAGE_DUR}
        g = {"gk": "g-1", "base": 0, "b": 3}
        t1 = ops.set_nfc_seam(tl, a.id, b.id, 114 * F, 4 * F, pre=3 * F, post=10 * F,
                              p={"method": "morph"}, grade=g, media_dur=md)
        ops.check(t1, md)
        A, B, C = vclips(t1)
        self.assertEqual((A.id, A.dur), (a.id, 114 * F))
        self.assertEqual((B.id, B.start, B.src_in, B.dur), (b.id, 114 * F, 4 * F, 116 * F))
        self.assertEqual(C.start, 230 * F)                                   # 뒤 클립 전체가 10프레임 당겨짐
        self.assertEqual([(x.start, x.dur, x.src_in) for x in aclips(t1)][:3],
                         [(0, 114 * F, 0), (114 * F, 116 * F, 4 * F), (230 * F, 120 * F, 0)])
        im = t1.tracks[2].clips[0]
        self.assertEqual((im.start, im.dur), (110 * F, ops.IMAGE_LEN - 10 * F))  # 위 트랙 이미지도 함께 당겨짐
        kinds = sorted(x.kind for x in t1.seams)
        self.assertEqual(kinds, ["nfc", "tr_black", "xfade"])
        s = next(x for x in t1.seams if x.kind == "nfc")
        self.assertEqual((s.pre, s.post, s.p["a_end"], s.p["b_start"]), (3 * F, 10 * F, 114 * F, 4 * F))
        self.assertEqual([x.kind for x in B.fx], ["grade"])
        # 늘리기: 처음 자리로 되돌리면(그냥 붙이기) 원래 배치와 같다
        t2 = ops.set_nfc_seam(t1, a.id, b.id, 120 * F, 0, p={"method": "plain"}, media_dur=md)
        self.assertEqual([(x.start, x.dur, x.src_in) for x in vclips(t2)], [(x.start, x.dur, x.src_in) for x in vclips(tl)])
        # 컷 체크리스트에서 다시 고르기: 처리를 걷어 내면 처음 배치·효과 없음·컷 연결 기록 없음 (소리 겹침은 남음)
        t3 = ops.clear_nfc_seam(t1, a.id, b.id, 120 * F, 0, media_dur=md)
        self.assertEqual([(x.start, x.dur, x.src_in) for x in vclips(t3)], [(x.start, x.dur, x.src_in) for x in vclips(tl)])
        self.assertEqual([x.kind for x in vclips(t3)[1].fx], [])
        self.assertEqual(sorted(x.kind for x in t3.seams), ["tr_black", "xfade"])
        self.assertEqual(t2.tracks[2].clips[0].start, 110 * F)
        s2 = next(x for x in t2.seams if x.kind == "nfc")                 # 그냥 붙이기도 고른 것으로 남는다
        self.assertEqual((s2.pre, s2.post, s2.p["method"]), (0, 0, "plain"))
        self.assertEqual(vclips(t2)[1].fx, ())
        # 소재 밖으로는 못 늘린다
        with self.assertRaises(ops.EditError):
            ops.seam_retrim(tl, a.id, b.id, 121 * F, 0, md)
        # 되돌리기 한 번
        ed2 = Editor(replace(ed.project, timeline=tl))
        ed2.do("set_nfc_seam", left=a.id, right=b.id, a_end=114 * F, b_start=4 * F, pre=3 * F, post=10 * F,
               p={"method": "morph"}, grade=g, media_dur=md)
        self.assertEqual(vclips(ed2.timeline)[2].start, 230 * F)
        ed2.undo()
        self.assertEqual(ed2.timeline, tl)

    def test_unsilence(self):
        ed = editor(1)
        tl = ops.silence(ed.timeline, 10 * F, 50 * F)
        self.assertTrue(ops.muted(tl, 20 * F, 30 * F))
        self.assertFalse(ops.muted(tl, 40 * F, 60 * F))
        t1 = ops.unsilence(tl, 20 * F, 30 * F)                       # 일부만 풀면 그 부분만
        self.assertEqual(aclips(t1)[0].fx[0].p["ranges"], [[10 * F, 20 * F], [30 * F, 50 * F]])
        t2 = ops.unsilence(tl, 0, 120 * F)                           # 모두 풀면 표시가 사라짐
        self.assertEqual(aclips(t2)[0].fx, ())

    def test_image_above_video(self):
        ed = editor(2)
        tl = ed.timeline
        a, b = vclips(tl)
        img = Media(id="i1", path="C:/a.png", kind="image", dur=ops.IMAGE_DUR, size=(4000, 1000), sig="img")
        small = Media(id="i2", path="C:/b.png", kind="image", dur=ops.IMAGE_DUR, size=(300, 200), sig="img2")
        # 영상 위에 놓으면 영상·소리 트랙 위에 새 트랙 (영상·소리는 맨 아래에 붙어 있음)
        tl1 = ops.place_image(tl, img, 30 * F, track_id="v1", clip_id="im1")
        self.assertEqual([t.id for t in tl1.tracks][:2], ["v1", "a1"])
        self.assertEqual(tl1.tracks[2].kind, "video")
        c = tl1.tracks[2].clips[0]
        self.assertEqual((c.start, c.dur), (30 * F, ops.IMAGE_LEN))
        self.assertEqual(c.data["xf"], {"x": 0, "y": 300, "w": 1920, "h": 480})      # 큰 이미지는 화면 안으로
        self.assertEqual(ops.default_xf(small, (1920, 1080)), {"x": 810, "y": 440, "w": 300, "h": 200})  # 작으면 원본
        # 같은 시간에 하나 더 → 맨 위에 또 새 트랙
        tl2 = ops.place_image(tl1, small, 32 * F, track_id="v1", clip_id="im2")
        self.assertEqual([t.kind for t in tl2.tracks], ["video", "audio", "video", "video"])
        # 비어 있는 시간이면 이미 있는 위 트랙의 빈자리에
        tl3 = ops.place_image(tl2, small, 200 * F, track_id="a1", clip_id="im3")
        self.assertEqual(len(tl3.tracks), 4)
        self.assertIn("im3", [x.id for x in tl3.tracks[2].clips])
        # 가운데 화면에 놓기 (트랙 없음) → 소리 트랙 위부터 빈 곳, 없으면 새 트랙
        tl4 = ops.place_image(tl3, small, 31 * F, clip_id="im4")
        self.assertEqual(len(tl4.tracks), 5)
        self.assertIn("im4", [x.id for x in tl4.tracks[4].clips])
        ops.check(tl4, {**ed.media_dur(), "i1": ops.IMAGE_DUR, "i2": ops.IMAGE_DUR})
        # 합성 조각: 겹친 구간은 comp, 10초 눈금으로 나뉨
        segs = resolve.video_segments(tl1, {}, images={"i1", "i2"})
        comp = [g for g in segs if g.kind == "comp"]
        self.assertEqual(sum(g.dur for g in comp), ops.IMAGE_LEN)
        self.assertEqual(comp[0].clip, a.id)
        self.assertEqual(comp[0].over, ("im1",))
        self.assertEqual(sum(g.dur for g in segs), tl1.end)
        # 크기·위치
        tl5 = ops.set_xform(tl1, ["im1"], {"x": 10, "y": 20, "w": 400, "h": 100})
        self.assertEqual(tl5.tracks[2].clips[0].data["xf"]["w"], 400)
        # 트랙 순서 바꾸기: 위쪽 트랙끼리만, 영상·소리 트랙은 고정
        tl6 = ops.move_track(tl2, tl2.tracks[3].id, 0)
        self.assertEqual([t.id for t in tl6.tracks][:3], ["v1", "a1", tl2.tracks[3].id])
        with self.assertRaises(ops.EditError):
            ops.move_track(tl2, "a1", 3)
        # 새 트랙은 맨 위, 영상·소리 사이에는 들어가지 않음
        tl7 = ops.add_track(tl2, "video", track_id="tx", at=1)
        self.assertEqual([t.id for t in tl7.tracks][:3], ["v1", "a1", "tx"])

    def test_image_transitions(self):
        ed = editor(2)
        img = Media(id="i1", path="C:/a.png", kind="image", dur=ops.IMAGE_DUR, size=(300, 200), sig="img")
        tl = ops.place_image(ed.timeline, img, 24 * F, track_id="v1", clip_id="A")
        tl = ops.place_image(tl, img, 24 * F + ops.IMAGE_LEN, track_id="v1", clip_id="B")   # 바로 뒤에 붙은 이미지
        self.assertEqual([c.id for c in tl.tracks[2].clips], ["A", "B"])
        tl = ops.set_transition(tl, "", "A", "tr_black")                 # A 페이드 인 1초
        tl = ops.set_transition(tl, "A", "B", "tr_dissolve")            # A→B 디졸브 (반반 1초)
        tl = ops.set_transition(tl, "B", "", "tr_white")                 # B 페이드 아웃
        r = resolve.image_ramps(tl, {"i1"})
        A, B = tl.tracks[2].clips
        self.assertEqual(r["A"], (A.start, A.end + 12 * F, 24 * F, 24 * F))
        self.assertEqual(r["B"], (B.start - 12 * F, B.end, 24 * F, 24 * F))
        segs = resolve.video_segments(tl, {}, images={"i1"})
        self.assertFalse([g for g in segs if g.kind == "cache"])            # 이미지 전환은 아래 영상 전환으로 만들지 않음
        # 디졸브 구간에는 두 이미지가 함께 겹쳐 있음
        both = [g for g in segs if g.kind == "comp" and set(g.over) == {"A", "B"}]
        self.assertEqual(sum(g.dur for g in both), 24 * F)
        ops.check(tl, {**ed.media_dur(), "i1": ops.IMAGE_DUR})

    def test_remove_track(self):
        tl0 = ops.add_track(editor().timeline, "audio", track_id="a2")
        tl0 = ops.place(tl0, "a2", Clip("bgm", 0, 100 * F, media="m9"))
        tl = ops.remove_track(tl0, "a2")
        self.assertEqual([t.id for t in tl.tracks], ["v1", "a1"])
        with self.assertRaises(ops.EditError):
            ops.remove_track(tl, "a1")                         # 소리 트랙 하나는 남긴다
        with self.assertRaises(ops.EditError):
            ops.remove_track(tl, "v1")
        with self.assertRaises(ops.EditError):
            ops.remove_track(ops.set_track(tl0, "a2", lock=True), "a2")

    def test_silence_keeps_clip_whole(self):
        tl0 = editor().timeline
        tl = ops.silence(tl0, 100 * F, 130 * F)
        self.assertEqual(len(aclips(tl)), 3)
        self.assertEqual(aclips(tl)[0].fx[0].p["ranges"], [[100 * F, 120 * F]])
        self.assertEqual(aclips(tl)[1].fx[0].p["ranges"], [[0, 10 * F]])
        self.assertEqual(vclips(tl), vclips(tl0))
        tl = ops.silence(tl, 90 * F, 105 * F)                # 겹치면 합친다
        self.assertEqual(aclips(tl)[0].fx[0].p["ranges"], [[90 * F, 120 * F]])
        self.assertEqual(len(aclips(tl)[0].fx), 1)

    def test_seam_follows_edits(self):
        tl0 = editor().timeline
        a, b, c = vclips(tl0)
        tl = ops.set_seam(tl0, a.id, b.id, "morph", pre=4 * F, post=4 * F, info={"ghost_px": 9.7})
        self.assertEqual(len(tl.seams), 1)
        with self.assertRaises(ops.EditError):
            ops.set_seam(tl0, a.id, c.id, "morph")
        cut = ops.split(tl, 60 * F)                            # 앞 클립을 자르면 컷 연결은 오른쪽 조각을 따라간다
        self.assertEqual(cut.seams[0].left, vclips(cut)[1].id)
        ops.check(cut)
        self.assertEqual(len(ops.move(tl, [c.id], 0).seams), 1)
        self.assertEqual(len(ops.delete_clips(tl, [b.id]).seams), 0)      # 떨어지면 처리도 사라진다
        self.assertEqual(len(ops.trim(tl, a.id, "out", 100 * F).seams), 0)
        self.assertEqual(len(ops.set_seam(tl, a.id, b.id, "cut").seams), 0)

    def test_insert_pushes_everything(self):
        tl0 = editor().timeline
        m = media(9, 48)
        tl = ops.insert(tl0, 60 * F, [("v1", Clip(id="new", start=0, dur=m.dur, media=m.id))])
        self.assertEqual([(c.start // F, c.dur // F) for c in vclips(tl)],
                         [(0, 60), (60, 48), (108, 60), (168, 120), (288, 120)])
        self.assertEqual([(c.start // F, c.dur // F) for c in aclips(tl)], [(0, 60), (108, 60), (168, 120), (288, 120)])

    def test_locked_track_is_untouched(self):
        tl0 = ops.set_track(editor().timeline, "a1", lock=True)
        tl = ops.delete_range(tl0, 0, 50 * F, ripple=True)
        self.assertEqual(aclips(tl), aclips(tl0))
        self.assertEqual(vclips(tl)[0].dur // F, 70)

    def test_fx(self):
        tl0 = editor().timeline
        cid = vclips(tl0)[0].id
        tl = ops.set_fx(tl0, cid, Fx("punch_in", "p1", p={"keys": [[0, 1.35], [48 * F, 1.0]]}))
        tl = ops.set_fx(tl, cid, Fx("punch_in", "p1", p={"keys": [[0, 1.2]]}))
        self.assertEqual(len(vclips(tl)[0].fx), 1)
        self.assertEqual(vclips(tl)[0].fx[0].p["keys"], [[0, 1.2]])
        cut = ops.split(tl, 24 * F)
        self.assertEqual(vclips(cut)[1].fx, vclips(cut)[0].fx)    # 키프레임은 소재 시간이라 그대로 맞는다
        self.assertEqual(vclips(ops.del_fx(tl, cid, "p1"))[0].fx, ())


class FuzzTest(unittest.TestCase):
    """아무렇게나 편집해도 규칙이 깨지지 않고, 전부 되돌리면 처음과 똑같아야 한다."""

    def test_random_edits(self):
        rng = random.Random(7)
        total = 0
        for _ in range(150):
            p = editor(rng.randint(1, 5), rng.choice([48, 120, 241])).project
            if rng.random() < .5:                                  # 배경 소리 + 자막 트랙이 있는 경우
                tl = ops.add_track(ops.add_track(p.timeline, "audio", track_id="a2"), "text", track_id="s1")
                tl = ops.place(tl, "a2", Clip("bgm", 0, p.timeline.end, media="m9"))
                for i in range(0, p.timeline.end // F - 20, 37):
                    tl = ops.place(tl, "s1", Clip(f"sub{i}", i * F, 20 * F, kind="text"))
                p = replace(p, timeline=tl)
            ed = Editor(p)
            start, md = ed.project, ed.media_dur()
            for _ in range(40):
                tl = ed.timeline
                end = max(tl.end, F)
                ids = [c.id for _, c in tl.clips()]
                t = rng.randrange(0, end // F + 1) * F
                t2 = t + rng.randint(1, 60) * F
                try:
                    kind = rng.choice(["split", "split1", "del", "rip", "delc", "delcr", "ripc", "trim", "trimr",
                                       "move", "push", "over", "drag", "drag", "shift", "magnet", "vol", "silence", "seam", "dela", "undo", "redo"])
                    if kind == "undo":
                        ed.undo()
                    elif kind == "redo":
                        ed.redo()
                    elif kind == "split":
                        ed.do("split", t=t)
                    elif kind == "split1" and ids:
                        ed.do("split", t=t, clip_ids=[rng.choice(ids)], linked=rng.random() < .7)
                    elif kind in ("del", "rip"):
                        ed.do("delete_range", t0=t, t1=t2, ripple=kind == "rip")
                    elif kind == "dela":
                        ed.do("delete_range", t0=t, t1=t2, track_ids=["a1"], ripple=rng.random() < .3)
                    elif kind in ("delc", "delcr") and ids:
                        ed.do("delete_clips", clip_ids=[rng.choice(ids)], ripple=kind == "delcr",
                              linked=rng.random() < .7)
                    elif kind == "ripc" and ids:
                        ed.do("ripple_delete_clips", clip_ids=[rng.choice(ids)])
                    elif kind in ("trim", "trimr") and ids:
                        ed.do("trim", clip_id=rng.choice(ids), edge=rng.choice(["in", "out"]), t=t,
                              ripple=kind == "trimr", linked=rng.random() < .7, media_dur=md)
                    elif kind == "move" and ids:
                        ed.do("move", clip_ids=[rng.choice(ids)], dt=rng.randint(-30, 30) * F)
                    elif kind in ("push", "over") and ids:
                        ed.do("drop_clips", clip_ids=[rng.choice(ids)], dt=rng.randint(-200, 200) * F,
                              mode="push" if kind == "push" else "overwrite", linked=rng.random() < .8)
                    elif kind in ("drag", "shift") and ids:
                        kw = dict(clip_ids=rng.sample(ids, min(len(ids), rng.choice([1, 1, 2, 3]))), dt=rng.randint(-200, 200) * F,
                                  linked=rng.random() < .7, shift=kind == "shift", pt=rng.choice([None, t]))
                        if rng.random() < .2 and len(kw["clip_ids"]) == 1:
                            kind0 = next(tr.kind for tr, c in tl.clips() if c.id == kw["clip_ids"][0])
                            kw["to_track"] = {kw["clip_ids"][0]: rng.choice([tr.id for tr in tl.tracks if tr.kind == kind0] + ["+"])}
                        want = ops.drag_preview(tl, **kw)["moves"]             # 미리 보인 자리 = 놓인 자리
                        ed.do("drag_clips", **kw)
                        self.assertEqual({c.id: c.start for _, c in ed.timeline.clips()},
                                         {c.id: want.get(c.id, [c.start])[0] for _, c in tl.clips()})
                        self.assertEqual({c.id: (c.dur, c.src_in, c.link) for _, c in ed.timeline.clips()},
                                         {c.id: (c.dur, c.src_in, c.link) for _, c in tl.clips()})
                    elif kind == "magnet":
                        ed.do("set_track", track_id="v1", magnet=rng.random() < .5)
                    elif kind == "vol":
                        a = [c.id for tr, c in tl.clips() if tr.kind == "audio"]
                        if a:
                            ed.do("shift_audio", clip_ids=a[:2], d=rng.choice([-3, 2]))
                    elif kind == "silence":
                        ed.do("silence", t0=t, t1=t2)
                    elif kind == "seam":
                        v = vclips(tl)
                        pairs = [(a, b) for a, b in zip(v, v[1:]) if a.end == b.start]
                        if pairs:
                            a, b = rng.choice(pairs)
                            ed.do("set_seam", left=a.id, right=b.id, kind="morph",
                                  pre=min(a.dur, 2 * F), post=min(b.dur, 2 * F))
                    total += 1
                except ops.EditError:
                    pass                                    # 할 수 없는 동작은 거절되고 상태는 그대로
                self.assertEqual(ops.problems(ed.timeline, md), [])
                mv = ed.timeline.track("v1")
                if mv.magnet:
                    self.assertEqual([c.start for c in mv.clips], [sum(x.dur for x in mv.clips[:i]) for i in range(len(mv.clips))])
                resolve.video_segments(ed.timeline)
            while ed.redo():
                pass
            final = ed.project
            while ed.undo():
                pass
            self.assertEqual(ed.project, start)
            while ed.redo():
                pass
            self.assertEqual(ed.project, final)
        self.assertGreater(total, 3000)


class HistoryTest(unittest.TestCase):
    def test_merge_and_labels(self):
        h = History("a")
        h.commit("b", "다듬기", merge="drag1")
        h.commit("c", "다듬기", merge="drag1")
        h.commit("d", "자르기")
        self.assertEqual((h.undo_label, h.dirty), ("자르기", True))
        self.assertEqual(h.undo(), "자르기")
        self.assertEqual(h.state, "c")
        self.assertEqual(h.undo(), "다듬기")
        self.assertEqual(h.state, "a")                     # 끌기 한 번은 한 단계
        self.assertIsNone(h.undo())
        h.redo()
        h.commit("x", "옮기기")
        self.assertIsNone(h.redo())                        # 새로 편집하면 다시 하기는 사라진다

    def test_noop_and_stale_ids_leave_no_undo_step(self):
        ed = editor()
        rev = ed.history.rev
        ed.do("split", t=0)                                   # 경계에서 자르기: 바뀐 것 없음
        ed.do("move", clip_ids=[vclips(ed.timeline)[0].id], dt=0)
        self.assertEqual(ed.history.rev, rev)
        for op, kw in (("move", {"clip_ids": ["없음"], "dt": F}), ("delete_clips", {"clip_ids": ["없음"]}),
                       ("ripple_delete_clips", {"clip_ids": ["없음"]}), ("split", {"t": F, "clip_ids": ["없음"]})):
            with self.assertRaises(ops.EditError):
                ed.do(op, **kw)
        self.assertEqual(ed.history.rev, rev)

    def test_failed_edit_changes_nothing(self):
        ed = editor()
        rev = ed.history.rev
        with self.assertRaises(ops.EditError):
            ed.do("move", clip_ids=[vclips(ed.timeline)[2].id], dt=-F)
        self.assertEqual(ed.history.rev, rev)


class ProjectTest(unittest.TestCase):
    def test_round_trip_and_backup(self):
        ed = editor()
        a, b, _ = vclips(ed.timeline)
        ed.do("set_seam", left=a.id, right=b.id, kind="dissolve", pre=6 * F, post=6 * F)
        ed.do("silence", t0=10 * F, t1=20 * F)
        ed.do("set_fx", clip_id=a.id, fx=Fx("color_match", "c1", p={"ref": "m2", "strength": 1.0}))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "영화.nfcp")
            ed.save(path)
            self.assertFalse(ed.history.dirty)
            self.assertEqual(Editor.open(path).project, ed.project)
            ed.do("split", t=30 * F)
            ed.save()
            self.assertTrue(os.path.exists(path + ".bak"))
            self.assertEqual(project.load(path), ed.project)
            self.assertFalse(os.path.exists(path + ".tmp"))

    def test_relative_media_and_newer_schema(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "old", "clips")
            os.makedirs(src)
            clip = os.path.join(src, "a.mp4")
            open(clip, "w").close()
            p = new_project("x")
            p = replace(p, media=(Media(id="m1", path=clip, dur=F),))
            project.save(p, os.path.join(d, "old", "p.nfcp"))
            os.rename(os.path.join(d, "old"), os.path.join(d, "new"))        # 폴더를 통째로 옮김
            q = project.load(os.path.join(d, "new", "p.nfcp"))
            self.assertTrue(os.path.exists(q.media[0].path))
            self.assertEqual(project.missing_media(q), [])
        doc = json.loads(project.dumps(new_project("x")))
        doc["schema"] = project.SCHEMA + 1
        with self.assertRaises(ValueError):
            project.loads(json.dumps(doc))

    def test_autosave_keeps_last_n(self):
        p = new_project("x")
        with tempfile.TemporaryDirectory() as d:
            for i in range(5):
                path = project.autosave(p, d, keep=3)
                os.rename(path, os.path.join(d, f"{p.id}-20260101-00000{i}.nfcp"))
            project.autosave(p, d, keep=3)
            self.assertEqual(len(project.autosaves(d, p.id)), 3)


class ResolveTest(unittest.TestCase):
    def test_segments_gap_top_track_and_cache(self):
        ed = editor()
        tl = ops.delete_range(ed.timeline, 100 * F, 140 * F)
        segs = resolve.video_segments(tl)
        self.assertEqual([(s.kind, s.start // F, s.dur // F, s.src_in // F) for s in segs],
                         [("media", 0, 100, 0), ("gap", 100, 40, 0), ("media", 140, 100, 20), ("media", 240, 120, 0)])
        tl2 = ops.place(ops.add_track(tl, "video", track_id="v2"), "v2", Clip("top", 90 * F, 20 * F, media="m3"))
        segs = resolve.video_segments(tl2)
        self.assertEqual([(s.ref or s.kind, s.start // F, s.dur // F) for s in segs[:3]],
                         [("m1", 0, 90), ("m3", 90, 20), ("gap", 110, 30)])
        self.assertEqual(sum(s.dur for s in segs), tl2.end)

    def test_seam_and_fx_use_cache_when_ready(self):
        ed = editor()
        a, b, _ = vclips(ed.timeline)
        tl = ops.set_seam(ed.timeline, a.id, b.id, "morph", pre=4 * F, post=4 * F)
        tl = ops.set_fx(tl, b.id, Fx("color_match", "c", p={"ref": "m1"}))
        sigs = {m.id: m.sig for m in ed.project.media}
        cold = resolve.video_segments(tl, sigs)
        self.assertTrue(all(s.kind == "media" for s in cold))
        keys = resolve.waiting(cold)
        self.assertEqual(len(keys), 2)                      # 컷 연결 하나 + 색 맞춤 하나
        hot = resolve.video_segments(tl, sigs, cached=lambda k: True)
        self.assertEqual([(s.kind, s.start // F, s.dur // F) for s in hot],
                         [("media", 0, 116), ("cache", 116, 8), ("cache", 124, 116), ("media", 240, 120)])
        self.assertEqual(hot[2].src_in, 4 * F)
        self.assertEqual(resolve.waiting(hot), [])
        cut = ops.split(tl, 200 * F)                         # 잘라도 색 맞춤 캐시는 그대로 쓴다
        self.assertEqual(set(resolve.waiting(resolve.video_segments(cut, sigs))), set(keys))
        tl3 = ops.set_fx(tl, b.id, Fx("color_match", "c", p={"ref": "m3"}))       # 설정이 바뀌면 열쇠가 바뀐다
        self.assertNotEqual(set(resolve.waiting(resolve.video_segments(tl3, sigs))), set(keys))

    def test_mpv_edl(self):
        tl = ops.delete_range(editor(2).timeline, 100 * F, 140 * F)
        text = resolve.mpv_edl(resolve.video_segments(tl), lambda s: f"E:\\cache\\{s.ref},1.mp4", "E:\\cache\\black.mp4")
        lines = text.splitlines()
        self.assertEqual(lines[0], "# mpv EDL v0")
        self.assertEqual(lines[1], "%17%E:\\cache\\m1,1.mp4,0.000000,4.166667")
        self.assertEqual(lines[2], "%18%E:\\cache\\black.mp4,0.000000,1.666667")
        self.assertEqual(len(lines), 4)

    def test_audio_changes_are_local(self):
        tl0 = editor().timeline
        old = resolve.audio_layout(tl0)
        self.assertEqual(resolve.changed_ranges(old, resolve.audio_layout(tl0)), [])
        tl = ops.silence(tl0, 130 * F, 140 * F)
        self.assertEqual(resolve.changed_ranges(old, resolve.audio_layout(tl)), [(120 * F, 240 * F)])
        tl = ops.set_clip(tl0, aclips(tl0)[2].id, mute=True)
        self.assertEqual(resolve.changed_ranges(old, resolve.audio_layout(tl)), [(240 * F, 360 * F)])


class InterchangeTest(unittest.TestCase):
    def setUp(self):
        ed = editor()
        self.tl = ops.delete_range(ed.timeline, 100 * F, 140 * F)
        self.media = ed.project.media_by_id()

    def test_fcp7xml(self):
        root = ET.fromstring(interchange.to_fcp7xml(self.tl, self.media, "영화 & 시험").split("<!DOCTYPE xmeml>")[1])
        seq = root.find("sequence")
        self.assertEqual(seq.findtext("name"), "영화 & 시험")
        self.assertEqual(seq.findtext("duration"), "360")
        v = seq.findall("media/video/track/clipitem")
        self.assertEqual([(c.findtext("start"), c.findtext("end"), c.findtext("in"), c.findtext("out")) for c in v],
                         [("0", "100", "0", "100"), ("140", "240", "20", "120"), ("240", "360", "0", "120")])
        self.assertEqual(len(seq.findall("media/audio/track")), 2)
        self.assertEqual(v[0].find("file").findtext("pathurl"), "file://localhost/C:/film/scene1.mp4")
        self.assertEqual(len(root.findall(".//file/pathurl")), 3)          # 파일 정의는 한 번씩만

    def test_otio(self):
        doc = json.loads(interchange.to_otio(self.tl, self.media))
        kids = doc["tracks"]["children"][0]["children"]
        self.assertEqual([k["OTIO_SCHEMA"] for k in kids], ["Clip.1", "Gap.1", "Clip.1", "Clip.1"])
        self.assertEqual(kids[2]["source_range"]["start_time"]["value"], 20.0)
        try:
            import opentimelineio as otio
        except ImportError:
            self.skipTest("opentimelineio 없음")
        t = otio.adapters.read_from_string(interchange.to_otio(self.tl, self.media), "otio_json")
        self.assertEqual(t.duration().to_frames(), 360)
        self.assertEqual(len(t.video_tracks()), 1)
        self.assertEqual([c.source_range.start_time.to_frames() for c in t.video_tracks()[0].find_clips()], [0, 20, 0])

    def test_edl_and_swap(self):
        text = interchange.to_edl(self.tl, self.media, "시험")
        self.assertIn("001  AX       V     C        00:00:00:00 00:00:04:04 00:00:00:00 00:00:04:04", text)
        self.assertIn("003  AX       V     C        00:00:00:20 00:00:05:00 00:00:05:20 00:00:10:00", text)
        self.assertEqual(text.count("* FROM CLIP NAME"), 6)
        second = vclips(self.tl)[1].id
        text = interchange.to_edl(self.tl, self.media, swap=lambda c: ("E:\\out\\fix.mov", 0, c.dur) if c.id == second else None)
        self.assertIn("* SOURCE FILE: E:\\out\\fix.mov", text)                  # 가공된 클립은 결과 파일로 바꿔 적는다

    def test_export_writes_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = interchange.export(self.tl, self.media, os.path.join(d, "영화"), "fcp7xml")
            self.assertTrue(p.endswith(".xml") and os.path.getsize(p) > 500)


class JobsTest(unittest.TestCase):
    def test_priority_dedupe_cancel_hold(self):
        order, gate = [], threading.Event()
        q = Queue()
        q.hold("heavy")
        low = q.add("proxy", lambda ctx: order.append("low"), prio=0, key="k-low")
        q.add("seam", lambda ctx: order.append("high"), prio=10)
        self.assertIs(q.add("proxy", lambda ctx: order.append("dup"), key="k-low"), low)   # 같은 일은 한 번만
        gone = q.add("proxy", lambda ctx: order.append("gone"), prio=5)
        q.cancel(gone.id)
        q.add("thumb", lambda ctx: (order.append("light"), gate.set()), lane="light")
        self.assertTrue(gate.wait(2))                    # 무거운 줄을 세워도 가벼운 일은 돈다
        self.assertEqual(order, ["light"])
        q.release("heavy")
        self.assertTrue(q.wait(3))
        self.assertEqual(order, ["light", "high", "low"])
        self.assertEqual(gone.status, "cancel")
        q.close()

    def test_running_job_pauses_cancels_and_errors_stay_local(self):
        q, steps, events = Queue(), [], []
        q.on_event = lambda job, what: events.append((job.kind, what))

        def long(ctx):
            for i in range(200):
                ctx.progress(i / 200)
                steps.append(i)
                _time.sleep(0.005)
        job = q.add("render", long)
        _time.sleep(0.05)
        q.hold("heavy")
        _time.sleep(0.05)
        n = len(steps)
        _time.sleep(0.1)
        self.assertLessEqual(len(steps) - n, 1)           # 세우면 멈춘다
        q.release("heavy")
        _time.sleep(0.05)
        self.assertGreater(len(steps), n)
        q.cancel(job.id)
        self.assertTrue(q.wait(2))
        self.assertEqual(job.status, "cancel")
        bad = q.add("x", lambda ctx: 1 / 0)
        ok = q.add("y", lambda ctx: "fine")
        self.assertTrue(q.wait(2))
        self.assertEqual((bad.status, ok.status, ok.result), ("error", "done", "fine"))
        self.assertIn(("y", "done"), events)
        q.close()


class DiagnoseTest(unittest.TestCase):
    def test_gap_fix_is_one_undo_step(self):
        ed = editor()
        ed.do("delete_range", t0=118 * F, t1=120 * F, track_ids=["v1"])
        found = [f for f in diagnose.run(ed.project) if f.kind == "gap"]
        self.assertEqual(len(found), 1)
        f = found[0]
        self.assertEqual(diagnose.open_findings(ed.project, found), [f])
        before = ed.project
        diagnose.apply(ed, f, "close")
        self.assertEqual(vclips(ed.timeline)[1].start // F, 118)
        self.assertEqual(ed.project.diag[f.id], "applied")
        self.assertEqual(diagnose.open_findings(ed.project, found), [])
        self.assertEqual(ed.undo(), "제안 적용: 당겨 붙이기")
        self.assertEqual(ed.project, before)

    def test_sync_fix(self):
        ed = editor()
        ed.do("move", clip_ids=[aclips(ed.timeline)[2].id], dt=3 * F, linked=False)
        f = next(f for f in diagnose.run(ed.project) if f.kind == "sync")
        diagnose.apply(ed, f, "resync")
        self.assertEqual(aclips(ed.timeline)[2].start, vclips(ed.timeline)[2].start)
        self.assertEqual([f for f in diagnose.run(ed.project) if f.kind == "sync"], [])

    def test_media_anchored_finding_follows_the_clip(self):
        ed = editor()
        flash = diagnose.Finding(
            id=diagnose.fid("flash", "sig2", 30 * F), check="flash", kind="flash", title="흰 프레임",
            media="m2", m0=30 * F, m1=33 * F,
            fixes=(diagnose.Fix("drop", "이 프레임 빼기", (("delete_range", {"t0": "$t0", "t1": "$t1", "ripple": True}),)),))
        self.assertEqual([(a["t0"] // F, a["t1"] // F) for a in diagnose.locate(ed.timeline, flash)], [(150, 153)])
        ed.do("delete_range", t0=0, t1=100 * F, ripple=True)           # 앞을 잘라 내도 따라간다
        self.assertEqual([(a["t0"] // F, a["t1"] // F) for a in diagnose.locate(ed.timeline, flash)], [(50, 53)])
        diagnose.ignore(ed, flash)
        self.assertEqual(diagnose.open_findings(ed.project, [flash]), [])
        ed.undo()
        diagnose.apply(ed, flash, "drop")
        self.assertEqual(ed.timeline.end // F, 257)
        self.assertEqual(diagnose.locate(ed.timeline, flash), [])     # 고친 뒤에는 더 보이지 않는다
        ops.check(ed.timeline, ed.media_dur())


class BridgeTest(unittest.TestCase):
    def kit(self, **kw):
        return bridge.SeamKit("a", "b", "a.png", "b.png", f2t(36, FPS), bridge.Motion("push_in", "slow", "slight", 6), **kw)

    def test_prompt_from_measurements(self):
        p = bridge.build_prompt(self.kit(prompt_a="눈 덮인 산길"))
        for part in ("@이미지 1", "@이미지 2", "1.5초", "천천히 앞으로 다가간다", "밝아진다", "장면: 눈 덮인 산길"):
            self.assertIn(part, p)
        en = bridge.build_prompt(self.kit(), "en")
        self.assertIn("pushes in slowly", en)
        self.assertNotIn("Scene:", en)
        h = bridge.handoff_text(self.kit(prompt_b="뒤 장면"), "Kling 4.0", p)
        for part in ("Kling 4.0", "@동영상 1", "뒤 영상을 만들 때 쓴 프롬프트", p):
            self.assertIn(part, h)

    def test_paid_generation_needs_a_fresh_ticket(self):
        req = bridge.GenRequest("Seedance 2.5", "p", "a.png", "b.png", 1.5, "out")
        t = bridge.Ticket(req, bridge.Cost(12))
        with self.assertRaises(PermissionError):
            t.spend(replace(req, prompt="다른 내용"))       # 확인한 내용과 다르면 거절
        t.spend(req)
        with self.assertRaises(PermissionError):
            t.spend(req)                                    # 한 번 확인으로 한 번만

    def test_web_watch_finds_finished_download(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "old.mp4"), "w").close()
            w = bridge.WebWatch(d)
            self.assertEqual(w.poll(), [])
            new = os.path.join(d, "new.mp4")
            with open(new, "w") as f:
                f.write("x")
            open(os.path.join(d, "note.txt"), "w").close()
            self.assertEqual(w.poll(), [])                  # 처음 본 것은 크기가 멈출 때까지 기다린다
            self.assertEqual(w.poll(), [new])
            self.assertEqual(w.poll(), [])

    def test_tool_status_reports_without_installing(self):
        st = bridge.tool_status()
        self.assertEqual(set(st), {"node", "higgsfield"})
        if not st["higgsfield"]:
            self.assertFalse(bridge.CliProvider().available()[0])


class KeymapTest(unittest.TestCase):
    def test_camtasia_keys_and_override(self):
        km = keymap.build()
        self.assertEqual((km["S"], km["Ctrl+Shift+S"], km["Delete"], km["Ctrl+Delete"], km["Shift+S"]),
                         ("split", "split_all", "delete", "ripple_delete", "silence"))
        km = keymap.build(overrides={"C": "split"})
        self.assertEqual(km["C"], "split")
        self.assertNotIn("S", km)


class LightTest(unittest.TestCase):
    def test_core_loads_without_heavy_modules(self):
        code = ("import sys,time; t=time.perf_counter();"
                "import nfcore.editor,nfcore.diagnose,nfcore.bridge,nfcore.interchange,nfcore.jobs,nfcore.keymap;"
                "dt=time.perf_counter()-t;"
                "bad=[m for m in ('numpy','cv2','webview') if m in sys.modules];"
                "print(bad, round(dt*1000))")
        app = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, "-c", code], cwd=app, capture_output=True, text=True).stdout.split()
        self.assertEqual(out[0], "[]")
        self.assertLess(int(out[1]), 500)


class EdgeBandTest(unittest.TestCase):
    """중간본 42: 생성 영상의 어두운 맨 끝줄이 모핑·위치 맞춤에서 넓은 띠로 늘어나지 않게."""

    def frame(self, shift=0):
        import cv2
        import numpy as np
        rng = np.random.default_rng(5)
        base = cv2.GaussianBlur(rng.integers(40, 220, (620, 960, 3)).astype(np.uint8), (0, 0), 4)
        base = np.clip((base.astype(np.float32) - 128) * 4 + 128, 60, 255).astype(np.uint8)
        f = base[30 + shift:570 + shift].copy()
        f[-1], f[0] = 5, 5                         # 맨 끝줄이 어두움
        return f

    def test_morph_has_no_band(self):
        from nfc import morph
        a, b = self.frame(0), self.frame(24)       # 위로 24줄 움직임 → 아래가 화면 밖에서 끌려 들어온다
        for mix in (0.3, 0.5, 0.7):
            out = morph.between(a, b, mix, "opencv")
            rows = out.mean(axis=(1, 2))
            self.assertGreater(float(rows[-20:-2].min()), 0.75 * float(rows[-60:-25].mean()), mix)
            self.assertLess(float(rows[-1]), 20)   # 맨 끝줄 하나는 원래 모습 그대로 (앞뒤 장면과 이어지게)

    def test_rife_input_is_padded_and_cropped(self):
        from nfc import morph
        a, b, got = self.frame(0), self.frame(2), {}
        keep = morph._between_rife, morph.rife_ready
        try:
            morph.rife_ready = lambda: True
            morph._between_rife = lambda x, y, m: got.update(shape=x.shape, edge=int(x[-morph.PAD - 1].mean())) or x
            out = morph.between(a, b, 0.5, "rife")
            self.assertEqual(out.shape, a.shape)
            self.assertEqual(got["shape"], (540 + 2 * morph.PAD, 960 + 2 * morph.PAD, 3))
            self.assertGreater(got["edge"], 40)    # 어두운 줄이 RIFE 에 들어가지 않음
            morph._between_rife = lambda x, y, m: None
            self.assertEqual(morph.between(a, b, 0.5, "rife").shape, a.shape)      # 실패하면 OpenCV 방식
        finally:
            morph._between_rife, morph.rife_ready = keep

    def test_fit_edge(self):
        from nfcedit import seamfit
        a = self.frame()
        m = [1, 0, 0, 0, 1, -0.004]                # 위로 2줄 → 아래가 빈다
        out = seamfit.apply(a, m)
        self.assertGreater(float(out[-3].mean()), 40)
        self.assertLess(abs(float(seamfit.apply(a, m, w=0.01)[-1].mean()) - float(a[-1].mean())), 4)     # 돌아올 때 툭 바뀌지 않음
        self.assertGreater(float(out[-1].mean()), 40)


class AISeamTest(unittest.TestCase):
    """중간본 42: ① 컷 연결 눈 검사와 다시 고치기."""

    @staticmethod
    def i(code, sev=2, sure=0.8):
        return {"code": code, "t": [0], "where": "아래", "severity": sev, "sure": sure}

    def test_problems_and_combine(self):
        from nfcedit import aiseam as s
        r = lambda *x: {"issues": list(x), "note": ""}                             # noqa: E731
        self.assertEqual(s.combine([("claude", r())])["state"], "ok")
        self.assertEqual(s.combine([("claude", r(self.i("double", 1)))])["state"], "ok")
        self.assertEqual(s.combine([("claude", r(self.i("line", 1, 0.6)))])["state"], "bad")      # 약한 줄도 확신하면
        self.assertEqual(s.combine([("claude", r(self.i("line", 1, 0.4)))])["state"], "ok")
        self.assertEqual(s.combine([("claude", r(self.i("sharp", 3)))])["state"], "ok")           # 과선명은 AI 말고 NFC
        got = s.combine([("claude", r())], (True, 2.0))
        self.assertEqual((got["state"], got["issues"][0]["code"]), ("bad", "sharp"))
        both = s.combine([("claude", r(self.i("warp"))), ("openai", r())])
        self.assertEqual(both["state"], "check")
        self.assertIn("ChatGPT: 문제 없음", s.describe(both))
        same = s.combine([("claude", r(self.i("warp"))), ("openai", r(self.i("warp", 3)))])
        self.assertEqual((same["state"], len(same["issues"])), ("bad", 1))

    def res(self, *ms):
        """ms: (방법, 후보, 통과, 점수 항목)"""
        return {"variants": [{"key": k, "pick": p, "score": sc, "dec": {}} for k, p, _ok, sc in ms],
                "methods": [{"vi": n, "key": k, "pick": p, "ok": ok} for n, (k, p, ok, sc) in enumerate(ms)]}

    def test_choose_next(self):
        from nfcedit import aiseam as s
        r = self.res(("overlap", 0, True, {"blur": 0}), ("dissolve", 1, True, {"blur": 0.1}), ("cut", 1, True, {"blur": 0}),
                     ("cut", 2, False, {}), ("plain", None, True, {}), ("morph", 1, True, {"blur": 0.9}))
        self.assertEqual(s.choose_next(["double"], r, {("overlap", 0)}), (2, False))   # 겹쳐 보임 → 섞지 않는 방법
        self.assertEqual(s.choose_next(["double"], r, {("overlap", 0), ("cut", 1)}), (1, True))   # 남은 것 중 덜 흐린 것
        self.assertEqual(s.choose_next(["warp"], r, {("morph", 1), ("overlap", 0)})[0], 1)
        self.assertEqual(s.choose_next(["double"], self.res(("cut", 2, False, {}), ("plain", None, True, {})), set()), (None, True))

    def test_settle_keeps_best(self):
        from nfcedit import aiseam as s

        class Api:
            def __init__(self):
                self.ev = []
                self._log = __import__("logging").getLogger("t42")

            def _schedule_reload(self, *a, **k):
                pass

            def _notify(self, e):
                self.ev.append(e)

        class Desk:
            api = Api()
        eye = s.SeamEye(Desk())
        done = []
        eye._now = lambda pair: None
        eye._save = lambda key, rec: done.append((key, rec))
        eye.add(("a", "b"), "cont")
        w = eye.want[("a", "b")]
        bad = lambda *c: {"state": "bad", "issues": [self.i(*x) for x in c], "by": {}}            # noqa: E731
        m = {"method": "overlap", "pick": 0}
        w["tries"] = 2
        w["log"] = [{"key": "k1", "rec": bad(("line", 2)), "bad": 2, "m": m}, {"key": "k2", "rec": bad(("line", 3)), "bad": 5, "m": m}]
        eye._settle(("a", "b"), w)
        self.assertEqual(w["back"], 0)                                   # 처음 결과로 되돌릴 차례
        self.assertEqual(eye.view(("a", "b"))["state"], "fix")
        w["back"], w["log"][1]["bad"], w["log"][1]["rec"] = None, 0, {"state": "ok", "issues": [], "by": {}}
        eye._settle(("a", "b"), w)
        self.assertEqual(done[0][0], "k2")
        self.assertEqual(s.describe(done[0][1]), "AI 검사: 문제 없음 (가장자리 줄 → 2번 다시 고침)")
        self.assertFalse(eye.want)
        msg = eye.api.ev[-1]
        self.assertEqual(msg["type"], "aiseam")
        self.assertIn("찾아서 고침 1곳", msg["text"])

    def test_features_have_models(self):
        from nfcedit import aiapi
        for f in aiapi.FEATURES.values():
            self.assertIn(f["claude"], aiapi.PROVIDERS["claude"]["models"])


class OrderSheet(unittest.TestCase):
    """연결 컷 생성 (중간본 53, 54)."""

    def o(self, **kw):
        return {**dict(kind="redo", model="seedance", before="cont", after="shot", sec=4, res="480p", sound=True, ratio="16:9", cuts=0, adds=[], defects=[], prompt="", action="", need=4.0), **kw}

    @staticmethod
    def add(typ="sheet", **kw):
        from nfcedit import regen as r
        n, kind, take, leave, _e, _x = r.ADD[typ]
        return {"type": typ, "kind": "image" if kind == "any" else kind, "name": n + ".png", "path": "/tmp/" + n + ".png", "who": "", "take": take, "leave": leave, **kw}

    def test_items(self):
        from nfcedit import regen as r
        ids = lambda **kw: [(x["id"], x["token"]) for x in r.items(self.o(**kw))]                     # noqa: E731
        sh = [self.add(), self.add(who="나")]
        self.assertEqual(ids(), [("prev", "@동영상 1")])
        self.assertEqual(ids(before="shot"), [("first", "@이미지 1")])
        self.assertEqual(ids(after="cont", adds=sh), [("prev", "@동영상 1"), ("nextfirst", "@이미지 1"), ("add0", "@이미지 2"), ("add1", "@이미지 3")])
        self.assertEqual(ids(model="kling", after="cont", adds=sh), [("prevlast", "@이미지 1"), ("nextfirst", "@이미지 2")])      # Kling: 더 넣은 이미지는 중간 장면이 된다
        self.assertEqual(ids(kind="link"), [("prev", "@동영상 1"), ("nextfirst", "@이미지 1")])
        self.assertEqual(ids(kind="link", model="kling"), [("prevlast", "@이미지 1"), ("nextfirst", "@이미지 2")])
        self.assertTrue(any("Element" in n for n in r.notes(self.o(model="kling", adds=sh))))
        self.assertEqual([r.ask_sec("seedance", x) for x in (1, 4.04, 4.2, 40)], [4, 4, 5, 30])
        self.assertEqual(r.ask_sec("kling", 1), 3)

    def test_base_passes_its_own_check(self):
        """기본 틀은 어떤 설정에서도 '고쳐야 할 것'이 없다."""
        from nfcedit import regen as r
        d = [{"code": c, "box": b, "what": "x", "on": True} for c, b in zip(r.FIX, ([0, 0, .1, .1], None, [.4, .4, .6, .6], [.9, .8, 1, 1], [.1, .5, .3, .6], [.5, .9, .6, 1], [.7, .1, .9, .2]))]
        for model in r.MODELS:
            for kind in ("redo", "link"):
                for be in ("cont", "shot", "none"):
                    for af in ("cont", "shot"):
                        for cuts in (0, 2):
                            o = self.o(model=model, kind=kind, before=be, after=af, cuts=cuts, res=r.MODELS[model]["res0"], adds=[self.add(k) for k in r.ADD if k != "orig"], defects=d, action="He walks on.")
                            t = r.base(o)
                            self.assertEqual([c for c in r.check(t, o) if c["lv"] == "bad"], [], (model, kind, be, af))
                            self.assertEqual(r.refit(t, o), t)                                    # 이미 맞으면 바뀌지 않는다
                            self.assertEqual("no cuts" in t, not cuts)
                            self.assertEqual(r.web(r.mcp(t)), t)

    def test_adds(self):
        """더 넣은 첨부: 번호는 종류마다, 고쳐 쓴 글이 들어가고, AI가 옮긴 줄은 글을 다시 고치면 버린다."""
        from nfcedit import regen as r
        a = [self.add("place", who="회의장"), self.add("motion"), self.add("voice"), self.add("free", take="창밖의 노을빛", leave="사람"), self.add()]
        o = self.o(after="cont", adds=a)
        self.assertEqual([x["token"] for x in r.items(o)], ["@동영상 1", "@이미지 1", "@이미지 2", "@동영상 2", "@오디오 1", "@이미지 3", "@이미지 4"])
        en = {x["token"]: x["en"] for x in r.items(o)}
        self.assertIn("the place only", en["@이미지 2"])
        self.assertIn("창밖의 노을빛", en["@이미지 3"])
        self.assertEqual([x["token"] for x in r.to_line(o)], ["@이미지 2", "@이미지 3"])                     # 이름이나 글을 적은 것만 (시트 한 장은 정해진 줄로)
        t = r.base(o)
        for w in ("THE PLACE", "MOVEMENT", "SOUND", "FACES"):
            self.assertIn(w, t)
        a[3].update(line="the sunset light only.", line_of=r.mark(a[3]))
        self.assertIn("— the sunset light only.", r.refs(o))
        self.assertTrue(any("①" in c["t"] and c.get("refit") for c in r.check(t, o)))                        # 글에 옛 설명이 남아 있으면 알린다
        self.assertFalse(any("①" in c["t"] for c in r.check(r.refit(t, o), o)))
        a[3]["take"] = "창밖의 눈"
        self.assertNotIn("sunset", r.refs(o))
        self.assertEqual(len(r.items(dict(o, model="kling"))), 2)
        self.assertTrue(any("Element" in n for n in r.notes(dict(o, model="kling"))))
        self.assertEqual(r.web(r.mcp(t)), t)

    def test_changed(self):
        from nfcedit import regen as r
        self.assertEqual(r.changed("a\nb\n\nc", "a\nb\nc"), 0)
        self.assertEqual(r.changed("a\nb\nc", "a\nB\nx\nc"), 2)

    def test_carry_and_swap(self):
        from nfcedit import regen as r
        old = "SEEDANCE 2.5 · 720p · 8 seconds · 24 fps\n\nREFERENCES\n<<<image_1>>> — first frame\n@Video 2 — motion\n\nTHE SHOT\nHe turns to <<<image_1>>>.\n\nPURE VIDEO, NO SUBTITLES"
        t = r.carry(old)
        self.assertEqual(t, "THE SHOT\nHe turns to [원래 첨부 이미지 1].")
        self.assertEqual(r.leftovers(t), ["이미지 1"])
        o = self.o(prompt=old)
        b = r.base(o)
        self.assertEqual(b.count("THE SHOT"), 1)
        self.assertTrue([c for c in r.check(b, o) if c["lv"] == "bad" and "원래 프롬프트" in c["t"]])
        self.assertFalse([c for c in r.check(r.swap(b, "이미지 1", "@동영상 1"), o) if c["lv"] == "bad"])
        o2 = dict(o, sec=6, res="720p", before="shot")                                           # 설정을 바꾸면 알리고, 다시 맞추면 풀린다
        self.assertTrue([c for c in r.check(b, o2) if "머리줄" in c["t"] and c["lv"] == "bad"])
        n = r.refit(b, o2)
        self.assertTrue(n.startswith(r.head(o2)) and "He turns to" in n and "the shot to extend" not in n)

    def test_check(self):
        from nfcedit import regen as r
        o = self.o()
        b = r.base(self.o(action="He sits."))
        lv = lambda add, **kw: {(c["lv"], c["hit"]) for c in r.check(b + "\n" + add, dict(o, **kw)) if c["lv"] != "ok"}      # noqa: E731
        self.assertIn(("bad", "@이미지 7"), lv("See @이미지 7."))
        self.assertIn(("bad", "7"), lv("He stands at 7 seconds."))
        self.assertIn(("bad", "0:09"), lv("0:09 he stands."))
        self.assertNotIn("blood", {h for _k, h in lv("with blood on it")})                           # 직접적인 말은 막지 않는다 (59-1)
        self.assertIn(("bad", "blood"), lv("with blood on it", softer=True))                         # 거부된 뒤에는 바꾸라고 알린다
        self.assertIn(("bad", "naked"), lv("a naked man"))
        self.assertIn(("warn", "slowly"), lv("He slowly rises."))
        self.assertTrue(any(k == "warn" and "left hand" in h for k, h in lv("He lifts his left hand.")))
        self.assertFalse(any("left hand" in h for _k, h in lv("He lifts his left hand, on the right side of the frame.")))
        self.assertTrue(any("ARCS" in h for _k, h in lv("The camera ARCS LEFT. Then it arcs right.")))
        self.assertIn(("bad", "extend"), {(c["lv"], c["hit"]) for c in r.check("extend it", dict(o, model="kling", res="1080p"))})
        self.assertEqual(r.check("  ", o), [])

    def test_pasted_marks(self):
        """Higgsfield에서 복사한 @[이미지 1](image_1)도 첨부 번호로 읽고, 옛 번호는 이번 번호와 헷갈리지 않게 바꾼다."""
        from nfcedit import regen as r
        self.assertEqual(r.web("@[이미지 1](image_1), @[비디오 2](video_2), @[image_3](x) @[동영상 1]"), "@이미지 1, @동영상 2, @이미지 3 @동영상 1")
        o = self.o(prompt="START FRAME: @[이미지 1](image_1) is the first frame.")
        self.assertIn("[원래 첨부 이미지 1] is the first frame", r.brief(o, 4.0))
        self.assertTrue([c for c in r.check(r.base(self.o()) + "\nSee @[철수](element_9).", self.o()) if c["lv"] == "bad" and c["hit"] == "@[철수]"])

    def test_blank_means_standard(self):
        """가져올 것을 비우면 정해진 글을 쓴다 (한 칸만 고쳐도 다른 칸은 그대로)."""
        from nfcedit import regen as r
        self.assertEqual(r.refs(self.o(adds=[self.add(take="", leave="")])), r.refs(self.o(adds=[self.add()])))
        x = r.items(self.o(adds=[self.add(take="얼굴만", leave="")]))[-1]
        self.assertEqual((x["take"], x["leave"]), ("얼굴만", r.ADD["sheet"][3]))

    def test_scan(self):
        """만들기 전에 정한 것: 답 읽기 → 고른 것 → 쓰는 AI와 기본 틀에."""
        from nfcedit import regen as r, regenscan as z
        rows = z.read('{"start": [], "end": [], "issues": [{"kind": "prop", "say": "마이크가 다릅니다.", "bad": "변합니다.", "fixes": [{"label": "내보내기", "do": "나간다.", "en": "It leaves."}, {"label": "", "do": "x", "en": ""}]}, {"kind": "?", "say": "해결 없음", "bad": "", "fixes": []}, 3]}')
        self.assertEqual([(x["kind"], x["pick"], len(x["fixes"])) for x in rows], [("prop", 0, 1), ("other", -1, 0)])      # 되는 방법이 없으면 직접 적거나 그대로 두게 남긴다
        rows = rows[:1]
        o = self.o(kind="link", fixes=rows)
        self.assertIn("It leaves.", r.base(o))
        self.assertIn("나간다. / 영어: It leaves.", r.brief(o))
        rows[0]["pick"] = -1
        self.assertNotIn("It leaves.", r.base(o))
        self.assertIn("그대로 두기로 함", r.brief(o))
        rows[0].update(pick="own", own="치운다")
        self.assertEqual(z.lines(rows), ["치운다"])
        self.assertEqual(z.problems('{"problems": [{"hit": "a", "why": "", "fix": ""}, {"hit": "b", "why": "w", "fix": ""}]}'), [{"hit": "b", "why": "w", "fix": ""}])

    def test_mute_talk(self):
        """대사가 없다고 쓰고 말하는 동작을 쓴 글 (장군 컷에서 실제로 나온 글)."""
        from nfcedit import regenscan as z
        self.assertTrue(z.mute_talk("He finishes his phrase, closes his mouth. SOUND No spoken words in this shot."))
        self.assertTrue(z.mute_talk("His lips open into the mouth shape of @이미지 1. No dialogue."))
        self.assertFalse(z.mute_talk("He finishes his phrase and bows."))
        self.assertFalse(z.mute_talk("His lips stay closed for the whole shot. No spoken words. He is not speaking."))

    def test_brief_has_no_paths(self):
        from nfcedit import regen as r
        o = self.o(adds=[self.add(who="장군"), self.add("prop", who="총")], qa=[{"q": "어디를 보나요?", "a": "앞을 봅니다"}], now={"path": "/tmp/x.mp4", "name": "x"}, prompt="p", need=4.0)
        for t in (r.brief(o, 4.0), r.handoff(o, 4.0)):
            self.assertFalse(".png" in t or "/tmp" in t or ".mp4" in t)

    def test_read(self):
        from nfcedit import aiapi, regen as r
        g = r.read('{"prompt": "' + "A long prompt with <<<video_1>>> and more words to pass the limit." * 2 + '", "about": "a", "ask": ["b", "", "c", "d", "e"], "lines": [{"token": "<<<image_2>>>", "line": "x y"}, "z"]}')
        self.assertEqual(g["lines"], {"@이미지 2": "x y"})
        self.assertIn("@동영상 1", g["prompt"])
        self.assertEqual(g["ask"], ["b", "c", "d"])
        self.assertRaises(aiapi.AIError, r.read, '{"prompt": "short", "about": "", "ask": []}')

    def test_fit(self):
        """첫 화면이 맞음 · 컷 연결로 맞출 수 있음 · 튐(뒤의 맞는 자리) · 다른 영상."""
        import cv2
        import numpy as np
        from nfcedit import regendesk as d
        rng = np.random.default_rng(3)
        big = cv2.GaussianBlur(cv2.resize(rng.integers(0, 255, (90, 160, 3), np.uint8), (1280, 720), interpolation=cv2.INTER_NEAREST), (0, 0), 2)

        def cam(z, dx=0):
            M = np.float32([[z, 0, 320 - 640 * z + dx], [0, z, 180 - 360 * z]])
            return cv2.warpAffine(big, M, (640, 360), flags=cv2.INTER_AREA)
        a = cam(.6)
        self.assertEqual(d.fit(a, [cam(.6), cam(.61)])["st"], "same")
        f = d.fit(a, [cam(.588, -6)])
        self.assertEqual((f["st"], "작게" in f["say"], "왼쪽" in f["say"]), ("fix", True, True))
        j = d.fit(a, [cam(.6 * (.88 + .01 * i)) for i in range(20)])
        self.assertEqual(j["st"], "jump")
        self.assertTrue(abs(j["cut"] - 12) <= 1)
        other = cv2.GaussianBlur(rng.integers(0, 255, (360, 640, 3), np.uint8), (0, 0), 3)
        self.assertEqual(d.fit(a, [other])["st"], "unknown")

    def test_link_room(self):
        """연결 컷 자리: 앞뒤에서 덜어 낸 합이 새 영상 길이와 같고, 컷마다 1초는 남긴다. 자리가 없으면 끼워 넣기."""
        from types import SimpleNamespace
        from nfcedit.regendesk import KEEP_MIN, OrderDesk
        dk = OrderDesk(SimpleNamespace())
        for la, lb, sec, want in ((10, 10, 4, (2, 2)), (2, 10, 4, (1, 3)), (10, 2.5, 5, (3.5, 1.5)), (2, 2, 4, (0, 0))):
            o = {"kind": "link", "room": "keep", "sec": sec, "prev": {"a": 0, "b": la}, "next": {"a": 0, "b": lb}}
            a, b = dk._cuts(o)
            self.assertEqual((a, b), want)
            if a + b:
                self.assertTrue(abs(a + b - sec) < .07 and la - a >= KEEP_MIN - .01 and lb - b >= KEEP_MIN - .01)
        self.assertEqual(dk._cuts({**o, "prev": {"a": 0, "b": 9}, "next": {"a": 0, "b": 9}, "room": "add"}), (0, 0))

    def test_ai_retry_and_two(self):
        """검사에 걸리면 한 번만 다시 묻고, 두 AI면 둘 다 남긴다."""
        import json as js
        import logging
        from types import SimpleNamespace
        from unittest import mock
        from nfcedit.regendesk import OrderDesk
        good, bad = ("THE SHOT\nHe sits on the chair and looks ahead, calm and quiet, until the end of the clip." + x for x in ("", " @이미지 9"))
        ans = lambda p: js.dumps({"prompt": p, "about": "", "ask": []})                                       # noqa: E731
        dk = OrderDesk(SimpleNamespace(_log=logging.getLogger("x"), _data="/없는폴더", ai_use=lambda: "claude", _dict=SimpleNamespace(why=lambda: "끔", cfg=lambda: {"on": False}, words=lambda t: [], lessons=SimpleNamespace(sheet=lambda *t: ""))))
        dk.o = self.o(root="k", must="", softer=False, denied="", calm=[], why={}, mend=None, form="", noframe=[], study=None, used=[], fresh=[], text="", how="", about="", ask=[], answers=[], qa=[], back="", drafts=[], key="k", scan=None, fixes=[], made=None, review=None)
        with mock.patch.object(dk, "_say"), mock.patch.object(dk, "_reread", return_value=([], 0, set())) as rd, mock.patch.object(dk, "_study_sig", return_value="s"), mock.patch.object(dk, "ai_info", return_value={"on": True}), mock.patch.object(dk, "parts", return_value=["x"]), mock.patch.object(dk, "_store"), mock.patch.object(dk, "view", return_value={}):
            for first, again, n in ((good, None, 1), (bad, good, 2), (bad, bad, 2)):
                rs = [[{"who": "claude", "text": ans(first), "usd": .01}]] + ([[{"who": "claude", "text": ans(again), "usd": .01}]] if again else [])
                with mock.patch.object(dk, "_ask", side_effect=rs) as q:
                    dk.ai()
                self.assertEqual(q.call_count, n)
                self.assertEqual("@이미지 9" in dk.o["text"], again == bad)
            # 다시 읽어 찾은 것이 있으면 그것을 알려 한 번 고치고, 결과를 검사에 남긴다
            rd.return_value = ([{"hit": "He sits", "why": "앉지 않습니다.", "fix": "서 있다고 쓴다"}], .01, None)
            with mock.patch.object(dk, "_ask", side_effect=[[{"who": "claude", "text": ans(good), "usd": .01}], [{"who": "claude", "text": ans(good + " He stands."), "usd": .01}]]) as q:
                self.assertEqual(dk.ai()["usd"], .03)
            self.assertTrue("앉지 않습니다." in "\n".join(q.call_args[0][0]) and "He stands." in dk.o["text"] and len(dk.o["review"]["fixed"]) == 1)
            rd.return_value = ([], 0, None)
            with mock.patch.object(dk, "_ask", return_value=[{"who": w, "text": ans(good), "usd": .01} for w in ("claude", "openai")]):
                dk.ai()
            self.assertEqual([x["who"] for x in dk.o["drafts"]], ["claude", "openai"])
            # 답을 넣어 고쳐 쓰기: 지금 글을 함께 보내고, 답한 것만 남기고, 이전 글로 돌아갈 수 있다
            dk.o.update(text=dk.o["text"], how="claude", ask=["시선은?", "카메라는?"], answers=["청중을 본다", ""])
            was = dk.o["text"]
            self.assertRaises(ValueError, OrderDesk.answer, self._no_answer(dk))
            with mock.patch.object(dk, "_ask", return_value=[{"who": "claude", "text": ans(good + "\\nHe looks at the audience."), "usd": .01}]) as q:
                got = dk.answer()
            sent = "\n".join(x for x in q.call_args[0][0] if isinstance(x, str))
            self.assertTrue("시선은? → 청중을 본다" in sent and "카메라는? → (답 없음)" in sent and was in sent)
            self.assertEqual((got["lines"], dk.o["qa"], dk.o["ask"]), (1, [{"q": "시선은?", "a": "청중을 본다"}], []))
            dk.back()
            self.assertEqual((dk.o["text"], dk.o["ask"], dk.o["qa"]), (was, ["시선은?", "카메라는?"], []))
            dk.back()
            self.assertIn("audience", dk.o["text"])

    @staticmethod
    def _no_answer(dk):
        from types import SimpleNamespace
        return SimpleNamespace(_need=lambda: dict(dk.o, answers=["", " "]), ai_info=lambda: {"on": True}, api=dk.api)

    def test_recycle_and_ours(self):
        """NFC가 만든 파일만 고르고, 휴지통에 넣지 못하면 지우지 않는다."""
        import ctypes
        import os
        import tempfile
        from nfcedit import recycle, regendesk as d
        self.assertTrue(ctypes.create_unicode_buffer(recycle.joined(["/a/가", "/b"]))[:].endswith("b\0\0"))
        t = tempfile.mkdtemp()
        for f in ("이미지 1.png", "이미지 3.png", "새 영상.mp4", "프롬프트.txt"):
            open(os.path.join(t, f), "w").close()
        self.assertEqual(d.ours(t), [])
        with open(os.path.join(t, "첨부 목록.txt"), "w", encoding="utf-8-sig") as h:
            h.write("첨부 목록\n\n@이미지 1  ←  이미지 1.png\n  무엇: 장소\n@동영상 1  ←  동영상 1.mp4\n@이미지 2  ←  ../x.png\n")
        self.assertEqual(d.ours(t), ["이미지 1.png", "프롬프트.txt", "첨부 목록.txt"])
        if os.name != "nt":
            self.assertFalse(recycle.trash([os.path.join(t, "이미지 1.png")]))
            self.assertTrue(os.path.exists(os.path.join(t, "이미지 1.png")))
            self.assertTrue(recycle.trash([os.path.join(t, "이미지 1.png")], os.path.join(t, "bin")))

    def test_slide(self):
        """당길 때: 영상과 묶인 소리는 넘어온 앞 소리를 줄이고 함께, 음악은 닿는 데까지만."""
        from nfcedit.regendesk import OrderDesk
        F = 40
        c = lambda i, s, d, **k: Clip(i, s * F, d * F, media=i, **k)                                          # noqa: E731
        from nfcore.model import Timeline, Track
        tl = Timeline(tracks=(Track("v", "video", clips=(c("a", 0, 10), c("b", 20, 10, link="l"))), Track("s", "audio", clips=(c("x", 0, 18), c("y", 20, 10, link="l"))),
                              Track("m", "audio", clips=(c("p", 0, 19), c("q", 21, 5)))))
        got = {x.id: (x.start // F, x.dur // F) for _t, x in OrderDesk._slide(tl, 20 * F, -4 * F).clips()}
        self.assertEqual(got, {"a": (0, 10), "b": (16, 10), "x": (0, 16), "y": (16, 10), "p": (0, 19), "q": (19, 5)})


class HiggsfieldCli(unittest.TestCase):
    """영상 생성 연결 (중간본 55). 답의 모양이 조금 달라도 읽고, 비용표 없이는 보내지 않는다."""

    def test_read(self):
        import os
        import tempfile
        from unittest import mock
        from nfcedit import hfcli as h
        u = "251557f4-1111-4111-8111-000000000001"
        said = lambda t: mock.patch.object(h, "run", return_value=t)                                       # noqa: E731
        for t in (f'["{u}"]', f'[{{"id": "{u}", "status": "queued"}}]', f'{{"job": {{"id": "{u}"}}}}', f"Created job {u}"):
            with said(t):
                self.assertEqual(h.create(["m"]), u)
        for t, c in (('{"credits": 12, "credits_exact": 11.5}', 11.5), ('{"data": {"credits": "48"}}', 48), ("12.5 credits", 12.5), (f"job {u}: 1,200 credits", 1200)):
            with said(t):
                self.assertEqual(h.cost(["m"]), c)
        for t, c in (('{"email": "a@b.c", "credits": 4331.09}', 4331.09), ("a1@b.c — Ultra plan, 4,331 credits", 4331)):
            with said(t):
                got = h.account()
            self.assertEqual(got["credits"], c)
            self.assertNotIn("@", str(got))
        for t, st in (('{"status": "in_progress"}', "run"), ('[{"status": "completed", "result_url": "https://x/a.mp4"}]', "done"), ('{"status": "completed"}', "other"), ('{"status": "nsfw"}', "stop"),
                      ('{"status": "failed", "fail_reason": "bad"}', "stop"), ('{"status": "completed", "result_url": "file:///etc/passwd"}', "other"), ('{"status": "새 말"}', "other")):
            with said(t):
                self.assertEqual(h.get(u)["st"], st, t)
        for rc, t, code in ((2, "Error: Not authenticated.", "login"), (4, "Error: No workspace selected.", "workspace"), (1, "HTTP 402: insufficient credits", "credits"), (1, "request failed (no response received)", "net"),
                            (1, "HTTP 429", "busy"), (1, "Unknown model 'x'", "missing"), (1, "Error: Invalid values: duration=3", "bad")):
            self.assertEqual(h.explain(rc, t).code, code, t)
        d = tempfile.mkdtemp()                                                                            # npm이 만든 폴더에서 진짜 실행 파일을 찾는다
        v = os.path.join(d, "node_modules", "@higgsfield", "cli", "vendor")
        os.makedirs(v)
        open(os.path.join(v, "hf.exe" if os.name == "nt" else "hf"), "w").close()
        self.assertTrue(h._npm_exe(d).startswith(v))

    def test_fit(self):
        from nfcedit import hfcli as h
        sc = {"params": {"mode": ["video_extension"], "resolution": ["480p", "720p"], "duration": None}}
        a = ["m", "--mode", "video_extension", "--resolution", "480p", "--duration", "4", "--generate_audio", "true", "--video-references", "u", "--prompt", "--- x"]
        self.assertEqual(h.fit(a, sc), a[:7] + a[9:])                                                      # 받지 않는 항목은 빼고 첨부와 글은 그대로
        self.assertEqual(h.fit(a, {"params": {}}), a)
        self.assertRaises(h.HfError, h.fit, ["m", "--resolution", "4k"], sc)
        self.assertRaises(h.HfError, h.fit, ["m", "--draft_job_id", "x"], sc)

    def test_args(self):
        from nfcedit import regen as r
        o = OrderSheet().o(kind="link", adds=[OrderSheet.add(), OrderSheet.add("voice")])
        o["text"] = r.base(o)
        a = r.cli_args(o, {x["token"]: x["id"] for x in r.items(o)})
        self.assertEqual([a[i + 1] for i, k in enumerate(a) if k.endswith("-references")], ["prev", "nextfirst", "add0", "add1"])
        self.assertTrue("<<<audio_1>>>" in a[-1] and "@" not in a[-1] and a[-2] == "--prompt")
        self.assertIn("omni_reference", r.cli_args(dict(o, kind="redo", before="shot"), {x["token"]: "u" for x in r.items(dict(o, kind="redo", before="shot"))}))


class GenDefects(unittest.TestCase):
    """생성 결함 찾기 (중간본 50)."""

    def test_hide_and_gone(self):
        from nfcedit.gendesk import gone, hide
        for box in ([.9, .4, 1, .8], [0, .3, .08, .6], [.3, .9, .6, 1], [.4, 0, .6, .1]):
            z, x, y = hide(box)
            self.assertTrue(1 < z <= 1.35)
            p = {"z0": z, "z1": z, "x": x, "y": y, "a": 0, "b": TPS}
            self.assertTrue(gone(box, p, 0, 1), box)
            self.assertFalse(gone([.4, .4, .6, .6], p, 0, 1))
            q = dict(p, z0=1.0)                                # 서서히 확대되면 처음에는 보인다
            self.assertFalse(gone(box, q, 0, 1))
        self.assertIsNone(hide([.4, .3, .6, .7]))
        self.assertIsNone(hide([0, 0, 1, 1]))
        self.assertFalse(gone([.9, .4, 1, .8], None, 0, 1))

    def test_times(self):
        from nfcedit import gencheck as gc
        for a, b in ((0, 10), (3.2, 5), (1, 1.5)):
            ts = gc.times(a, b)
            self.assertTrue(gc.N_MIN <= len(ts) <= gc.N_MAX and ts[0] >= a and ts[-1] < b and ts == sorted(ts))
            for s in ([a + .1], [b - .1], [a, b], []):
                d = gc.dense_times({"s": s}, a, b)
                self.assertTrue(len(d) >= 2 and d[0] >= a and d[-1] < b, (a, b, s, d))

    def test_read_and_settle(self):
        from nfcedit import gencheck as gc
        t = '{"defects": [{"code": "hand", "s": [2.0, 2.5], "box": [90, 10, 70, 30], "where": "손", "severity": 2, "sure": 0.8}, {"code": "x", "s": 1}, {"code": "face", "s": 3, "box": "?", "severity": 1, "sure": 0.2}], "note": ""}'
        r = gc.read(t)["defects"]
        self.assertEqual([d["code"] for d in r], ["hand", "face"])
        self.assertEqual(r[0]["box"], [.7, .1, .9, .3])
        self.assertEqual([d["code"] for d in gc.worth(r)], ["hand"])           # 약하고 자신 없는 것은 다시 보지 않는다
        c = gc.read2('{"what": "녹음", "real": true, "severity": 3, "sure": 0.9, "from": 1.8, "to": 99}')
        g = gc.settle(r[0], c, 0, 4)
        self.assertEqual((g["from"], g["severity"]), (1.8, 3))
        self.assertTrue(g["from"] <= g["to"] <= 4)
        self.assertIsNone(gc.settle(r[0], dict(c, real=False), 0, 4))
        self.assertIsNone(gc.settle(r[0], dict(c, sure=.2), 0, 4))
        two = gc.merge([[r[0]], [dict(r[0], s=[2.4], sure=.95), dict(r[0], s=[9.0])]])
        self.assertEqual([d["sure"] for d in two], [.95, .8])                  # 같은 때·자리는 하나로

    def test_two_ais(self):
        """두 AI를 함께 쓸 때: 하나만 맞다고 하면 '확인 필요', 둘 다 아니라면 뺀다. 의심이 없으면 다시 묻지 않는다."""
        import logging
        import numpy as np
        from unittest import mock
        from nfcedit import gendesk
        one = '{"defects": [{"code": "pop", "s": [2.0], "box": [80, 40, 100, 70], "where": "손", "severity": 2, "sure": 0.7}], "note": ""}'
        yes = '{"what": "나타남", "real": true, "severity": 3, "sure": 0.9, "from": 1.9, "to": 2.4}'
        no = yes.replace("true", "false")
        f = np.zeros((1080, 1920, 3), np.uint8)
        for again, want in (((yes, no), (1, True)), ((yes, yes), (1, False)), ((no, no), (0, None))):
            asked = []

            def ask(task, text, **kw):
                asked.append(kw["system"])
                ts = (one, '{"defects": [], "note": ""}') if len(asked) == 1 else again
                self.assertNotIn(".mp4", " ".join(p for p in kw["parts"] if isinstance(p, str)))
                return [{"who": w, "text": t, "usd": .01} for w, t in zip(("claude", "openai"), ts)]
            api = mock.Mock(ai_ask=ask, _log=logging.getLogger("x"))
            with mock.patch.object(gendesk, "grab", lambda path, size, ts, a: [(t, f) for t in ts]), mock.patch.object(gendesk, "small", lambda *a: []):
                r, usd = gendesk.GenDesk(api).look("비밀.mp4", (1920, 1080), 0, 5)
            self.assertEqual(len(asked), 2)
            self.assertAlmostEqual(usd, .04)
            self.assertEqual((len(r["found"]), r["found"][0]["split"] if r["found"] else None), want)

    def test_cuts(self):
        import numpy as np
        from nfcedit import gencheck as gc
        rng = np.random.default_rng(1)
        a, b = rng.integers(0, 90, (54, 96)), rng.integers(120, 220, (54, 96))
        fs = [np.uint8(a + i % 2) for i in range(12)] + [np.uint8(b + i % 2) for i in range(12)]
        self.assertEqual(gc.cuts_of(fs), [1.0])
        self.assertEqual(gc.cuts_of([np.uint8(a + i) for i in range(24)]), [])



class FasterSameTest(unittest.TestCase):
    """중간본 51: 나눠 계산해도 결과는 한 값도 다르지 않다."""

    def test_colour_and_sharpness(self):
        import cv2
        import numpy as np
        from nfc import grade, texture
        r = np.random.default_rng(3)
        im = cv2.GaussianBlur(r.integers(0, 256, (400, 640, 3), np.uint8), (0, 0), 1.2)
        g = grade.Grade.__new__(grade.Grade)
        g.ok, g.table = True, r.integers(-40, 40, (grade.Q ** 3, 3)).astype(np.int16)
        g.drift_luts = [np.stack([np.clip(np.arange(256) * k + 3, 0, 255).astype(np.uint8) for k in (.9, 1.05, 1.1)])]
        ch = cv2.split(im)
        cb = cv2.merge([cv2.LUT(ch[c], g.drift_luts[0][c]) for c in range(3)])
        q = (cb >> 1).astype(np.uint32)
        want = np.clip(cb.astype(np.int16) + g.table[(q[..., 0] * grade.Q + q[..., 1]) * grade.Q + q[..., 2]], 0, 255).astype(np.uint8)
        self.assertTrue(np.array_equal(g.apply(im, 0), want))
        f = im.astype(np.float32)
        want = np.clip(f + .8 * (f - cv2.GaussianBlur(f, (0, 0), texture.SIGMA * 640 / 1920.0)), 0, 255).astype(np.uint8)
        self.assertTrue(np.array_equal(texture.apply_sharp(im, .8), want))

    def test_parallel_order_and_nesting(self):
        from nfc import par
        self.assertEqual(par.run(lambda x: sum(par.run(lambda y: x * y, range(5))), range(40)), [x * 10 for x in range(40)])


class PreTrialTest(unittest.TestCase):
    """중간본 51: 체크리스트를 보는 동안 미리 하는 시험."""

    def test_rests_while_editing_or_playing(self):
        import threading
        import time
        from nfcedit.seams import _Quiet

        class A:
            playing, _user_at = True, 0.0

        class C:
            def check(self):
                pass
        a, pre = A(), {"fast": False}
        t = threading.Thread(target=_Quiet(C(), a, pre).check, daemon=True)
        t.start()
        time.sleep(.4)
        self.assertTrue(t.is_alive())                       # 재생 중에는 쉰다
        pre["fast"] = True
        t.join(2)
        self.assertFalse(t.is_alive())                      # '이대로 작업'을 누르면 쉬지 않는다
        a.playing, a._user_at, pre["fast"] = False, time.time(), False
        t = threading.Thread(target=_Quiet(C(), a, pre).check, daemon=True)
        t.start()
        time.sleep(.3)
        self.assertTrue(t.is_alive())                       # 방금 편집했으면 잠시 쉰다
        a._user_at = 0
        t.join(2)
        self.assertFalse(t.is_alive())


def fake_dict(root, note="조심해서 씀"):
    """작은 가짜 사전 폴더 (중간본 59)."""
    base = os.path.join(root, "사전")
    os.makedirs(os.path.join(base, "도구"), exist_ok=True)
    f = {
        "01_일상동작.txt": """사전 01 일상동작
════════
가-1. 절뚝이며 걷기 — 다친 다리를 끌고 천천히 걷는다
- 쓰임: 다친 사람이 걷는 장면
- 쓰는 법: 끌리는 다리와 짚는 손을 따로 적는다 "He limps, drags his left leg, and his weight falls on the stick."
- 출처: 가짜영화 (GAZZA #3)
════════
가-2. 문을 열고 나가기 — 문고리를 돌리고 나간다
- 예문: "She turns the handle and walks out."
════════
""",
        "10_카메라.txt": """사전 10 카메라
════════
나-1. 손에 든 카메라 — 핸드헬드로 따라간다
- 예문: "The handheld camera follows him, with a small sway at every step."
════════
""",
        "90_영화별색인_GAZZA.txt": "사전 90\n#3 눈밭 · 부상병이 절뚝이며 걷는다 · 형태 실사 → 사전 01 가-1, 사전 10 나-1\n\n",
        "97_색인.txt": "절뚝임 (같은 뜻: 절름거림) — 사전 01 가-1\n핸드헬드 — 사전 10 나-1\n",
        "98_항목목록.txt": """사전 01 가-1 | 절뚝이며 걷기 | GAZZA | 모델 Seedance 2.5 · 실사 | 1 | 검색어: 절뚝임, limp
사전 01 가-2 | 문을 열고 나가기 | GAZZA | 모델 Seedance 2.5 · 실사 | 1 | 검색어: 문, door
사전 10 나-1 | 손에 든 카메라 | GAZZA | 모델 Kling 3.0 · 실사 | 1 | 검색어: 핸드헬드, handheld
""",
        "도구/한영.txt": "절뚝임 | limp | 절름거림, 절뚝이며\n핸드헬드 | handheld | 손에 든 카메라\n",
        "도구/다른말.txt": "", "도구/주의.txt": f"01 가-1 | {note}\n", "도구/주의단어.txt": "sway | 화면이 크게 흔들림 | by a few percent of the frame\n",
    }
    for n, t in f.items():
        with open(os.path.join(base, n), "w", encoding="utf-8") as h:
            h.write(t)
    return root


class PromptDict(unittest.TestCase):
    """프롬프트 사전과 사전 팩 (중간본 59)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        fake_dict(self.d)
        try:
            import Cryptodome  # noqa: F401
        except ImportError:
            self.skipTest("pycryptodomex 없음")

    def test_read_and_find(self):
        from nfcedit import dictfind, dictmake
        c = dictmake.read_folder(self.d)
        self.assertEqual(set(c.items), {"01 가-1", "01 가-2", "10 나-1"})
        self.assertIn("01 가-1", c.find(["절름거림"])[0])                          # 같은 뜻 → 한영 표로 넓힘
        self.assertEqual(dictfind.stems("dragging his leg"), ["dragg his leg", "dragge his leg", "drag his leg"])
        self.assertIn("01 가-1", dictfind.gather(c, [{"name": "x", "ko": [], "en": ["limping"]}])[0]["ids"])       # 영어 변화형
        self.assertNotIn("01 가-2", c.find(["절뚝임"])[0])
        g = dictfind.gather(c, [{"name": "걷기", "ko": ["절뚝임"], "en": []}], "seedance", "실사", [])
        self.assertEqual(g[0]["ids"][0], "01 가-1")
        t = dictfind.excerpt(c, "01 가-1")
        self.assertIn("drags his left leg", t)
        self.assertEqual(dictfind.words(c, "a sway")[0][0], "sway")
        w = dictfind.Content({}, {}, [], {"주의단어": [["faint", "약화 문장을 겹치면 입김이 보이지 않음", "하나만"]]})
        self.assertEqual([len(dictfind.words(w, t)) for t in ("a faint line of blood", "faint white breath")], [0, 1])     # 입김이 없는 컷에 입김 주의를 내지 않는다

    def test_rank(self):
        """여러 뜻이 함께 맞는 항목이 먼저 (59-1). 59에서는 제목에 한 낱말이 있는 항목이 앞을 채웠다."""
        from nfcedit import dictfind
        long = " 장면을 설명하는 글이 이어진다." * 12
        items = {f"06 가-{n}": f"가-{n}. 피 한 방울 {n}번째\n- 쓰는 법: \"blood\" 피가 떨어진다.{long}" for n in range(1, 41)}
        items["06 나-9"] = f"나-9. 작은 상처와 한 줄\n- 쓰는 법: \"a thin line of blood on the forehead\" 이마에서 피가 흐른다.{long}"
        items["06 나-10"] = f"나-10. 얼굴 가까이\n- 쓰는 법: 이마에 피가 있다.{long}"
        lst = {i: (t.split("\n")[0].split(". ", 1)[1], "", "S2.5" if i != "06 나-10" else "K4.0", [], "실사") for i, t in items.items()}
        c = dictfind.Content(items, lst, [], {"한영": [["피", "blood", ""], ["이마", "forehead", ""]]})
        g = dictfind.gather(c, [{"name": "이마의 피", "ko": ["피", "이마"], "en": ["blood"]}])[0]
        self.assertEqual((g["ids"][:2], g["both"], g["n"], len(g["ids"])), (["06 나-9", "06 나-10"], 2, 42, 20))
        self.assertEqual(len(dictfind._ideas(c, {"ko": ["피", "이마"], "en": ["blood", "forehead"]})), 2)       # 피와 blood는 한 뜻

    def test_close(self):
        """흩어진 두 말보다 한 문장에 함께 나오는 말이 먼저, '같은 말'로만 적힌 말(뺨)은 얼굴·타격으로 넓히지 않는다 (59-2)."""
        from nfcedit import dictfind, regenplan as rp
        pad = " 다른 이야기가 길게 이어진다." * 40
        items = {"06 가-1": "가-1. 맞은 뺨\n- 쓰는 법: 뺨에 피가 조금 묻는다." + pad, "01 가-2": f"가-2. 뺨에 입맞춤\n- 쓰는 법: 뺨에 입을 맞춘다.{pad} 멀리 피가 보인다.",
                 "03 가-3": "가-3. 주먹 치기\n- 쓰는 법: \"a punch\" 주먹을 날린다." + pad, "06 가-4": "가-4. 피 한 줄\n- 쓰는 법: \"blood\" 피가 흐른다." + pad}
        c = dictfind.Content(items, {i: (t.split("\n")[0][5:], "", "S2.5", [], "실사") for i, t in items.items()}, [], {"한영": [["타격", "punch", "주먹, 뺨"], ["얼굴", "face", "뺨"], ["피", "blood", ""]]})
        self.assertEqual(rp.must("뺨에 피", c)[0]["ko"], ["뺨에 피", "뺨", "피"])
        g = dictfind.gather(c, rp.must("뺨에 피", c))[0]
        self.assertEqual((g["ids"][0], g["both"], g["n"]), ("06 가-1", 1, 3))
        self.assertNotIn("03 가-3", g["ids"])
        self.assertEqual(len(dictfind._ideas(c, {"ko": ["뺨에", "뺨"], "en": []})), 1)

    def test_must(self):
        from nfcedit import dictfind, dictmake, regenplan as rp
        c = dictmake.read_folder(self.d)
        self.assertEqual([(e["name"], e["ko"], e["en"]) for e in rp.must("이마의 피, blood on the snow, , 이마의 피")],
                         [("이마의 피", ["이마의 피", "이마", "피"], []), ("blood on the snow", [], ["blood on the snow", "blood", "snow"])])
        self.assertEqual(rp.must("손에 든 카메라", c)[0]["ko"], ["손에 든 카메라"])                        # 표에 있는 말은 나누지 않는다
        self.assertEqual(len(rp.must("가, 나, 다, 라, 마")), rp.MUST)
        # 어느 언어로 적어도 두 언어로 찾는다: AI가 붙인 짝(표에 없는 말도), AI가 빠뜨리면 한영 표
        p = rp.read_plan('{"els": [], "must": [{"name": "kneeling", "words": [{"ko": "무릎 꿇기", "en": ["kneeling", "on his knees"]}]}, {"name": "회전목마", "words": [{"ko": "회전목마", "en": ["carousel"]}]}], "leave": [], "scene": [], "topics": [], "form": "실사"}')
        w = rp.join(rp.must("Kneeling, 회전목마, limping", c), p["must"])
        self.assertEqual([(set(e["ko"]), {x.lower() for x in e["en"]}) for e in w[:2]], [({"무릎 꿇기"}, {"kneeling", "on his knees"}), ({"회전목마"}, {"carousel"})])
        self.assertEqual(len(dictfind._ideas(c, w[1])), 1)                                              # 짝은 한 뜻으로 센다
        g = dictfind.gather(c, w)[2]
        self.assertTrue("절뚝임" in g["ko"] and "01 가-1" in g["ids"])                                      # limping → 절뚝임
        got = [{"name": "피", "must": True, "ko": ["피"], "en": [], "n": 1, "ids": ["01 가-1"], "snip": {}}]
        self.assertIn("■ ★ 피", rp.table(c, got))
        self.assertEqual(rp.read_pick('{"pick": [{"id": "01 가-1", "el": "★ 피"}]}', got), [{"id": "01 가-1", "el": "피"}])
        self.assertIn("꼭 찾으라고 한 말\n피", rp.ask_plan("x", {}, rp.must("피")))

    def test_pack(self):
        from nfcedit import dictmake, dictpack
        c, key, p = dictmake.read_folder(self.d), bytes(range(32)), os.path.join(self.d, "a.nfcdict")
        dictmake.write(c, p, key, "시험 1")
        self.assertEqual(dictpack.read(p, key).items, c.items)
        raw = open(p, "rb").read()
        self.assertNotIn("절뚝".encode(), raw)                                           # 본문이 그대로 보이지 않는다
        self.assertNotIn(b"limps", raw)
        with self.assertRaises(dictpack.PackError):
            dictpack.read(p, bytes(32))                                                  # 다른 열쇠
        for at in (len(raw) - 5, 30, len(raw) // 2):                                    # 한 글자라도 바뀌면 읽지 않는다
            b = bytearray(raw)
            b[at] ^= 1
            open(p, "wb").write(bytes(b))
            with self.assertRaises(dictpack.PackError):
                dictpack.read(p, key)
        open(p, "wb").write(raw[:-40])                                                  # 덜 받은 파일
        with self.assertRaises(dictpack.PackError):
            dictpack.read(p, key)
        dictmake.write(c, p, key, "시험 2", "short")
        s = dictpack.read(p, key)
        self.assertFalse(s.scenes)
        self.assertNotIn("GAZZA", json.dumps(s.raw(), ensure_ascii=False))                 # 줄인 팩에는 영화 이름이 없다

    def desk(self, **kw):
        import logging
        from types import SimpleNamespace
        from nfcedit.dictdesk import DictDesk
        api = SimpleNamespace(_settings={"dict": dict({"on": True}, **kw)}, _save_settings=lambda: None, _log=logging.getLogger("t"))
        return DictDesk(api, os.path.join(self.d, "data"))

    def test_desk(self):
        from nfcedit import dictpack
        k = self.desk(folder=self.d, src="folder")
        self.assertEqual(len(k.load().items), 3)
        self.assertIs(k.load(), k.load())
        p1, p2 = os.path.join(self.d, "1.nfcdict"), os.path.join(self.d, "2.nfcdict")
        k.make(p1, "1판", "full")
        k.make(p2, "2판", "full")
        k.install(p1)
        k.install(p2)
        k.set(src="pack")
        self.assertEqual((k.load().meta["version"], k.fell), ("2판", ""))
        mine = os.path.join(k.root, "사전.nfcdict")
        b = bytearray(open(mine, "rb").read())
        b[-3] ^= 1
        open(mine, "wb").write(bytes(b))
        self.assertEqual(k.load().meta["version"], "1판")                                     # 손상되면 전에 쓰던 팩으로
        self.assertTrue(k.fell)
        open(p1, "wb").write(b"NFCDICT1....")
        with self.assertRaises(dictpack.PackError):
            k.install(p1)                                                                   # 열 수 없는 파일은 넣지 않는다
        self.assertEqual(k.load().meta["version"], "1판")
        k.set(on=False)
        self.assertTrue(k.why())

    def test_shipped(self):
        """배포용(만드는 도구 없음)에서는 폴더를 쓰지 않는다."""
        from unittest import mock
        from nfcedit import dictdesk
        k = self.desk(folder=self.d, src="folder")
        with mock.patch.object(dictdesk, "OWNER", False):
            self.assertEqual((k.cfg()["src"], k.cfg()["folder"]), ("pack", ""))
            v = k.view()
            self.assertFalse(v["owner"] or "key" in v or "scopes" in v)
            with self.assertRaises(ValueError):
                k.make(os.path.join(self.d, "x.nfcdict"), "1", "full")

    def test_plan(self):
        from nfcedit import dictfind, dictmake, regenplan as rp
        c = dictmake.read_folder(self.d)
        p = rp.read_plan('{"els": [{"name": "걷기", "words": [{"ko": "절뚝임", "en": ["limping", "절뚝"]}]}, {"name": "", "words": [{"ko": "x", "en": []}]}], "must": [{"name": "Snow", "words": [{"ko": "눈(날씨)", "en": ["snow"]}]}], "leave": ["입김"], "scene": ["눈밭"], "topics": ["body"], "form": "만화"}')
        self.assertEqual((len(p["els"]), p["els"][0]["en"], p["form"]), (1, ["limping"], "실사"))
        g = dictfind.gather(c, p["els"], "seedance", p["form"], p["scene"])
        self.assertIn("01 가-1 | ", rp.table(c, g))
        self.assertEqual(rp.read_pick('{"pick": [{"id": "사전 01 가-1", "el": "걷기"}, {"id": "99 가-9", "el": "걷기"}]}', g), [{"id": "01 가-1", "el": "걷기"}])      # 없는 번호는 버린다
        t = rp.sheet(c, {"els": [{"name": "걷기"}, {"name": "넘어짐"}], "leave": ["입김"], "pick": [{"id": "01 가-1", "el": "걷기"}]})
        self.assertTrue("drags his left leg" in t and "넘어짐" in t and "입김" in t and "조심해서 씀" in t)


class Link(unittest.TestCase):
    """중간본 60-3: 공식 연결 로그인과 기록 목록 (가짜 서버)."""
    def link(self, n=150):
        import importlib.util
        from unittest import mock
        from nfcedit import hfmcp
        spec = importlib.util.spec_from_file_location("fake_hfmcp", os.path.join(os.path.dirname(__file__), "..", "..", "lab", "fake_hfmcp.py"))
        if not spec or not os.path.exists(spec.origin):
            self.skipTest("lab 없음")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        ids = [f"{k:08x}-3333-4333-8333-333333333333" for k in range(n)]
        f = m.Fake([{"id": i, "url": f"https://x/hf_{i}.mp4", "at": 1794840000.5 - k} for k, i in enumerate(ids)])
        self.addCleanup(f.close)
        p = mock.patch.dict(os.environ, {"NFC_HF_MCP": f.url, "NFC_HF_CLI": "x"})
        p.start()
        self.addCleanup(p.stop)
        self.said = []
        log = mock.Mock()
        log.info = log.warning = lambda t, *a: self.said.append(t % a if a else t)
        return hfmcp.Link(log), f, ids

    def go(self, url):
        import threading
        import urllib.request
        self.opened = url
        threading.Thread(target=lambda: urllib.request.urlopen(url).read(), daemon=True).start()

    def test_all(self):
        from nfcedit import hfcli
        k, f, ids = self.link()
        with self.assertRaises(hfcli.HfError) as e:
            k.page(2e9)
        self.assertEqual((e.exception.code, k.on(), f.log), ("login", False, []))                # 로그인 전에는 아무것도 부르지 않는다
        k.login(self.go)
        self.assertTrue(k.on() and "code_challenge_method=S256" in self.opened)
        rows, nxt = k.page(2e9)
        self.assertEqual((len(rows), rows[0]["id"], rows[0]["url"], rows[0]["at"]), (100, ids[0], f"https://x/hf_{ids[0]}.mp4", 1794840000.5))
        rows, end = k.page(nxt)
        self.assertEqual((len(rows), rows[0]["id"], end), (50, ids[100], None))
        self.assertEqual({x for x in f.log if x.startswith("tools")}, {"tools/call:show_generations"})
        f.mode.add("gone")                                                                      # 연결 번호가 만료되면 다시 잇는다
        self.assertEqual(len(k.page(2e9)[0]), 100)
        f.ok.clear()                                                                            # 짧은 표가 끊기면 저절로 새로 받는다
        self.assertEqual(len(k.page(2e9)[0]), 100)
        self.assertIn("token:refresh_token", f.log)
        f.mode.add("json")
        r = k.page(2e9)[0][0]
        self.assertEqual((r["url"], r["small"], r["dur"]), (f"https://x/hf_{ids[0]}.mp4", f"https://x/hf_{ids[0]}_min.mp4", 5.0))
        secret = json.loads(k.box.get())["r"]
        self.assertFalse(any(x in " ".join(self.said) for x in (secret, k.token)))               # 기록에 로그인 표를 남기지 않는다
        k.logout()
        self.assertEqual((k.on(), f.refresh, f.log[-1]), (False, set(), "revoke"))

    def test_refused(self):
        from nfcedit import hfcli
        k, f, _ = self.link(1)
        f.mode.add("refuse")
        with self.assertRaises(hfcli.HfError) as e:
            k.login(self.go)
        self.assertEqual(e.exception.code, "refused")
        f.mode = {"deny"}
        with self.assertRaises(hfcli.HfError):
            k.login(self.go)
        self.assertFalse(k.on())
        f.mode = set()
        k.login(self.go)
        f.refresh.clear()
        f.ok.clear()
        with self.assertRaises(hfcli.HfError) as e:                                              # 다른 곳에서 로그인이 풀림
            k.page(2e9)
        self.assertEqual((e.exception.code, k.on()), ("login", False))

    def test_wrong_state(self):
        """다른 곳에서 꾸며 낸 되돌림은 받지 않는다."""
        import threading
        import urllib.error
        import urllib.request
        from nfcedit import hfcli
        k, _f, _ = self.link(1)

        def bad(url):
            def hit():
                try:
                    urllib.request.urlopen("http://127.0.0.1:53682/callback?code=x&state=y").read()
                except urllib.error.HTTPError:
                    pass
                k.stop()
            threading.Thread(target=hit, daemon=True).start()
        with self.assertRaises(hfcli.HfError) as e:
            k.login(bad)
        self.assertEqual((e.exception.code, k.on()), ("stop", False))


class Refs(unittest.TestCase):
    """중간본 60-2: 원래 레퍼런스 · 교체 · 빼기 · 번호 맞추기 · 무엇을 고칠지."""
    P = """SPATIAL LAYOUT
<<<video_1>>> — the camera and the plan only.
The green figure in <<<video_1>>> is Kim from <<<video_2>>> ; yellow.
<<<video_2>>> — Kim from cap to boots: his build.
<<<image_1>>> — Kim's face only: unchanged, as in <<<video_2>>> .
<<<image_2>>> — the dagger, 100% as in this image.
<<<image_3>>> — the place, 100% as in this image.

SHOT 1 (0–5s)
Kim <<<video_2>>> holds the dagger <<<image_2>>> in <<<image_3>>> . He walks."""

    def desk(self, prompt=None, **kw):
        from types import SimpleNamespace
        dk = Exact.desk(self, **kw)
        dk.o.update(kind="redo", before="shot", after="shot", prompt="", adds=[], noframe=[], now={"path": "a", "a": 0, "b": 5, "sig": "s"}, prev=None, next=None, off=[], must="", why={}, back=None, form="", found=None)
        dk.o.update(kw)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        dk._dir, dk._store, dk.view, dk._sync = (lambda: d), (lambda: None), (lambda: {}), (lambda: True)
        dk.api._ed = SimpleNamespace(timeline=SimpleNamespace(fps=24))
        dk.dir = d
        if prompt is not None:
            dk.set({"prompt": prompt})
        return dk

    def png(self, dk, name):
        import cv2
        import numpy as np
        p = os.path.join(dk.dir, name)
        cv2.imencode(".png", np.full((90, 160, 3), 120, np.uint8))[1].tofile(p)
        return p

    def test_slots(self):
        from nfcedit import regenrefs as r
        s = r.slots(self.P)
        self.assertEqual([x["token"] for x in s], ["@이미지 1", "@이미지 2", "@이미지 3", "@동영상 1", "@동영상 2"])
        self.assertEqual((r.label(s[0]), r.label(s[1])), ("Kim's face", "the dagger"))
        self.assertEqual(r.slots("no refs"), [])
        mine = r.slots("REFERENCES\n@동영상 1 — the shot to extend. This take extends @동영상 1 forward.\n@이미지 1 — the last frame. At 5 seconds x\n@이미지 2 — the face")
        self.assertEqual([x["frame"] for x in mine], ["nextfirst", "", "prev"])              # NFC가 넣었던 시작·끝 화면은 사용자의 레퍼런스가 아니다

    def test_base_same(self):
        """그대로 쓰면 원래 글과 한 글자도 다르지 않다."""
        from nfcedit import regen, regenrefs as r
        dk = self.desk(self.P)
        self.assertEqual(r.edit_base(dk.o), regen.web(self.P))
        self.assertEqual((dk.o["noframe"], r.editing(dk.o)), (["first"], True))             # 지금 컷의 첫 화면은 저절로 넣지 않는다
        self.assertEqual([x["token"] for x in regen.items(dk.o)], ["@이미지 1", "@이미지 2", "@이미지 3", "@동영상 1", "@동영상 2"])

    def test_off_on(self):
        from nfcedit import regen, regenrefs as r
        dk = self.desk(self.P)
        dk.same()
        t = dk.o["text"]
        dk.toggle("oi2", False)
        self.assertNotIn("100% as in this image.\n@이미지 3", dk.o["text"])
        self.assertIn("holds the dagger [뺀 레퍼런스: 원래 이미지 2 · the dagger] in @이미지 2 .", dk.o["text"])      # 눈밭이 이미지 2로 당겨진다
        bad = [c for c in regen.check(dk.o["text"], dk.o) if c.get("gone")]
        self.assertEqual(len(bad), 1)
        self.assertEqual(r.changes(dk.o), ["- 뺀 레퍼런스: 원래 이미지 2 · the dagger"])
        dk.toggle("oi2", True)
        self.assertEqual(dk.o["text"], t)                                                    # 다시 넣으면 처음과 같다
        for k in ("oi1", "ov1", "oi3"):
            dk.toggle(k, False)
        for k in ("oi3", "oi1", "ov1"):
            dk.toggle(k, True)
        self.assertEqual(dk.o["text"].count("[뺀"), 0)
        self.assertEqual({x for x in re.findall(r"@\S+ \d", dk.o["text"])}, {x["token"] for x in regen.items(dk.o)})

    def test_replace_add(self):
        from nfcedit import regen, regenrefs as r
        dk = self.desk(self.P)
        a, b = self.png(dk, "face.png"), self.png(dk, "새 얼굴.png")
        self.assertTrue(all(x.get("empty") for x in regen.items(dk.o)))
        self.assertTrue(any("비어 있는" in c["t"] for c in regen.check(regen.web(self.P), dk.o)))
        dk.replace("oi1", a)
        self.assertEqual((r.changes(dk.o), dk._ref_memo()[list(dk._ref_memo())[0]]), ([], {"이미지 1": a}))      # 빈 자리를 채운 것은 바꾼 것이 아니다
        dk.same()
        t = dk.o["text"]
        dk.replace("oi1", b)
        self.assertEqual((dk.o["text"], r.changes(dk.o)), (t, ["- 파일을 바꾼 레퍼런스: @이미지 1 (원래 이미지 1 · Kim's face)"]))
        self.assertEqual([dk._shown(x) for x in dk.o["adds"]], [True, False, False, False, False])                # 바꾼 것만 AI에게 보인다
        with self.assertRaises(ValueError):
            dk.replace("ov1", a)
        dk.attach("prop", self.png(dk, "hat.png"))
        self.assertIn("@이미지 4 — the object only", dk.o["text"])
        self.assertEqual(self.desk.__self__ and [x["token"] for x in regen.items(dk.o)][-1], "@이미지 4")
        two = self.desk(None)
        two._ref_memo = dk._ref_memo
        two.set({"prompt": self.P})
        self.assertEqual(two.o["adds"][0]["path"], a)                                        # 같은 프롬프트의 다른 컷에서도 기억한 파일

    def test_saved(self):
        """Higgsfield에 저장한 요소(<<<번호>>>)를 부르는 글: 글자 그대로 두고, 바꿀 것만 고치는 쪽으로 간다."""
        from nfcedit import regen, regenrefs as r
        t = "SHOT 1 (0–5s)\nKim <<<0a1b2c3d-1111-4111-8111-0123456789ab>>> walks."
        dk = self.desk(t)
        self.assertEqual((r.editing(dk.o), regen.items(dk.o), r.edit_base(dk.o)), (True, [], t))
        self.assertFalse(r.editing(self.desk("He walks.").o))

    def test_base_template(self):
        """기본 틀로 채워도 원래 레퍼런스는 이번 번호로 부르고, 설명 줄이 두 번 나오지 않는다."""
        from nfcedit import regen
        dk = self.desk(None, before="cont")
        dk.set({"prompt": self.P})
        dk._put = lambda t, how, *a: dk.o.update(text=t) or {}
        dk._refs = dk.checks = lambda *a: []
        dk.base()
        t = dk.o["text"]
        self.assertEqual((regen.leftovers(t), t.count("— Kim from cap to boots")), ([], 1))
        self.assertIn("Kim @동영상 3 holds the dagger @이미지 2 in @이미지 3", t)
        self.assertEqual([c["t"][:12] for c in regen.check(t, dk.o) if c["lv"] == "bad"], ["파일이 비어 있는 레퍼"])

    def hunt(self, found, res, on=False):
        """seek를 끝까지 돌린다 → (dk, find에 준 past들)."""
        from unittest import mock
        from nfcedit import hfcli, hffind
        dk = self.desk(None)
        dk.o["key"] = "k"
        dk._whole, dk.api._notify, dk.api._log = (lambda s: 5.0), (lambda e: None), mock.Mock()
        with open(dk._found_p(), "w", encoding="utf-8") as f:
            json.dump(found, f)
        given, out = [], iter(res)

        def find(*a):
            given.append(a[-1])
            r = next(out)
            if isinstance(r, Exception):
                raise r
            return r
        dk.link = mock.Mock(on=lambda: dk.on_)
        dk.link.login.side_effect = lambda: setattr(dk, "on_", True)
        dk.on_ = on
        for p in (mock.patch.object(hfcli, "find", lambda: ["x"]), mock.patch.object(hffind, "find", find), mock.patch.object(dk, "_bring", lambda o, m: dk.__dict__.setdefault("got", []).append(m))):
            p.start()
            self.addCleanup(p.stop)
        return dk, given

    def wait(self, dk):
        for _ in range(200):
            _time.sleep(.01)
            if not dk.seeking:
                _time.sleep(.03)
                if not dk.seeking:
                    return

    def test_old_found(self):
        """60-1에서 찾아 둔 컷: 레퍼런스를 다시 묻고, 묻지 못해도 전에 찾은 프롬프트는 남는다."""
        from nfcedit import hfcli
        m = {"image": [{"url": "u", "id": ""}], "video": [], "audio": []}
        old = {"s": {"prompt": self.P, "model": "m", "at": "", "by": "look", "t": 1}}
        dk, given = self.hunt(old, [{"prompt": self.P, "model": "m", "at": "", "by": "id", "medias": m}])
        dk.seek()
        self.wait(dk)
        self.assertEqual((len(given), dk.got, dk.o["found"]["st"], dk._finds()["s"]["medias"]), (1, [m], "hit", m))
        for r in ({"miss": 100, "stopped": False, "deep": False}, hfcli.HfError("net", "net")):
            dk, given = self.hunt(old, [r])
            dk.seek()
            self.wait(dk)
            self.assertEqual((len(given), dk.o["found"]["st"], bool(dk.o["prompt"])), (1, "hit", True))
            self.assertEqual(dk._finds()["s"]["prompt"], self.P)

    def test_dig(self):
        """최근 것에 없음 → 로그인 → 이어서 전체 기록에서 찾음."""
        hit = {"prompt": self.P, "model": "m", "at": "", "by": "bytes", "medias": {}}
        dk, given = self.hunt({}, [{"miss": 100, "stopped": False, "deep": False}, hit])
        dk.seek()
        self.wait(dk)
        self.assertEqual((dk.o["found"]["miss"], dk.o["found"]["deep"], given), (100, False, [None]))
        dk.dig()
        self.wait(dk)
        self.wait(dk)
        self.assertEqual((dk.o["found"]["st"], dk.link.login.call_count, callable(given[1])), ("hit", 1, True))

    def test_dig_fails(self):
        from nfcedit import hfcli
        dk, given = self.hunt({}, [])
        dk.link.login.side_effect = hfcli.HfError("받아 주지 않았습니다", "refused")
        dk.dig()
        self.wait(dk)
        self.assertEqual((dk.o["found"]["st"], dk.o["found"]["why"], given), ("miss", "받아 주지 않았습니다", []))

    def test_renew(self):
        """60-1까지 쓴 컷: 레퍼런스를 불러와 새로 쓰고, 쓰던 글은 '이전 글로'에 남는다."""
        from unittest import mock
        dk = self.desk(None)
        dk.o.update(prompt=self.P, text="OLD TEXT with @이미지 1")
        self.assertTrue(dk.older(dk.o))
        with mock.patch.object(dk, "_basis", lambda o: {}), mock.patch.object(dk, "seek", lambda: None):
            dk.renew()
        self.assertEqual((dk.o["text"], len(dk.o["adds"]), dk.older(dk.o)), ("", 5, False))
        self.assertIn("OLD TEXT", dk.o["back"]["text"])

    def test_line_edit(self):
        """설명 줄을 조금 고치면 넣은 파일이 남고, 다른 프롬프트를 붙여 넣으면 비운다."""
        dk = self.desk(self.P)
        a = self.png(dk, "face.png")
        dk.replace("oi1", a)
        dk.set({"prompt": self.P.replace("Kim's face only: unchanged", "Kim's face only: not changed")})
        self.assertEqual((dk.o["adds"][0]["path"], dk.o["adds"][0]["orig"]["line"][:28]), (a, "Kim's face only: not changed"))
        dk.set({"prompt": "@이미지 1 — a wooden boat on the lake, 100% as in this image.\nIt drifts."})
        self.assertEqual([x["path"] for x in dk.o["adds"]], [""])

    def test_frames(self):
        """시작·끝 화면도 뺄 수 있고, 앞 컷 영상은 맨 앞 번호를 차지한다."""
        from nfcedit import regen
        dk = self.desk(None, before="cont", after="cont")
        dk.set({"prompt": self.P})
        dk.same()
        self.assertEqual([(x["id"], x["token"]) for x in regen.items(dk.o)][:1] + [(x["id"], x["token"]) for x in regen.items(dk.o)][-1:], [("prev", "@동영상 1"), ("nextfirst", "@이미지 4")])
        self.assertIn("The green figure in @동영상 2 is Kim from @동영상 3", dk.o["text"])
        dk.toggle("prev", False)
        self.assertEqual(regen.method(dk.o), "ref")
        self.assertNotIn("first", [x["id"] for x in regen.items(dk.o)])
        self.assertIn("The green figure in @동영상 1 is Kim from @동영상 2", dk.o["text"])
        self.assertEqual([x["id"] for x in regen.items(dk.o, True) if x["off"]], ["prev"])
        dk.toggle("nextfirst", False)
        self.assertEqual(dk.o["text"], regen.web(self.P))
        dk.o["kind"] = "link"
        with self.assertRaises(ValueError):
            dk.toggle("prev", False)

    def test_idle(self):
        dk = self.desk(self.P)
        self.assertTrue(dk.idle(dk.o))
        for kw in ({"action": "고개를 돌린다"}, {"why": {"codes": ["act"]}}, {"why": {"note": "손"}}):
            self.assertFalse(dk.idle(dict(dk.o, **kw)))
        dk.toggle("oi2", False)
        self.assertFalse(dk.idle(dk.o))
        self.assertFalse(dk.idle(dict(dk.o, kind="link", adds=[])))

    def test_edit(self):
        """원래 글에서 바꿀 것만: 나머지 줄은 그대로, 뺀 표시가 남으면 한 번 더 고친다."""
        from unittest import mock
        from nfcedit import regenrefs as r
        dk = self.desk(self.P, action="그가 멈춘다")
        dk.toggle("oi2", False)
        base = r.edit_base(dk.o)
        good = re.sub(r" the dagger \[[^\]]+\]", " nothing", base).replace("He walks.", "He stops.")
        rs = iter([json.dumps({"prompt": base.replace("He walks.", "He stops."), "about": "멈춤", "ask": []}), json.dumps({"prompt": good, "about": "멈춤", "ask": []})])
        ask = mock.Mock(side_effect=lambda *a, **k: [{"text": next(rs), "usd": .05, "who": "claude"}])
        st = {"pick": [], "mine": []}
        with mock.patch.multiple(dk, ai_info=lambda: {"on": True}, parts=lambda: ["b"], _ask=ask, _say=lambda t: None, _study=lambda o: (st, 0), _extra=lambda o, s: [], _basis=lambda o: {}):
            dk.ai()
        self.assertEqual((dk.o["text"], ask.call_count, dk.o["form"]), (good, 2, "orig"))
        self.assertEqual((len(dk.o["mend"]["was"]), len(dk.o["mend"]["new"])), (1, 1))
        sent = "\n".join(x for x in ask.call_args_list[0].args[0] if isinstance(x, str))
        self.assertTrue("그가 멈춘다" in sent and "- 뺀 레퍼런스: 원래 이미지 2" in sent and "바꿀 것만 고치는" in sent)


class Mine(unittest.TestCase):
    """중간본 60-1: 생성 기록에서 프롬프트 찾기 · 성공한 내 프롬프트 먼저."""
    J = "984ed022-81f9-4c61-aa11-b2cb580ad64e"
    K = "46b0909a-127d-41d5-91e0-e228d39fb497"

    def job(self, i, prompt="He walks across the snow.", **kw):
        return {"id": i, "status": "completed", "result_url": f"https://x/{i}.mp4", "created_at": "2026-12-31T05:26:47Z", "display_name": "Seedance 2.5", "params": {"prompt": prompt, "duration": 5}, **kw}

    def find(self, name, runs, sizes=None, **kw):
        from unittest import mock
        from nfcedit import hffind
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, name)
        with open(p, "wb") as f:
            f.write(b"x" * 77)
        calls = []

        def run(a, *_):
            calls.append(a[1] + (":" + a[2] if a[1] == "get" else ":" + a[a.index("--size") + 1]))
            r = runs(a)
            if isinstance(r, Exception):
                raise r
            return json.dumps(r)
        with mock.patch.object(hffind.hfcli, "run", run), mock.patch.object(hffind, "size_of", lambda u: (sizes or {}).get(u.split("/")[-1][:-4], 1)):
            return hffind.find(p, 5.0, **kw), calls

    def test_by_name(self):
        got, calls = self.find(f"hf_20261231_142647_{self.J}.mp4", lambda a: self.job(self.J, "Full <<<image_1>>> text"))
        self.assertEqual((got["prompt"], got["by"], got["model"], calls), ("Full <<<image_1>>> text", "id", "Seedance 2.5", ["get:" + self.J]))      # 목록을 부르지 않는다

    def test_by_bytes(self):
        """이름을 바꾼 파일: 크기가 1바이트까지 같은 기록. 목록의 잘린 글이 아니라 전문을 쓴다."""
        from nfcedit import hfcli
        full = self.job(self.K, "He walks across the snow and stops at the gate.")
        cut = self.job(self.K, "He walks")
        cut["params"]["prompt_truncated"] = True
        got, calls = self.find("scene10 컷2.mp4", lambda a: full if a[1] == "get" else [self.job(self.J), cut], {self.K: 77})
        self.assertEqual((got["prompt"], got["by"], calls), (full["params"]["prompt"], "bytes", ["list:100", "get:" + self.K]))
        got, _ = self.find("a.mp4", lambda a: hfcli.HfError("x") if a[1] == "get" else [cut], {self.K: 77})
        self.assertNotIn("prompt", got)                                                  # 전문을 받지 못하면 잘린 글을 넣지 않는다

    def many(self, n, at=-1, limit=10 ** 6):
        """기록이 n개, 그 가운데 at번째가 찾는 것. limit: 한 번에 주는 최대."""
        rows = [self.job(f"{k:08x}-1111-4111-8111-111111111111") for k in range(n)]
        if at >= 0:
            rows[at] = self.job(self.K)
        return lambda a: self.job(self.K) if a[1] == "get" else rows[:min(limit, int(a[a.index("--size") + 1]))]

    def test_past(self):
        """최근 100개에 없으면 공식 연결로: 파일의 날짜부터 거슬러 올라가고, 그다음 그 뒤에 만든 것."""
        seen = []

        def past(rows):
            def page(at):
                seen.append(at)
                left = sorted((dict(r) for r in rows if r["at"] < at), key=lambda r: -r["at"])
                return left[:100], left[99]["at"] if len(left) > 100 else None
            return page
        row = lambda i, at: {"id": i, "url": f"https://x/{i}.mp4", "small": "", "prompt": "", "cut": False, "at": at, "dur": 0.0, "model": "s"}      # noqa: E731
        now = _time.time()
        rows = [row(f"{k:08x}-2222-4222-8222-222222222222", now - 9e5 - k * 1000) for k in range(250)]
        rows[230]["id"], rows[230]["url"] = self.K, f"https://x/{self.K}.mp4"
        got, calls = self.find("a.mp4", self.many(450), {self.K: 77}, past=past(rows))
        self.assertEqual((got["by"], calls, len(seen)), ("bytes", ["list:100", "get:" + self.K], 3))
        self.assertLess(abs(seen[0] - now), 90000)
        told = []
        got, _ = self.find("a.mp4", self.many(450), past=past(rows), tell=lambda n, of=0: told.append((n, of)))
        self.assertEqual((got["miss"], got["deep"], [x for x in told if x[1]]), (350, True, [(0, 50), (40, 50)]))      # 먼 쪽은 크기부터 끝까지, 화면은 그다음
        got, calls = self.find("a.mp4", self.many(450))
        self.assertEqual((got["miss"], got["deep"], calls), (100, False, ["list:100"]))
        got, calls = self.find("a.mp4", self.many(450), stop=lambda: True, past=past(rows))
        self.assertEqual((calls, got["stopped"], got["deep"]), ([], True, False))

    def test_upscaled(self):
        """업스케일한 기록에는 프롬프트가 없다 → 재료로 쓴 영상의 작업을 연다."""
        up = dict(self.job(self.J, ""), params={"duration": 5, "input_video": {"url": f"https://x/hf_20261116_145142_{self.K}.mp4"}})
        got, calls = self.find("a.mp4", lambda a: {self.J: up, self.K: self.job(self.K, "He waits.")}[a[2]] if a[1] == "get" else [up], {self.J: 77})
        self.assertEqual((got["prompt"], calls), ("He waits.", ["list:100", "get:" + self.J, "get:" + self.K]))

    def test_store(self):
        """쌓아 둔 기록: 한도 밖으로 밀려난 것도 찾는다."""
        from nfcedit import hffind
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "x", "history.json")
        self.find("a.mp4", self.many(60, 50), store=hffind.Store(p))                       # 그때는 찾던 것이 아니었다
        self.assertEqual(len(hffind.Store(p).d), 60)
        got, calls = self.find("a.mp4", self.many(300, limit=100), {self.K: 77}, store=hffind.Store(p))
        self.assertEqual(got["miss"], 101)                                                 # 새 100개 + 밀려난 것. 크기를 이미 물어 둔 것은 그 값을 쓴다
        st = hffind.Store(p)
        st.d[self.K]["n"] = 77
        st.save()
        got, _ = self.find("a.mp4", self.many(300, limit=100), store=hffind.Store(p))
        self.assertEqual(got["by"], "bytes")

    def test_miss(self):
        from nfcedit import hfcli
        got, calls = self.find("a.mp4", lambda a: hfcli.HfError("size too big") if "100" in a else {"items": [self.job(self.J)]})
        self.assertEqual((got, calls), ({"miss": 1, "stopped": False, "deep": False}, ["list:100", "list:50"]))
        with self.assertRaises(hfcli.HfError):
            self.find("a.mp4", lambda a: hfcli.HfError("로그인", "login"))
        got, _ = self.find(f"hf_{self.J}.mp4", lambda a: hfcli.HfError("job not found") if a[1] == "get" else [])      # 다른 계정의 기록
        self.assertEqual(got["miss"], 0)

    def test_look(self):
        """누르지 않아도 화면까지 견준다. 업스케일한 기록에 프롬프트가 없으면 화면이 같은 원래 기록의 것."""
        from unittest import mock
        import numpy as np
        from nfcedit import hffind
        r = np.random.RandomState(1)
        a, b = r.rand(99) * 200, r.rand(99) * 200
        eye = lambda src, t: b if self.J in src else a * 1.1 + 5 if "http" in src else a                # noqa: E731
        up = self.job("11111111-2222-4333-8444-555555555555", "")
        with mock.patch.object(hffind, "_eye", eye):
            run = lambda x: (up if x[2] == up["id"] else self.job(self.K)) if x[1] == "get" else [up, self.job(self.J), self.job(self.K)]      # noqa: E731
            got, _ = self.find("a.mp4", run)
            self.assertEqual((got["by"], got["prompt"]), ("look", "He walks across the snow."))
            self.assertEqual(self.find("a.mp4", lambda x: [self.job(self.J)])[0]["miss"], 1)
        self.assertEqual(hffind.alike([a, None], [a, a])[1], 0.0)
        black = np.zeros(99)
        self.assertGreater(hffind.alike([black, a, a, a], [black, a, a, a])[0], .99)          # 검은 화면은 견주지 않는다
        late = [a] * 11 + [b]
        self.assertLess(hffind.alike([a] * 12, late)[1], .9)                                # 끝에서만 달라지는 것도 가려낸다

    def test_medias(self):
        """기록에 쓴 첨부를 여러 모양에서 읽는다."""
        from nfcedit import hffind
        u = lambda n, e="png": f"https://x/{n}.{e}"                                        # noqa: E731
        a = {"params": {"medias": [{"type": "image", "url": u(1)}, {"type": "video", "data": {"id": self.J, "url": u(2, "mp4"), "thumbnail_url": u("t")}}, {"role": "image", "value": self.K}], "prompt": u(9), "generate_audio": True}}
        self.assertEqual(hffind.medias(a), {"image": [{"url": u(1), "id": ""}, {"url": "", "id": self.K}], "video": [{"url": u(2, "mp4"), "id": self.J}], "audio": []})
        b = {"params": {"image_references": [u(1), {"image_url": u(3)}], "video_references": [u(2, "mp4")], "audio_references": []}}
        self.assertEqual([len(v) for v in hffind.medias(b).values()], [2, 1, 0])
        self.assertEqual(hffind.medias({}), {"image": [], "video": [], "audio": []})
        self.assertIn("medias[type·url]", hffind.shape(a))

    def rows(self):
        p = "SEEDANCE 2.5 · 480p\n\nREFERENCES\n@이미지 1 — the man.\n\nTHE SHOT\n"
        return [{"id": "r1", "kind": "redo", "model": "Seedance 2.5", "sec": 5, "action": "주먹을 내린다", "prompt": p + "He lowers his right hand slowly behind the lectern, camera locked, until the hand is gone."},
                {"id": "r2", "kind": "redo", "model": "Seedance 2.5", "sec": 5, "action": "", "prompt": p + "Snow falls over the empty valley while the drone rises above the frozen river and trees."},
                {"id": "r3", "kind": "redo", "model": "Kling 4.0", "sec": 5, "action": "", "prompt": p + "He lowers his right hand slowly behind the lectern, camera locked, until the hand is gone."}]

    def test_near(self):
        from nfcedit import regenmine as m
        t = "He lowers his left hand behind the lectern slowly while the camera stays locked"
        got = m.near(self.rows(), t, "Seedance 2.5")
        self.assertEqual([r["id"] for _s, r in got], ["r1", "r2"])                          # 다른 모델은 뺀다
        self.assertEqual([r["id"] for r in m.auto(got)], ["r1"])
        self.assertEqual([r["id"] for _s, r in m.near(self.rows(), t, "Seedance 2.5", "r1")], ["r2"])                 # 지금 다시 만드는 그 컷
        self.assertEqual([r["id"] for _s, r in m.near(self.rows(), t, "Seedance 2.5", "", self.rows()[0]["prompt"])], ["r2"])
        k = m.mark(m.auto(got))
        s = m.sheet(k, self.rows())
        self.assertTrue(k[0]["id"] == "내 1" and "lowers his right hand" in s and "the man." not in s)                 # 첨부 설명은 보내지 않는다
        self.assertEqual(m.sheet([{"id": "내 1", "root": "없음"}], self.rows()), "")

    def test_plan(self):
        from nfcedit import regenplan
        self.assertIn("성공한 내 컷\n1. [", regenplan.ask_plan("b", {}, mine="1. [한 컷"))
        self.assertEqual(regenplan.read_plan(json.dumps({"mine": [2, 2, 1, 3]}))["mine"], [1, 0])
        self.assertEqual(regenplan.read_plan("{}")["mine"], [])

    def test_fill(self):
        """찾은 글은 빈 칸에만 넣는다."""
        from nfcedit.regendesk import OrderDesk
        dk = OrderDesk.__new__(OrderDesk)
        dk._ref_memo = lambda: {}
        o = {"prompt": "", "found": None, "adds": [], "kind": "redo", "before": "shot", "noframe": []}
        dk._fill(o, {"prompt": "Use <<<video_1>>> and <<<image_2>>>.", "at": "2026", "model": "S", "by": "bytes"})
        self.assertEqual((o["prompt"], o["found"]["st"], o["found"]["by"]), ("Use @동영상 1 and @이미지 2.", "hit", "파일 크기가 똑같은 기록"))
        o = {"prompt": "직접 적은 글", "found": None}
        dk._fill(o, {"prompt": "x", "by": "id"})
        self.assertEqual((o["prompt"], o["found"]), ("직접 적은 글", None))


class Why(unittest.TestCase):
    """중간본 60: 선택 바꾸기 · 이유와 견주기 · 그 부분만 고치기 · 교훈 후보."""
    SRC = "REFERENCES\n@이미지 1 — x\n\nTHE SHOT\nHe lowers his hand.\nThe camera is still.\n\nSTYLE\nNo music, no music effects, only SFX."

    def ans(self, **kw):
        return json.dumps({"marks": [{"text": "He lowers his hand.", "got": "no", "why": "손이 멈춰 있습니다."}, {"text": "The camera is still.", "got": "ok", "why": ""}, {"text": "He flies.", "got": "no", "why": "지어낸 문장"}],
                           "cause": "prompt", "say": "때가 없습니다.", "fixes": [{"text": "He lowers his hand.", "how": "2초에 사라진다고 쓴다"}, {"text": "He flies.", "how": "x"}],
                           "lesson": {"word": "lowers his hand", "what": "손이 중간에서 멈춤", "how": "몇 초에 사라지는지로 쓰기"}, "same": 0, **kw})

    def test_read(self):
        from nfcedit import regenwhy as w
        j = w.read(self.ans(), self.SRC)
        self.assertEqual(([m["got"] for m in j["marks"]], len(j["fixes"]), j["same"]), (["no", "ok"], 1, 0))      # 프롬프트에 없는 문장은 버린다
        self.assertIsNone(w.read(self.ans(cause="luck"), self.SRC)["lesson"])
        self.assertEqual(w.read(self.ans(fixes=[]), self.SRC)["cause"], "luck")                                       # 고칠 곳을 대지 못하면 글 탓이 아니다
        self.assertEqual((w.read(self.ans(same=3), self.SRC, 2)["same"], w.read(self.ans(same=2), self.SRC, 2)["same"]), (0, 2))
        self.assertIn("(바꾸지 않는다)\n- The camera is still.", w.fix_text(j))
        self.assertEqual((w.codes(["zz", "cam", "act"]), w.told([], " ")), (["act", "cam"], ""))

    def drafts(self):
        import logging
        from nfcedit import lessondraft, lessons
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        ls = lessons.Lessons(lambda: [d], logging.getLogger("x"))
        return lessondraft.Drafts(os.path.join(d, "a", "초안.json"), ls, logging.getLogger("x")), ls, d

    def test_drafts(self):
        d, ls, _ = self.drafts()
        one = {"word": "lowers his hand", "what": "손이 중간에서 멈춤", "how": "몇 초에"}
        i = d.note(one, "t1", "scene1 컷1")
        self.assertEqual((d.note(one, "t1", "scene1 컷1"), d.cands()), (i, []))                          # 같은 영상을 두 번 견주어도 한 번
        self.assertEqual(d.note({"word": "x", "what": "전혀 다른 말로 적은 같은 일", "how": ""}, "t2", "scene2 컷4", same=i), i)
        self.assertEqual([len(x["takes"]) for x in d.cands()], [2])
        d.worked(i)
        d.take(i, how="2초에 사라진다고 쓰기")
        r = ls.rows()[0]
        self.assertEqual((r["word"], r["how"], r["src"], d.cands()), ("lowers his hand", "2초에 사라진다고 쓰기", "scene1 컷1, scene2 컷4 · 2번, 고친 뒤 성공 1번", []))
        d.note(one, "t3", "", same=i)
        self.assertEqual(d.doubts(), {})
        d.note(one, "t4", "", same=i)
        self.assertEqual((d.doubts(), d.cands()), ({r["key"]: 2}, []))                                     # 승인한 뒤에도 되풀이되면 알린다
        j = d.note({"word": "carousel", "what": "회전목마가 나옴", "how": "빼기"}, "t5", "")
        d.note({"word": "carousel", "what": "회전목마가 나옴", "how": "빼기"}, "t6", "")
        d.drop(j)
        d.note({"word": "carousel", "what": "회전목마가 나옴", "how": "빼기"}, "t7", "")
        self.assertEqual(d.cands(), [])                                                                 # 버린 것은 다시 묻지 않는다
        d.note({"word": "zz", "what": "아직 고르지 않은 일", "how": ""}, "t8", "")
        d.clear()
        self.assertEqual(sorted(x["st"] for x in d.rows()), ["done", "no"])

    def test_bring(self):
        d, ls, tmp = self.drafts()
        t = "\n\n".join(["[가-1] 줌이 어색함 (추정)\n- 구분: 작성\n- 증상: 빠른 줌이 어색함\n- 원인: \"push in\"\n- 고친 방식: 렌즈를 고정하고 다가감\n- 모델: Seedance 2.5\n- 확인: 확인됨",
                           "[가-2] 새 양식\n- 구분: 작성\n- 실패한 지시: \"dark gloves\"\n- 실패 결과: 장갑이 남색\n- 바꾼 지시: 색 단어를 뺌\n- 바뀐 결과: 성공",
                           "[가-3] 해결 못 함\n- 구분: 작성\n- 실패 결과: 고개가 더 돎\n- 바꾼 지시: 각도를 적음\n- 바뀐 결과: 여전히 실패", "[가-4] 이미 있음\n- 구분: 작성\n- 실패한 지시: \"carousel\"\n- 실패 결과: 회전목마\n- 바꾼 지시: 뺌\n- 바뀐 결과: 성공",
                           "[나-1] 진행\n- 구분: 진행\n- 내용: 하나씩", "[나-2] 그림\n- 구분: 작성\n- 증상: 손\n- 고친 방식: 뺌\n- 모델: Nano Banana 2"])
        p = os.path.join(tmp, "교훈_모음.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write(t)
        self.assertEqual(d.bring(p, ["Carousel"]), (2, 4))
        self.assertEqual([(x["word"], x["cuts"]) for x in d.cands()], [("줌이 어색함", ["교훈_모음 가-1"]), ("새 양식", ["교훈_모음 가-2"])])
        self.assertEqual(ls.rows(), [])                                                                 # 승인하기 전에는 쓰지 않는다
        d.drop(d.cands()[0]["id"])
        self.assertEqual((d.bring(p, ["carousel"])[0], len(d.cands())), (0, 1))                        # 다시 가져와도 겹치지 않는다
        self.assertEqual(d.known(), [])

    def test_only_related(self):
        _, ls, _ = self.drafts()
        a = ls.add("입 모양", "대사가 없는데 말함")
        b = ls.add("얼음판 물기둥", "물이 솟구침")
        c = ls.add("push in", "거리가 넘침")
        self.assertEqual([r["key"] for r in ls.pick("The camera will push in")], [c])
        self.assertEqual([r["key"] for r in ls.pick("The camera will push in", [b], [a, b, c])], [b])    # AI가 골랐으면 그것만
        self.assertEqual([r["key"] for r in ls.pick("push in", [b], [a, b])], [b, c])                    # AI에게 보여 준 뒤에 더한 것은 낱말로
        self.assertEqual(ls.sheet("조용한 방"), "")

    def desk(self, **kw):
        from types import SimpleNamespace
        d, ls, tmp = self.drafts()
        dk = Exact.desk(self, **kw)
        dk.api._dict = SimpleNamespace(drafts=d, lessons=ls, why=lambda: "끔", cfg=lambda: {"on": False}, words=lambda t: [])
        clip = os.path.join(tmp, "a.mp4")
        open(clip, "w").close()
        row = {"id": "t1", "root": "r", "n": 1, "st": "done", "path": clip, "sec": 4, "label": "scene1 컷1", "trace": {"prompt": self.SRC}}
        dk.api._takes = SimpleNamespace(row=lambda t: row, _save=lambda: None)
        return dk, row

    def test_mend(self):
        from unittest import mock
        dk, row = self.desk(text="지금 글")
        new = self.SRC.replace("He lowers his hand.", "By 2.0 s his hand is gone.")
        rs = iter([self.ans(), json.dumps({"prompt": new, "about": "때를 적음", "ask": []})] + [self.ans(cause="luck")])
        ask = mock.Mock(side_effect=lambda *a, **k: [{"text": next(rs), "usd": .05, "who": "claude"}])
        with mock.patch.multiple(dk, ai_info=lambda: {"on": True}, parts=lambda: ["b"], _ask=ask, _clip_shots=lambda *a: [], _store=lambda: None, view=lambda: {}, _sync=lambda: True, _basis=lambda o: {}, _finish=lambda g: g, note_try=lambda r, st: None, _say=lambda t: None):
            with self.assertRaises(ValueError):
                dk.mend("t1", [], " ")
            got = dk.mend("t1", ["act"])
            self.assertEqual((dk.o["text"], got["lines"], got["usd"]), (new, 1, .1))
            self.assertEqual((dk.o["mend"]["was"], dk.o["mend"]["new"], dk.o["back"]["text"]), (["He lowers his hand."], ["By 2.0 s his hand is gone."], "지금 글"))
            self.assertEqual((row["why_not"]["codes"], len(dk.api._dict.drafts.rows()), bool(dk.o["mend"]["draft"])), (["act"], 1, True))
            row.pop("judge")
            got = dk.mend("t1", ["act"])                                                                  # 글이 문제가 아니면 고치지 않는다
            self.assertEqual((got["lines"], got["found"]["cause"], dk.o["text"], ask.call_count), (0, "luck", new, 3))

    def test_judge_now(self):
        from unittest import mock
        dk, _ = self.desk(prompt=self.SRC, now={"path": "a", "a": 0, "b": 4}, why={"codes": ["act"], "note": ""})
        with mock.patch.multiple(dk, _ask=mock.Mock(return_value=[{"text": self.ans(), "usd": .05}]), _clip_shots=lambda *a: [], short=lambda: "컷", _say=lambda t: None):
            self.assertFalse(dk._judged(dk.o))
            t, see, usd = dk._judge_now(dk.o)
            self.assertTrue("2초에 사라진다고 쓴다" in t and see["take"] == "now" and usd == .05 and dk._judged(dk.o))
            self.assertEqual(dk._judge_now(dk.o)[2], 0.0)                                                  # 같은 이유·같은 글이면 다시 묻지 않는다
            self.assertEqual(dk._judge_now(dict(dk.o, prompt=""))[:2], ("", None))

    def test_switch(self):
        """고른 것은 언제든 바꿀 수 있고, 앞의 선택은 풀린다."""
        from unittest import mock
        dk, _ = self.desk(sec=6, after="cont", next={"x": 1}, prev=None, looks={}, pick="", new=None, scan={"sig": "s", "rows": [{"say": "옷이 다름"}], "apart": {"why": "멉니다", "sec": 12, "was": 6}})
        with mock.patch.multiple(dk, _sig=lambda o: "" if o["after"] == "shot" else "s", _sync=lambda: True, _store=lambda: None, view=lambda: {}):
            for k, want in (("sec", (12, "cont")), ("shot", (6, "shot")), ("ok", (6, "cont")), ("sec", (12, "cont")), ("ok", (6, "cont")), ("shot", (6, "shot"))):
                dk.set({"apart": k})
                self.assertEqual(((dk.o["sec"], dk.o["after"]), dk._apart(dk.o)["pick"]), (want, k))
            self.assertEqual(dk._apart(dk.o)["off"], ["옷이 다름"])


class Exact(unittest.TestCase):
    """프롬프트를 정확하게 (중간본 59-2): 되는 방법만 · 무리한 두 화면 · 맞는 주의만 · 교훈 · 넣지 않은 영상의 기록."""

    def test_scan(self):
        import json as js
        from nfcedit import regenscan as z
        fx = lambda *a: [{"label": x, "do": y, "en": "x"} for x, y in a]                                 # noqa: E731
        t = js.dumps({"start": [], "end": [], "apart": {"yes": True, "why": "얼굴에서 하늘까지 너무 멉니다.", "sec": 12}, "issues": [
            {"kind": "costume", "say": "옷 색이 다릅니다.", "bad": "변합니다.", "fixes": fx(("끝 화면 옷 색 맞추기", "끝 화면 속 두 사람의 옷을 시작 화면과 같은 차분한 갈색으로 고친 뒤 영상을 만듭니다."))},
            {"kind": "angle", "say": "각도가 다릅니다.", "bad": "", "fixes": fx(("끝 화면 없이 얼굴만", "얼굴에 머뭅니다."), ("안개를 지나 올라가기", "안개를 지나며 올라가 끝 화면에 닿습니다."))},
            {"kind": "prop", "say": "마이크가 다릅니다.", "bad": "", "fixes": fx(("화면 밖으로 빼기", "시작 화면의 마이크를 화면 밖으로 빼고 끝 화면의 마이크가 들어옵니다."))}]})
        r = z.read(t)
        self.assertEqual([[f["label"] for f in x["fixes"]] for x in r], [[], ["안개를 지나 올라가기"], ["화면 밖으로 빼기"]])      # 할 수 없는 방법은 버린다
        self.assertEqual((r[0]["pick"], z.chosen(r[0]), z.lines(r)), (-1, None, ["x", "x"]))
        self.assertEqual(z.apart(t), {"why": "얼굴에서 하늘까지 너무 멉니다.", "sec": 12})
        self.assertIsNone(z.apart('{"apart": {"yes": false, "why": "", "sec": 0}, "issues": []}'))
        self.assertIsNone(z.apart('{"issues": []}'))
        self.assertEqual((z.keep('{"problems": [], "keep": [2, 9]}', 3), z.keep('{"problems": []}', 3)), ({1}, None))

    def desk(self, **kw):
        import logging
        from types import SimpleNamespace
        from nfcedit.regendesk import OrderDesk
        dk = OrderDesk(SimpleNamespace(_log=logging.getLogger("x"), _data="/없는폴더", ai_use=lambda: "claude", _dict=SimpleNamespace(drafts=SimpleNamespace(clear=lambda: None, cands=lambda: []), why=lambda: "끔", cfg=lambda: {"on": False}, words=lambda t: [], lessons=SimpleNamespace(sheet=lambda *t: "")),
                                       _records=SimpleNamespace(on=lambda k: True)))
        dk.o = OrderSheet().o(**{**dict(root="r", study=None, used=[], fresh=[], must="", softer=False, denied="", calm=[], why={}, mend=None, form="", noframe=[], text="", how="claude", about="", ask=[], answers=[], qa=[], back="", drafts=[], key="k", scan=None, fixes=[], made=None, review=None), **kw})
        return dk

    def test_apart(self):
        from unittest import mock
        dk = self.desk(sec=6, after="cont", scan={"sig": "s", "rows": [], "apart": {"why": "멉니다", "sec": 12}})
        with mock.patch.object(dk, "_sig", return_value="s"):
            a = dk._apart(dk.o)
            self.assertEqual((a["sec"], a["shot"], a["pick"]), (12, True, ""))
            self.assertEqual(dk._apart(dict(dk.o, sec=12, scan={"sig": "s", "rows": [], "apart": {"why": "멉니다", "sec": 12, "was": 6}}))["pick"], "sec")
            dk.o["scan"]["apart"]["sec"] = 99
            self.assertEqual(dk._apart(dk.o)["sec"], 0)                                            # 만들 수 없는 길이는 권하지 않는다
            self.assertFalse(dk._apart(dict(dk.o, kind="link"))["shot"])
        with mock.patch.object(dk, "_sig", return_value="다른 화면"):
            self.assertIsNone(dk._apart(dk.o))

    def test_calm(self):
        """AI가 이 컷과 상관없다고 본 주의는 접고, 맞는 주의는 고친다."""
        import json as js
        from unittest import mock
        body = "THE SHOT\nThe lake is frozen and he walks toward the wall, calm and quiet, until the end of the clip."
        dk = self.desk()
        ans = lambda p: [{"who": "claude", "text": js.dumps({"prompt": p, "about": "", "ask": []}), "usd": 0}]                 # noqa: E731
        seen = []

        def reread(parts, g, warns=()):
            seen.append([c["hit"] for c in warns])
            return [], 0, {i for i, c in enumerate(warns) if c["hit"] == "toward"}
        with mock.patch.object(dk, "_say"), mock.patch.object(dk, "_reread", side_effect=reread), mock.patch.object(dk, "_study_sig", return_value="s"), mock.patch.object(dk, "ai_info", return_value={"on": True}), mock.patch.object(dk, "parts", return_value=["x"]), \
                mock.patch.object(dk, "view", side_effect=dict), mock.patch.object(dk, "_sync"), mock.patch.object(dk, "_store"), mock.patch.object(dk, "_basis", return_value={}), \
                mock.patch.object(dk, "_ask", side_effect=[ans(body), ans(body.replace("toward the wall", "until the wall fills half the frame"))]) as q:
            dk.ai()
            self.assertIn("toward", seen[0])
            self.assertIn("frozen", " ".join(seen[0]))
            self.assertEqual(q.call_count, 2)
            self.assertTrue("toward" in q.call_args[0][0][-1] and "frozen" not in q.call_args[0][0][-1].split("고칠 점")[1])      # 맞는 것만 고치게 한다
            ch = dk.checks()
        self.assertFalse([c for c in ch if c["lv"] == "warn" and c["hit"]])
        self.assertTrue([c for c in ch if c["lv"] == "ok" and "접어" in c["t"] and "frozen" in c["hit"]])

    def test_lessons(self):
        import logging
        from nfcedit import lessons as ls
        d, e = tempfile.mkdtemp(), tempfile.mkdtemp()
        x = ls.Lessons(lambda: [d, e], logging.getLogger("t"))
        x.add("rises fast, 빠른 상승", "화면만 넓어짐", "몇 초에 무엇이 보이는지", "scene10 | 컷2-1")
        x.add("피가 뺨을 따라 흐름", "자연스럽게 나옴", "a thin line of blood runs down", good=True)
        with self.assertRaises(ValueError):
            x.add("피가 뺨을 따라 흐름", "자연스럽게 나옴", "a thin line of blood runs down", good=True)
        with self.assertRaises(ValueError):
            x.add("말만", "")
        self.assertEqual([(r["good"], r["src"]) for r in x.rows()], [(False, "scene10 / 컷2-1"), (True, "")])
        self.assertEqual(x.words("The camera rises fast.")[0][:2], ("rises fast", "내 교훈: 화면만 넓어짐"))
        self.assertFalse(x.words("a thin line of blood"))
        self.assertTrue(x.sheet("피가 뺨을 따라 흐름").split("\n")[1].startswith("- [잘 됨]"))                  # 이 컷에 나온 말이 먼저
        p = os.path.join(d, ls.NAME)
        with open(p, encoding="utf-8-sig") as f:
            t = f.read()
        self.assertTrue(t.startswith("# NFC에서"))
        with open(p, "w", encoding="cp949", errors="ignore") as f:
            f.write("망가진 줄")
        self.assertEqual(x.rows(), [])                                                                    # 읽을 수 없어도 멈추지 않는다
        with open(p, "w", encoding="utf-8") as f:
            f.write(t + "직접 적은 말 | 이렇게 됨\n")
        self.assertEqual(len(x.rows()), 3)
        x.drop(x.rows()[0]["key"])
        self.assertEqual([r["word"] for r in x.rows()], ["피가 뺨을 따라 흐름", "직접 적은 말"])

    def test_place(self):
        """교훈은 사전 본문 폴더 안이 아니라 그 옆에."""
        d = PromptDict("test_read_and_find")
        d.d = tempfile.mkdtemp()
        fake_dict(d.d)
        k = d.desk(folder=d.d, src="folder")
        before = sorted(os.listdir(os.path.join(d.d, "사전")))
        k.lessons.add("a", "b")
        self.assertTrue(os.path.exists(os.path.join(d.d, "NFC_교훈.txt")))
        self.assertEqual(sorted(os.listdir(os.path.join(d.d, "사전"))), before)

    def test_tries(self):
        from unittest import mock
        dk = self.desk(text="THE SHOT\nHe sits.", used=[{"id": "01 가-1", "how": "x"}])
        dk.o["fixes"] = []
        d = tempfile.mkdtemp()
        with mock.patch.object(dk, "_dir", return_value=d):
            r = {"id": "t1", "root": "r", "trace": dk.trace(), "st": "done"}
            self.assertTrue(dk.note_try(r, "drop"))
            self.assertFalse(dk.note_try(r, "drop"))                                                    # 한 영상은 한 번만
            self.assertFalse(dk.note_try({"root": "r", "st": "done"}, "drop"))                          # 예전 영상
            x = dk.tries()
            self.assertEqual((len(x), x[0]["st"], x[0]["dict"][0]["id"]), (1, "drop", "01 가-1"))
            self.assertNotIn("/", x[0]["prompt"])
            dk.clear_tries()
            self.assertEqual(dk.tries(), [])


class Refused(unittest.TestCase):
    """직접적인 말은 그대로 쓰고, 거부된 뒤에만 바꾼다 (중간본 59-1)."""

    def test_rules(self):
        from nfcedit import hfcli, regen as r
        o = OrderSheet().o(text="", action="이마에서 피가 흐른다")
        self.assertNotIn("거부된 적이 있는 컷입니다", r.brief(o))
        self.assertIn("거부된 적이 있는 컷입니다", r.brief(dict(o, softer=True)))
        self.assertEqual([w for w, _h in r.blunt("A line of blood, a corpse.")], ["blood", "corpse"])
        self.assertEqual(hfcli.explain(1, "Error: prompt flagged by content moderation").code, "refused")
        self.assertTrue(hfcli.refused({"st": "stop", "why": hfcli.STOPPED["nsfw"] + " (x)"}))
        self.assertFalse(hfcli.refused({"st": "stop", "why": hfcli.STOPPED["failed"]}))
        self.assertFalse(hfcli.refused({"st": "stop", "why": hfcli.STOPPED["ip_detected"]}))

    def test_soften(self):
        import json as js
        import logging
        from types import SimpleNamespace
        from unittest import mock
        from nfcedit import regen as r
        from nfcedit.regendesk import OrderDesk
        body = "THE SHOT\nA line of blood runs down his forehead at 2 seconds while he looks ahead.\nHe breathes.\nNo music, no music effects, only SFX."
        n = {"v": 0}
        dk = OrderDesk(SimpleNamespace(_log=logging.getLogger("x"), ai_use=lambda: "claude", _takes=SimpleNamespace(denied=lambda root, t: n["v"]), _dict=SimpleNamespace(drafts=SimpleNamespace(clear=lambda: None, cands=lambda: []), why=lambda: "끔", cfg=lambda: {"on": False}, words=lambda t: [], lessons=SimpleNamespace(sheet=lambda *t: ""))))
        dk.o = OrderSheet().o(root="r", study=None, used=[], fresh=[], must="", softer=False, denied="", calm=[], why={}, mend=None, form="", noframe=[], text="", how="claude", about="", ask=["어디를 보나요?"], answers=["앞"], qa=[], back="", drafts=[], key="k", scan=None, fixes=[], made=None, review=None)
        dk.o["text"] = r.refit(body, dk.o)
        self.assertIsNone(dk._denied(dk.o))
        n["v"] = 1
        self.assertEqual([x["w"] for x in dk._denied(dk.o)["words"]], ["blood"])
        was = dk.o["text"]
        ans = js.dumps({"prompt": was.replace("A line of blood", "A thin dark line"), "about": "바꿈", "ask": [], "lines": [], "used": [], "fresh": []})
        with mock.patch.object(dk, "ai_info", return_value={"on": True}), mock.patch.object(dk, "parts", return_value=["x"]), mock.patch.object(dk, "view", side_effect=dict), mock.patch.object(dk, "_sync"), mock.patch.object(dk, "_store"), \
                mock.patch.object(dk, "_basis", return_value="b"), mock.patch.object(dk, "_ask", return_value=[{"who": "claude", "text": ans, "usd": .01}]) as q:
            got = dk.soften()
            self.assertEqual((q.call_count, got["lines"], dk.o["softer"], dk.o["ask"], dk.o["answers"]), (1, 1, True, ["어디를 보나요?"], ["앞"]))
            self.assertIn("A thin dark line", dk.o["text"])
            dk.back()                                                                   # 되돌리면 직접적인 말을 다시 쓸 수 있다
            self.assertEqual((dk.o["text"], dk.o["softer"]), (was, False))
        with mock.patch.object(dk, "ai_info", return_value={"on": True}), mock.patch.object(dk, "parts", return_value=["x"]), mock.patch.object(dk, "_ask", side_effect=ValueError("끊김")):
            with self.assertRaises(ValueError):
                dk.soften()
        self.assertFalse(dk.o["softer"])


class PromptKit(unittest.TestCase):
    """워크숍 자료와 예전 방식 검사 (중간본 59)."""

    def test_topics(self):
        from nfcedit import promptkit as k
        for t in k.TOPICS:                                                              # 자료의 장 번호가 어긋나면 빈 글이 된다
            got, used = k.text([t])
            self.assertTrue(used == [t] and len(got) > 300, t)
        self.assertLess(len(k.menu("kling", 0)), len(k.menu("seedance", 0)))

    def test_old_ways(self):
        from nfcedit import regen as r
        o = dict(kind="redo", model="seedance", before="cont", after="shot", sec=4, res="480p", sound=True, ratio="16:9", cuts=0, adds=[], defects=[], prompt="", action="He sits.", need=4.0)
        b = r.base(o)
        self.assertTrue("FAIL TEST" not in b and b.count("No music, no music effects, only SFX.") == 1 and r.HOLD in b)
        self.assertFalse(r.old_ways(b, o))
        self.assertEqual(len(r.old_ways(b.replace("No music, no music effects, only SFX.", "") + "\nFAIL TEST: if he runs, it is wrong.", o)), 2)
        self.assertNotIn("No music", r.base(dict(o, model="kling")))                                    # Kling은 소리를 만들지 않는다
        k = r.base(dict(o, prompt="THE SHOT\nHe walks.\n\nPOSITIVE CONSTRAINTS\nExactly one man in the film.\n\nLIGHT\nDim."))
        self.assertEqual((k.count(r.HOLD), k.count("Exactly one man")), (1, 1))
        self.assertGreater(k.index("Exactly one man"), k.index("Dim."))
        d = r.read('{"prompt": "' + "x" * 80 + '", "used": [{"id": "사전 01 가-1", "how": "y"}], "fresh": ["z"]}')
        self.assertEqual((d["used"][0]["id"], d["fresh"]), ("01 가-1", ["z"]))


if __name__ == "__main__":
    unittest.main()


class OutfitTest(unittest.TestCase):
    """옷 색만 맞추기 (중간본 43)."""

    @staticmethod
    def _img(cloth=(40, 62, 92), n=0):
        """남색 바탕, 갈색 옷(가운데 네모), 가죽(붉은 네모), 회색 네모. BGR."""
        import numpy as np
        im = np.zeros((270, 480, 3), np.uint8)
        im[:] = (60, 40, 20)
        im[60 + n:240, 140:340] = cloth
        im[100:130, 200:230] = (25, 30, 110)
        im[20:50, 400:440] = (90, 90, 90)
        r = np.random.default_rng(1).integers(-2, 3, im.shape)
        return np.clip(im.astype(int) + r, 0, 255).astype(np.uint8)

    class _No:
        def find(self, *a, **k):
            return []

    def _plan(self, dst, imgs, **k):
        from nfc import outfit
        sc = outfit.scan(lambda i: imgs[i], len(imgs), self._No())
        return outfit.Plan(sc, outfit.pick(imgs[0], .4, .7), dst, **k)

    def test_only_cloth_changes(self):
        import numpy as np
        from nfc import outfit
        ims = [self._img() for _ in range(6)]
        dst = {"hue": 77.0, "ratio": .40}
        P = self._plan(dst, ims)
        self.assertTrue(P.found)
        o = P.apply(ims[2], 2)
        got = outfit.pick(o, .4, .7)
        self.assertAlmostEqual(got["hue"], 77, delta=3)
        self.assertAlmostEqual(got["ratio"], .40, delta=.04)
        self.assertAlmostEqual(got["l"], outfit.pick(ims[2], .4, .7)["l"], delta=1.0)        # 밝기는 그대로
        for y, x in ((slice(109, 121), slice(209, 221)), (slice(22, 48), slice(402, 438)), (slice(0, 20), slice(0, 300))):
            self.assertTrue(np.array_equal(o[y, x], ims[2][y, x]))                         # 가죽·회색·바탕은 한 값도 안 바뀜
        self.assertEqual(o.shape, ims[2].shape)

    def test_strength_and_missing(self):
        import numpy as np
        from nfc import outfit
        ims = [self._img() for _ in range(3)]
        P = self._plan({"hue": 77.0, "ratio": .40}, ims)
        lo, hi = [outfit.pick(P.apply(ims[0], 0, m), .4, .7)["ratio"] for m in (.6, 1.4)]
        self.assertLess(lo, .30)
        self.assertGreater(hi, .48)
        sc = outfit.scan(lambda i: self._img(cloth=(90, 90, 90)), 3, self._No())           # 같은 옷이 없는 영상: 그대로
        Q = outfit.Plan(sc, P.src, P.dst)
        im = self._img(cloth=(90, 90, 90))
        self.assertFalse(Q.found and Q.big > .002)
        self.assertLess(np.abs(Q.apply(im, 0).astype(int) - im)[140:230, 240:330].max(), 2)

    def test_skip_follows_and_stops_at_cut(self):
        import numpy as np
        from nfc import outfit
        ims = [np.roll(self._img(), i * 3, 1) for i in range(6)] + [255 - self._img() for _ in range(3)]
        sc = outfit.scan(lambda i: ims[i], len(ims), self._No())
        self.assertEqual(sc.cuts, [0, 6])
        P = outfit.Plan(sc, outfit.pick(ims[0], .4, .7), {"hue": 77.0, "ratio": .4})
        k = outfit.Skip.at(P, ims[0], 0, 150 / 480, 80 / 270)
        k.track(lambda i: ims[i], sc)
        self.assertEqual(sorted(k.M), list(range(6)))                                      # 화면이 바뀐 뒤로는 넘어가지 않음
        self.assertAlmostEqual(k.M[5][0, 2], 15, delta=2.5)                                 # 옷과 함께 움직임
        P.skips.append(k)
        w = P.mask(ims[5], 5)
        self.assertLess(w[80, 165], .1)

    def test_flash_is_not_a_cut(self):
        import numpy as np
        from nfc import outfit
        a = self._img()
        b = np.clip(a.astype(int) * 2 + 60, 0, 255).astype(np.uint8)
        sc = outfit.scan(lambda i: (a, a, b, a, a)[i], 5, self._No())
        self.assertEqual(sc.cuts, [0])

    def test_face_models_ship(self):
        import os
        from nfc import face
        self.assertTrue(face.ready())
        self.assertLess(os.path.getsize(face.DET) + os.path.getsize(face.MESH), 2_000_000)
        self.assertEqual(face.Faces().find(self._img()), [])

    def test_reference_curve_keep_and_bright(self):
        """중간본 44: 밝기 순위마다 맞춘 색 · 원본 색 남기기 · 옷 밝기."""
        import numpy as np
        from nfc import outfit
        ims = [self._img() for _ in range(3)]
        ref = self._img(cloth=(30, 48, 50))
        c = outfit.pick(ref, .4, .7)
        P0 = self._plan({"hue": 77.0, "ratio": .4}, ims)
        w = np.zeros(ref.shape[:2], np.float32)
        w[60:240, 140:340] = 1
        dst = outfit.refine(ref, w, .4, .7, c)
        self.assertEqual(len(dst["curve"]), len(outfit.Q))
        P = outfit.Plan(P0.sc, P0.src, dst)
        got = lambda **k: outfit.pick(P.apply(ims[0], 0, **k), .4, .7)                     # noqa: E731
        a, half, full = got(), got(keep=.5), got(keep=1.0)
        self.assertAlmostEqual(a["hue"], c["hue"], delta=4)
        self.assertLess(abs(full["hue"] - P0.src["hue"]), 2)                                # 다 남기면 원래 색
        self.assertTrue(min(a["hue"], full["hue"]) - 1 < half["hue"] < max(a["hue"], full["hue"]) + 1)
        l0 = outfit.pick(ims[0], .4, .7)["l"]
        self.assertAlmostEqual(a["l"], l0, delta=1.2)
        self.assertAlmostEqual(got(bright=1.0)["l"], c["l"], delta=1.8)                    # 끝까지 옮기면 기준만큼
        self.assertLess(got(mult=0.0)["ratio"], .06)
        self.assertTrue(np.array_equal(P.apply(ims[0], 0, keep=.35, bright=.3)[:20, :300], ims[0][:20, :300]))

    def test_later_grade_does_not_move_cloth(self):
        """뒤에 걸리는 색감 맞춤(컷 연결)이 옷 색을 밀어도, 다 걸린 뒤의 옷 색은 그대로다."""
        import numpy as np
        from nfc import outfit
        ims = [self._img() for _ in range(3)]
        ref = self._img(cloth=(30, 48, 50))
        w = np.zeros(ref.shape[:2], np.float32)
        w[60:240, 140:340] = 1
        P0 = self._plan({"hue": 77.0, "ratio": .4}, ims)
        P = outfit.Plan(P0.sc, P0.src, outfit.refine(ref, w, .4, .7, outfit.pick(ref, .4, .7)))

        def warm(im, f):
            return np.clip(im * np.array([.9, .97, 1.12]), 0, 255).astype(np.uint8)
        hue = lambda im: outfit.pick(im, .4, .7)["hue"]                                    # noqa: E731
        want = hue(P.apply(ims[0], 0, keep=.35))
        self.assertGreater(abs(hue(warm(P.apply(ims[0], 0, keep=.35), 0)) - want), 8)
        self.assertLess(abs(hue(warm(P.apply(ims[0], 0, keep=.35, after=warm), 0)) - want), 2.5)

    def test_old_clip_values_stay(self):
        """중간본 43에서 적용한 클립: 값이 없는 막대는 '원래대로'라 화면과 이름표가 그대로다."""
        from nfcedit import outfitdesk
        self.assertEqual(outfitdesk.vals_of({"mult": 1.2}), {"keep": 0.0, "bright": 0.0, "mult": 1.2, "tone": 0.0, "bag": 1.0})
        self.assertEqual(outfitdesk.vals_of({"v": 2, "keep": .35, "bright": .3, "mult": 9})["mult"], 1.5)

    def test_ai_answers(self):
        """AI 추천·검사: 섞어 보낸 칸을 되돌려 읽고, 고칠 것이 없는 지적은 버린다."""
        import numpy as np
        from nfc import outfit
        from nfcedit import aiapi, aioutfit as ao
        for i, x in enumerate("ABCD"):
            r = ao.read_pick('{"best":"%s","second":"A","brightness":"too_dark","sure":0.7,"why":"비슷합니다"}' % x)
            self.assertEqual(r["i"], ao.SHUFFLE[i])
            self.assertEqual(r["tips"], ["옷 밝기를 조금 밝게"])
        self.assertRaises(aiapi.AIError, ao.read_pick, '{"best":"Z"}')
        self.assertRaises(aiapi.AIError, ao.read_check, '{"x":1}')
        ims = [self._img() for _ in range(3)]
        ps = ao.pick_parts(ims[0], [{"out": x, "g": {"hue": h}} for x, h in zip(ims + ims[:1], (0, -8, 9, 1))])
        self.assertEqual(len([p for p in ps if not isinstance(p, str)]), 5)
        self.assertIn("8 degrees browner", " ".join(p for p in ps if isinstance(p, str)))          # 잰 색 차이를 함께 알린다
        got = ao.read_check('{"mistakes":[{"kind":"spill","cell":"e4","where":"왼쪽","sure":0.9},{"kind":"missed","cell":"Z9","where":"","sure":1},{"kind":"x","cell":"A1"},"bad"]}')
        self.assertEqual([(m["kind"], m["col"], m["row"]) for m in got], [("spill", 4, 3)])
        P = self._plan({"hue": 77.0, "ratio": .4}, ims)
        w = P.mask(ims[0], 0)
        q = ao.spot(P, ims[0], 0, w, got[0])
        self.assertGreater(w[int(q[1] * w.shape[0]), int(q[0] * w.shape[1])], .35)          # 실제로 칠해진 자리
        self.assertIsNone(ao.spot(P, ims[0], 0, w, {"kind": "spill", "col": 11, "row": 6}))   # 칠해지지 않은 칸
        self.assertIsNone(ao.spot(P, ims[0], 0, w, {"kind": "missed", "col": 0, "row": 0}))   # 옷과 다른 색인 칸
        im = ims[0].copy()
        im[150:230, 400:470] = (40, 62, 92)
        w2 = w.copy()
        self.assertIsNotNone(ao.spot(P, im, 0, w2, {"kind": "missed", "col": 10, "row": 4}))

    def _curved(self):
        import numpy as np
        from nfc import outfit
        ims, ref = [self._img() for _ in range(3)], self._img(cloth=(30, 48, 50))
        w = np.zeros(ref.shape[:2], np.float32)
        w[60:240, 140:340] = 1
        P0 = self._plan({"hue": 77.0, "ratio": .4}, ims)
        return ims, outfit.Plan(P0.sc, P0.src, outfit.refine(ref, w, .4, .7, outfit.pick(ref, .4, .7)))

    def test_tone_turns_hue_only(self):
        """색 기울기: 옷 색상만 그 각도만큼 돌고, 진하기·밝기·다른 곳은 그대로."""
        import numpy as np
        from nfc import outfit
        ims, P = self._curved()
        q = lambda **k: outfit.pick(P.apply(ims[0], 0, **k), .4, .7)                          # noqa: E731
        a, b, c = q(), q(tone=10), q(tone=-10)
        self.assertAlmostEqual(outfit.hdiff(b["hue"], a["hue"]), 10, delta=1.5)
        self.assertAlmostEqual(outfit.hdiff(c["hue"], a["hue"]), -10, delta=1.5)
        self.assertAlmostEqual(b["ratio"], a["ratio"], delta=.03)
        self.assertTrue(np.array_equal(P.apply(ims[0], 0, tone=0.0), P.apply(ims[0], 0)))
        w = P.mask(ims[0], 0)
        self.assertTrue(np.array_equal(P.apply(ims[0], 0, tone=15)[w < .001], ims[0][w < .001]))

    def test_tune_steps(self):
        """AI 자동 미세 조정: 답대로 한 걸음, 되돌아가면 반 걸음, 두 AI가 다르면 그대로."""
        from nfcedit import aiapi, aioutfit as ao
        from nfcedit.outfitdesk import LIMIT
        _, P = self._curved()
        v, step, last = {"keep": .35, "bright": .3, "mult": 1.0, "tone": 0.0}, {a: 1.0 for a in ao.AXES}, {}
        rows = ao.tune_rows(P, v, step, LIMIT)
        self.assertEqual([q["tone"] for q in rows["hue"]], [-9.0, 0.0, 9.0])
        if "light" in rows:                                                                # 1번이 늘 더 어둡다
            k = [P.darken(q["bright"]) for q in rows["light"]]
            self.assertTrue(k[0] <= k[1] <= k[2])
        ans = lambda h, l: ao.read_tune('{"hue":%d,"light":%d,"sure":0.8,"why":"가"}' % (h, l))      # noqa: E731
        self.assertRaises(aiapi.AIError, ao.read_tune, '{"hue":4,"light":2}')
        v2, say = ao.move(v, rows, [ans(3, 2)], step, last)
        self.assertEqual((v2["tone"], v2["mult"], v2["bright"], say), (9.0, 1.0, .3, "초록 쪽으로"))
        rows = ao.tune_rows(P, v2, step, LIMIT)
        v3, _ = ao.move(v2, rows, [ans(1, 2)], step, last)
        self.assertEqual(v3["tone"], 4.5)
        self.assertEqual(ao.move(v2, rows, [ans(1, 2), ans(3, 2)], dict(step), dict(last)), (v2, ""))
        self.assertEqual(ao.tone_words(100)[0], ("갈색 쪽", "초록 쪽"))
        got = ao.read_check('{"mistakes":[{"frame":3,"kind":"spill","cell":"E4","where":"뺨","sure":0.9},{"kind":"spill","cell":"A1","where":"","sure":1}]}')
        self.assertEqual([m["frame"] for m in got], [2, 0])

    @staticmethod
    def _soldier(pack=(38, 74, 78), seed=2):
        """갈색 회색 옷(가운데 큰 네모)에 올리브 배낭(그 안의 네모). BGR."""
        import numpy as np
        im = np.zeros((540, 960, 3), np.uint8)
        im[:] = (70, 48, 26)
        im[60:520, 280:680] = (48, 60, 70)
        im[160:400, 380:580] = pack
        r = np.random.default_rng(seed).integers(-2, 3, im.shape)
        return np.clip(im.astype(int) + r, 0, 255).astype(np.uint8)

    def _garment(self, im, x, y, **k):
        from nfc import outfit
        sc = outfit.scan_still({0: im}, {0}, self._No())
        return outfit.garment(im, lambda c: outfit.Plan(sc, c, c).mask(im, 0), x, y, **k)

    def test_backpack_is_left_out(self):
        """중간본 51: 기준 옷을 어디서 클릭해도 배낭은 저절로 빠지고, 끄면 섞이고, 클릭해서도 뺀다."""
        from nfc import outfit
        im = self._soldier()
        coat, pack = outfit.pick(im, .33, .5), outfit.pick(im, .5, .5)
        self.assertGreater(abs(outfit.hdiff(pack["hue"], coat["hue"])), 12)
        for x, y in ((.33, .5), (.66, .6), (.5, .2), (.5, .9)):
            c, m, off, found = self._garment(im, x, y)
            self.assertTrue(found)
            self.assertLess(abs(outfit.hdiff(c["hue"], coat["hue"])), 2)
            self.assertGreater(off[290, 480], 0)
            self.assertEqual(m[290, 480], 0)
        c, _, _, found = self._garment(im, .33, .5, auto=False, outs=[(.5, .5)])
        self.assertFalse(found)
        self.assertLess(abs(outfit.hdiff(c["hue"], coat["hue"])), 2)
        c, m, _, _ = self._garment(im, .5, .5)                                             # 배낭을 누르면 배낭 색
        self.assertLess(abs(outfit.hdiff(c["hue"], pack["hue"])), 3)
        plain = self._soldier(pack=(48, 60, 70))
        c, m, off, found = self._garment(plain, .33, .5)                                   # 배낭이 없으면 아무것도 빼지 않는다
        self.assertFalse(found or off.any())

    def test_lit_half_is_not_another_cloth(self):
        """햇빛 받는 반쪽(밝기가 크게 다름)은 다른 천이 아니다."""
        import numpy as np
        im = self._soldier(pack=(48, 60, 70)).astype(np.float32)
        im[60:520, 480:680] = im[60:520, 480:680] * [1.75, 2.3, 2.55]
        _, _, off, found = self._garment(np.clip(im, 0, 255).astype(np.uint8), .33, .5)
        self.assertFalse(found or off.any())

    def test_target_backpack_skip_takes_only_backpack(self):
        """새 색 쪽 '여기는 빼기': 배낭만 원래 색으로, 옷은 새 색 그대로. 예전에 뺀 자리(cloth 없음)는 예전 계산."""
        import numpy as np
        from nfc import outfit
        im = self._soldier(pack=(34, 72, 100))
        im[60:520, 280:680][:100] = im[60:520, 280:680][-100:]
        coat = np.zeros(im.shape[:2], bool)
        coat[60:520, 280:680] = True
        im2 = im.copy()
        im2[coat] = np.clip(im2[coat].astype(int) + (-14, -2, 20), 0, 255)
        sc = outfit.scan(lambda i: im2, 3, self._No())
        P = outfit.Plan(sc, outfit.pick(im2, .33, .5), {"hue": 100.0, "ratio": .3})
        self.assertGreater(P.mask(im2, 0)[290, 480], .5)
        P.skips = [outfit.Skip.at(P, im2, 0, .5, .5, True)]
        w = P.mask(im2, 0)
        self.assertLess(w[180:380, 400:560].max(), .3)
        self.assertGreater(w[180:380, 300:360].min(), .7)

    def _bagged(self, n=8, step=6, cut=0):
        """옆으로 움직이는 인물 (배낭 무늬까지 함께) → (화면들, Plan, 기준 옷 색, 기준 배낭 색, 네모)."""
        import cv2
        import numpy as np
        from nfc import outfit
        base = self._soldier(pack=(30, 62, 92)).astype(np.float32)
        base[60:520, 280:680] *= np.float32([.72, .88, 1.12])                                # 바꿀 옷: 더 갈색
        t = cv2.GaussianBlur(np.random.default_rng(4).normal(0, 1, (540, 960)).astype(np.float32), (0, 0), 6)
        base = np.clip(base + (t / t.std() * 6)[..., None], 0, 255).astype(np.uint8)
        ims = [np.roll(base, i * step, 1) for i in range(n)] + [255 - base for _ in range(cut)]
        ref = self._soldier()
        _, _, off, _ = self._garment(ref, .33, .5)
        dst, bag = self._garment(ref, .33, .5)[0], outfit.bag_color(ref, off)
        sc = outfit.scan(lambda i: ims[i], len(ims), self._No())
        return ims, outfit.Plan(sc, outfit.pick(ims[0], .33, .5), dst), dst, bag, (.38, .27, .62, .76)

    def test_bag_gets_its_own_color(self):
        """중간본 52: 네모로 감싼 배낭은 기준 배낭 색으로, 옷은 기준 옷 색으로. 옷이 아닌 곳은 그대로."""
        import numpy as np
        from nfc import outfit
        ims, P, dst, bag, box = self._bagged()
        self.assertGreater(abs(outfit.hdiff(bag["hue"], dst["hue"])), 12)
        self.assertIsNone(outfit.bag_color(ims[0], None))
        b = outfit.Bag(P, ims[0], 0, box).track(lambda i: ims[i])
        self.assertEqual(sorted(b.P), list(range(8)))
        for i in range(8):                                                                  # 움직임을 따라가며, 배낭 네모와 거의 겹친다
            z, t = b.region(i, (540, 960)) > .5, np.zeros((540, 960), bool)
            t[160:400, 380 + 6 * i:580 + 6 * i] = True
            self.assertGreater((z & t).sum() / (z | t).sum(), .9)
        Q = outfit.Plan(P.sc, P.src, dst, (), (), [b])
        Q.bags = [b.bind(Q, bag)]
        o, o0 = Q.apply(ims[5], 5), P.apply(ims[5], 5)
        x = (480 + 30) / 960
        self.assertLess(abs(outfit.hdiff(outfit.pick(o, x, .5)["hue"], bag["hue"])), 4)
        self.assertGreater(abs(outfit.hdiff(outfit.pick(o0, x, .5)["hue"], bag["hue"])), 6)    # 따로 맞추지 않으면 옷 색 쪽
        self.assertLess(abs(outfit.hdiff(outfit.pick(o, .37, .5)["hue"], dst["hue"])), 4)
        self.assertTrue(np.array_equal(o[:, :250], ims[5][:, :250]))
        self.assertLess(Q.cloth(Q.mask(ims[5], 5), 5)[290, 510], .05)
        pale = outfit.pick(Q.apply(ims[5], 5, bag=.4), x, .5)["ratio"]                       # 배낭 막대는 배낭만
        self.assertLess(pale, .6 * outfit.pick(o, x, .5)["ratio"])
        self.assertTrue(np.array_equal(Q.apply(ims[5], 5, bag=.4)[430:500, 350:650], o[430:500, 350:650]))
        shift = lambda im, f: np.clip(im.astype(int) + (6, 0, -6), 0, 255).astype(np.uint8)      # noqa: E731  뒤에 걸리는 색감 맞춤까지 셈한다
        s = shift(Q.apply(ims[5], 5, after=shift), 5)
        self.assertLess(abs(outfit.hdiff(outfit.pick(s, x, .5)["hue"], bag["hue"])), 6)

    def test_bag_stops_at_cut_and_saves(self):
        """장면이 바뀌면 멈추고, 파일로 적었다 읽어도 같은 결과. 너무 작은 네모는 알려 준다."""
        import pickle
        import numpy as np
        from nfc import outfit
        ims, P, dst, bag, box = self._bagged(n=6, cut=3)
        self.assertRaises(ValueError, outfit.Bag, P, ims[0], 0, (.5, .5, .505, .505))
        order = []
        b = outfit.Bag(P, ims[4], 4, tuple(v + d for v, d in zip(box, (.025, 0, .025, 0)))).track(lambda i: order.append(i) or ims[i])
        self.assertEqual(sorted(b.P), list(range(6)))
        self.assertEqual(order[1:5], [0, 1, 2, 3])                                          # 뒤로 갈 때도 영상은 앞에서부터 읽는다 (거꾸로 읽으면 몇 배 느리다)
        self.assertIsNone(b.region(7, (540, 960)))
        c = pickle.loads(pickle.dumps(b.bind(P, bag)))
        self.assertFalse(hasattr(c, "sc"))
        r = []
        for x in (b, c):
            Q = outfit.Plan(P.sc, P.src, dst, (), (), [x])
            Q.bags = [x.bind(Q, bag)]
            r.append(Q.apply(ims[2], 2))
        self.assertTrue(np.array_equal(*r))
        self.assertTrue(np.array_equal(Q.apply(ims[7], 7), outfit.Plan(P.sc, P.src, dst, (), (), [b]).apply(ims[7], 7)))

    def test_bag_values_only_when_used(self):
        """배낭을 따로 맞추지 않은 클립의 값·결과는 전과 같다 (이미 만들어 둔 화면을 그대로 쓴다)."""
        from nfcedit import outfitdesk as od
        self.assertEqual(od.vals_of({"mult": .8})["bag"], 1.0)
        a = {"src": {"hue": 1}, "adds": []}
        f = lambda **k: od.bag_file("r", "s", a, {"f": 3, "box": [0, 0, 1, 1], **k})             # noqa: E731
        self.assertEqual(f(), f(m=1.3))                                                      # 진하기만 다르면 다시 따라가지 않는다
        self.assertNotEqual(f(), od.bag_file("r", "s", a, {"f": 4, "box": [0, 0, 1, 1]}))

    def test_gauge_and_fit(self):
        """재기: 기준과 같은 색이면 거의 0, 진하게 만들면 그 배수. 진하기 맞추기는 1배로."""
        from nfc import outfit
        from nfcedit import outfitdesk as od
        ims, P = self._curved()
        w = P.mask(ims[0], 0)
        g = outfit.gauge(P.apply(ims[0], 0, w=w), w, P.dst)
        self.assertLess(abs(g["hue"]), 3)
        g2 = outfit.gauge(P.apply(ims[0], 0, w=w, mult=2.0), w, P.dst)
        self.assertAlmostEqual(g2["k"] / g["k"], 2.0, delta=.15)
        self.assertIn("진함", od.say(g2, P.dst)["text"])
        d = od.OutfitDesk.__new__(od.OutfitDesk)
        v, g3, _ = d._fit_mult(P, ims[0], 0, w, {"keep": .35, "bright": .3, "mult": 1.0, "tone": 0.0}, P.dst)
        self.assertAlmostEqual(g3["k"], 1, delta=.04)
        self.assertNotEqual(v["mult"], 1.0)
        self.assertTrue(od.farther({"hue": 2, "light": 1.0}, {"hue": 9, "light": 1.0}))
        self.assertFalse(od.farther({"hue": 9, "light": 1.0}, {"hue": 2, "light": 1.02}))

    def test_check_leaves_skipped_places(self):
        """AI가 일부러 뺀 자리를 '빠진 옷'으로 짚어도 버린다."""
        import numpy as np
        from nfcedit import aioutfit as ao
        ims = [self._img() for _ in range(3)]
        P = self._plan({"hue": 77.0, "ratio": .4}, ims)
        w = np.zeros(ims[0].shape[:2], np.float32)
        m = {"kind": "missed", "col": 6, "row": 4}
        self.assertIsNotNone(ao.spot(P, ims[0], 0, w, m))
        self.assertIsNone(ao.spot(P, ims[0], 0, w, m, np.ones_like(w)))

    def test_ops_first_and_one_undo(self):
        from nfcore import ops, resolve
        ed = Editor(new_project("t"))
        for i in (1, 2):
            ed.add_media(Media(id=f"m{i}", path=f"{i}.mp4", dur=5 * TPS, sig=f"s{i}"))
        V = [c for t, c in ed.timeline.clips() if t.kind == "video"]
        ed.do("set_fx", clip_id=V[1].id, fx=Fx("grade", ops.SEAM_GRADE, p={"gk": "x"}))
        n = len(ed.history._past)
        ed.do("set_outfit", sets={c.id: {"mult": 1.0} for c in V})
        self.assertEqual(len(ed.history._past), n + 1)
        c = ed.timeline.find(V[1].id)[1]
        self.assertEqual([x.id for x in c.fx], [ops.OUTFIT, ops.SEAM_GRADE])                # 옷 색이 늘 먼저
        self.assertIsNotNone(resolve.fx_key("s1", ed.timeline.find(V[0].id)[1].fx))
        self.assertIsNone(resolve.fx_key("s1", ed.timeline.find(V[0].id)[1].fx, True))       # 처리 전 비교에서는 원래 색
        ed.do("set_nfc_seam", left=V[0].id, right=V[1].id, a_end=5 * TPS, b_start=0, pre=0, post=0, p={}, media_dur=ed.media_dur())
        self.assertIn(ops.OUTFIT, [x.id for x in ed.timeline.find(V[1].id)[1].fx])           # 컷 연결을 다시 해도 남는다
        ed.do("set_outfit", sets={V[0].id: None})
        self.assertEqual(ed.timeline.find(V[0].id)[1].fx, ())

    def test_transition_waits_for_dyed_piece(self):
        """전환은 색을 맞춘 화면으로 만든다."""
        from nfcore import ops, resolve
        from nfcedit import prep
        ed = Editor(new_project("t"))
        for i in (1, 2):
            ed.add_media(Media(id=f"m{i}", path=f"{i}.mp4", dur=5 * TPS, sig=f"s{i}"))
        V = [c for t, c in ed.timeline.clips() if t.kind == "video"]
        ed.do("set_transition", left=V[0].id, right=V[1].id, kind="tr_dissolve")
        tl = ed.timeline
        s = tl.seams[0]
        a, b = tl.find(V[0].id)[1], tl.find(V[1].id)[1]
        by = ed.project.media_by_id()
        sp = prep.seam_spec(s, a, b, by, tl.fps, tl.size, lambda c: "dyed.mp4" if c.id == a.id else None)
        self.assertEqual((sp["A"]["path"], sp["B"]["path"]), ("dyed.mp4", "2.mp4"))
        k0 = resolve.seam_key(s, a, b, {"m1": "s1", "m2": "s2"})
        ed.do("set_outfit", sets={a.id: {"mult": 1.0}})
        self.assertNotEqual(k0, resolve.seam_key(s, ed.timeline.find(a.id)[1], b, {"m1": "s1", "m2": "s2"}))


class PunchTest(unittest.TestCase):
    """중간본 48: 펀치 인."""

    def look(self, tl, **kw):
        from nfcore import punch
        from types import SimpleNamespace as N
        by = {c.media: N(dur=600 * F, size=(1920, 1080)) for _, c in tl.clips() if c.media}
        have = kw.pop("have", ())
        segs = resolve.video_segments(tl, cached=lambda k: k in have)
        return punch.apply(tl, segs, {}, by, (1920, 1080), cached=lambda k: k in have, **kw)

    def test_zoom_value(self):
        from nfcore import punch
        p = {"z0": 1.0, "z1": 1.44, "x": .3, "y": .6, "a": 100, "b": 300, "ease": False}
        self.assertEqual([round(punch.zoom_at(p, t)[0], 4) for t in (0, 100, 200, 300, 900)], [1, 1, 1.2, 1.44, 1.44])     # 같은 비율로 커진다
        self.assertEqual(round(punch.zoom_at(dict(p, ease=True), 200)[0], 4), 1.2)
        self.assertLess(punch.zoom_at(dict(p, ease=True), 120)[0], punch.zoom_at(p, 120)[0])

    def test_expression_equals_python(self):
        """FFmpeg에 넘기는 식과 화면의 바로 보기 계산이 같다."""
        import math
        import re
        from nfcore import punch
        env = {"pow": pow, "clip": lambda v, a, b: min(b, max(a, v)), "lt": lambda a, b: a < b, "math": math}
        ev = lambda e, k: eval(re.sub(r"\bif\(", "IF(", e), dict(env, K=k, IF=lambda c, a, b: a if c else b))      # noqa: E731,S307
        p = {"z0": 1.1, "z1": 1.5, "x": .3, "y": .6, "a": 10 * F, "b": 50 * F, "ease": True}
        q = {"z0": 1.3, "z1": 1.3, "x": .5, "y": .5, "a": 0, "b": 1, "ease": False}
        tr = punch.track(p, 4 * F, F)
        for i in (0, 6, 20, 45, 80):
            self.assertAlmostEqual(ev(tr[0], i), punch.zoom_at(p, (4 + i) * F)[0], 5)
        # 컷 연결 처리 구간: 섞어 잇든 끊어 잇든 컷에서 딱 바뀐다 (중간본 49)
        for method in ("hardcut", "morph"):
            tl = self.joined(method)
            a, b = vclips(tl)
            tl = ops.set_fx(tl, b.id, Fx("punch_in", ops.PUNCH, p=q))
            self.assertEqual(self.zooms(tl, 114, 126), [1.0] * 6 + [1.3] * 6)
            tl = ops.set_fx(tl, a.id, Fx("punch_in", ops.PUNCH, p=dict(q, z0=1.1, z1=1.1)))
            self.assertEqual(self.zooms(tl, 114, 126), [1.1] * 6 + [1.3] * 6)

    def joined(self, method="morph", pre=6, post=6, n=2):
        tl = editor(n).timeline
        a, b = vclips(tl)[:2]
        return ops.set_seam(tl, left=a.id, right=b.id, kind="nfc", pre=pre * F, post=post * F, p={"method": method, "a_end": a.src_in + a.dur, "b_start": b.src_in})

    def zooms(self, tl, t0, t1):
        """t0~t1 프레임이 만들어진 조각에서 갖는 배율."""
        import re
        seam = lambda k: k.startswith("seam")                                                        # noqa: E731
        segs, todo, live = self.look_all(tl, seam)
        ev = lambda e, k: eval(e, {"pow": pow, "clip": lambda v, a, b: min(b, max(a, v)), "K": k})   # noqa: E731,S307
        out = []
        for i in range(t0, t1):
            g = next(g for g in segs if g.start <= i * F < g.end)
            sp = todo.get(g.wait)
            z = 1.0 if sp is None else ev(sp["track"][0], (g.src_in + i * F - g.start - sp["at"]) // F)
            fn = next((f for a, b, f in live if a <= i * F < b), None)
            self.assertAlmostEqual(z, fn(i * F)[0] if fn else 1.0, 5)                                # 바로 보기와 만든 조각이 같다
            if sp:                                                                                   # 재료 화면의 자리도 맞는지
                base = next(b for b in resolve.video_segments(tl, cached=seam) if b.start <= i * F < b.end)
                self.assertEqual((base.kind == "cache", base.src_in + i * F - base.start), (sp["base"][0] == "cache", g.src_in + i * F - g.start))
            out.append(round(z, 3))
        return out

    def look_all(self, tl, cached):
        from nfcore import punch
        from types import SimpleNamespace as N
        by = {c.media: N(dur=600 * F, size=(1920, 1080)) for _, c in tl.clips() if c.media}
        return punch.apply(tl, resolve.video_segments(tl, cached=cached), {}, by, (1920, 1080), cached=cached)

    def test_split_inside_zone(self):
        """컷 연결 처리 구간 안에서 '나누고 뒤를 확대' → 나눈 바로 그 자리부터 커진다."""
        tl = self.joined(pre=4, post=36)
        tl = ops.cut_punch(tl, vclips(tl)[1].id, 138 * F, 1.2)
        self.assertEqual(self.zooms(tl, 110, 170), [1.0] * 28 + [1.2] * 32)

    def test_zone_stops_where_clip_ends(self):
        """컷 연결 바로 뒤를 지우거나 다듬으면 지운 화면이 남지 않는다. 나누기만 하면 그대로 이어진다."""
        seam = lambda k: k.startswith("seam")                                                        # noqa: E731
        span = lambda t: [(g.start // F, g.end // F) for g in resolve.video_segments(t, cached=seam) if g.kind == "cache"]    # noqa: E731
        tl = self.joined(pre=20, post=36, n=3)
        a, b, c = vclips(tl)
        self.assertEqual(span(tl), [(100, 156)])
        cut = ops.split(tl, 138 * F)
        self.assertEqual(span(cut), [(100, 156)])
        self.assertEqual(span(ops.delete_clips(cut, [vclips(cut)[2].id])), [(100, 138)])
        gone = ops.ripple_delete_clips(cut, [vclips(cut)[2].id])
        self.assertEqual(span(gone), [(100, 138)])
        self.assertEqual(next(g for g in resolve.video_segments(gone, cached=seam) if g.start == 138 * F).ref, c.media)
        self.assertEqual(span(ops.trim(tl, b.id, "out", 130 * F)), [(100, 130)])
        left = ops.split(tl, 110 * F)
        left = ops.delete_clips(left, [vclips(left)[0].id])
        self.assertEqual(span(left), [(110, 156)])
        self.assertEqual(next(g for g in resolve.video_segments(left, cached=seam) if g.kind == "cache").src_in // F, 10)

    def test_image_stays_over_join(self):
        """위에 얹은 이미지는 컷 연결 처리 구간에서도 남고, 밑 영상만 처리한 화면으로 바뀐다."""
        from nfcore.model import Clip, Track
        tl = self.joined(pre=4, post=36)
        im = Clip(id="im", start=130 * F, dur=60 * F, media="pic", src_in=0)
        tl = replace(tl, tracks=tl.tracks + (Track("v9", "video", clips=(im,)),))
        segs = resolve.video_segments(tl, cached=lambda k: k.startswith("seam"), images=frozenset(["pic"]))
        self.assertEqual([(g.kind, g.start // F, g.end // F, g.src_in // F, (g.under[1] // F, g.under[2]) if g.under else None) for g in segs],
                         [("media", 0, 116, 0, None), ("cache", 116, 130, 0, None), ("comp", 130, 156, 10, (14, False)), ("comp", 156, 190, 36, None), ("media", 190, 240, 70, None)])

    def test_edits_do_not_render_again(self):
        """자르고 다듬고 옮겨도 같은 조각을 쓴다. 색을 맞춘 화면의 열쇠·컷 연결 처리 열쇠도 그대로."""
        tl0 = editor(2).timeline
        a, b = vclips(tl0)
        tl = ops.set_punch(tl0, a.id, mode="in", z=1.3)
        _, t0, _ = self.look(tl)
        self.assertEqual(len(t0), 1)
        for new in (ops.split(tl, 60 * F), ops.trim(tl, a.id, "out", 90 * F), ops.drag_clips(tl, [a.id], 500 * F)):
            self.assertEqual(set(self.look(new)[1]), set(t0))
        self.assertEqual(resolve.fx_key("s", vclips(tl)[0].fx), None)
        segs, _, live = self.look(tl, have=tuple(t0))
        self.assertEqual((segs[0].kind, segs[0].ref in t0, live), ("cache", True, []))
        self.assertEqual(segs[1].kind, "media")
        self.assertEqual(self.look(tl0)[1:], ({}, []))

    def test_long_clip_in_pieces(self):
        tl = editor(1, 550).timeline
        c = vclips(tl)[0]
        tl = ops.set_punch(tl, c.id, mode="hold", z=1.2)
        segs, todo, _ = self.look(tl)
        self.assertEqual([g.dur // F for g in segs], [240, 240, 70])                               # 10초씩
        self.assertEqual(sum(g.dur for g in segs), 550 * F)
        self.assertEqual([v["at"] // F for v in todo.values()], [0, 240, 480])

    def test_ops(self):
        ed = editor(2)
        a, b = vclips(ed.timeline)
        ed.do("set_punch", clip_id=a.id, mode="in", z=1.3, x=.2, y=1.4)
        p = vclips(ed.timeline)[0].fx[0].p
        self.assertEqual((p["z0"], p["z1"], p["x"], p["y"], p["b"] - p["a"]), (1.0, 1.3, .2, 1.0, a.dur))
        ed.do("set_punch", clip_id=a.id, z1=9)
        self.assertEqual(vclips(ed.timeline)[0].fx[0].p["z1"], ops.PUNCH_MAX)
        ed.do("set_punch", clip_id=a.id, z0=1, z1=1)                                               # 100% → 효과가 없어진다
        self.assertEqual(vclips(ed.timeline)[0].fx, ())
        ed.do("cut_punch", clip_id=a.id, t=60 * F, z=1.2, x=.5, y=.3)
        x, y, _ = vclips(ed.timeline)
        self.assertEqual((x.fx, y.fx[0].p["z0"], y.start // F), ((), 1.2, 60))
        self.assertEqual([c.start // F for c in aclips(ed.timeline)], [0, 60, 120])                # 소리도 함께 나뉜다
        ed.undo()
        self.assertEqual(len(vclips(ed.timeline)), 2)
        with self.assertRaises(ops.EditError):
            ops.set_punch(ed.timeline, aclips(ed.timeline)[0].id, z=1.2)

    def test_late_preview_is_dropped(self):
        """막대를 놓은 뒤 늦게 도착한 미리 보기 요청이 기록한 값을 가리지 않는다."""
        from nfcedit.api import Api
        a = Api(tempfile.mkdtemp())
        a._ed.history = History(editor(1).project)
        a._schedule_reload = a._changed = lambda *x, **k: {}
        cid = vclips(a._ed.timeline)[0].id
        v = {"z0": 1.3, "z1": 1.3, "x": .5, "y": .5, "ease": False}
        a.punch_try(cid, v, 5)
        self.assertEqual(a._punch.trying[cid]["z0"], 1.3)
        a.punch_set(cid, {"z0": 1.4, "z1": 1.4}, 7)
        a.punch_try(cid, v, 6)
        self.assertEqual((a._punch.trying, vclips(a._ed.timeline)[0].fx[0].p["z0"]), ({}, 1.4))

    def test_trying_does_not_render(self):
        tl = editor(1).timeline
        c = vclips(tl)[0]
        segs, todo, live = self.look(tl, attempt={c.id: ops.punch_params(c, mode="hold", z=1.5)})
        self.assertEqual((segs[0].kind, todo, round(live[0][2](0)[0], 3)), ("media", {}, 1.5))


class TrimCutTest(unittest.TestCase):
    """중간본 49: 트림 화면."""

    def test_trim_cut(self):
        ed = editor(3)
        ed.do("trim_cut", left=vclips(ed.timeline)[0].id, right=vclips(ed.timeline)[1].id, a_end=110 * F, media_dur=ed.media_dur())
        pos = lambda cs: [(c.start // F, c.dur // F, c.src_in // F) for c in cs]                       # noqa: E731
        self.assertEqual(pos(vclips(ed.timeline)), [(0, 110, 0), (110, 120, 0), (230, 120, 0)])
        self.assertEqual(pos(aclips(ed.timeline)), pos(vclips(ed.timeline)))                            # 소리도 함께
        a, b, _ = vclips(ed.timeline)
        ed.do("trim_cut", left=a.id, right=b.id, b_start=7 * F, media_dur=ed.media_dur())
        self.assertEqual(pos(vclips(ed.timeline)), [(0, 110, 0), (110, 113, 7), (223, 120, 0)])
        ed.do("trim_cut", left=a.id, right=b.id, a_end=115 * F, b_start=12 * F, media_dur=ed.media_dur())   # 컷 자리만
        self.assertEqual(pos(vclips(ed.timeline)), [(0, 115, 0), (115, 108, 12), (223, 120, 0)])
        ed.do("trim_cut", left=a.id, right=b.id, a_end=100 * F, b_start=-3 * F, media_dur=ed.media_dur())   # 뒤 컷은 12프레임까지만 → 앞도 12
        self.assertEqual(pos(vclips(ed.timeline)), [(0, 103, 0), (103, 120, 0), (223, 120, 0)])
        ed.do("trim_cut", left=a.id, right=b.id, a_end=999 * F, media_dur=ed.media_dur())                  # 소재 끝까지만
        self.assertEqual(pos(vclips(ed.timeline))[0], (0, 120, 0))
        ed.do("trim_cut", left=a.id, right=b.id, a_end=-5 * F, media_dur=ed.media_dur())                   # 한 프레임은 남는다
        self.assertEqual(pos(vclips(ed.timeline))[0], (0, 1, 0))
        rev = ed.history.rev
        ed.do("trim_cut", left=a.id, right=b.id, b_start=-1 * F, media_dur=ed.media_dur())                 # 더 갈 수 없으면 기록하지 않는다
        self.assertEqual(ed.history.rev, rev)

    def test_join_comes_back(self):
        """다듬으면 컷 연결 처리가 꺼지고, 원래 자리로 돌리면 다시 켜진다."""
        tl = PunchTest.joined(None, n=3)
        a, b, _ = vclips(tl)
        x = ops.trim_cut(tl, a.id, b.id, a_end=118 * F)
        live = lambda t: any(g.kind == "cache" for g in resolve.video_segments(t, cached=lambda k: k.startswith("seam")))      # noqa: E731
        self.assertEqual((live(tl), live(x), live(ops.trim_cut(x, a.id, b.id, a_end=120 * F))), (True, False, True))


class SoundJoinTest(unittest.TestCase):
    """중간본 49: 소리 잇기 · 음량 고르게."""

    def setUp(self):
        self.ed = ed = editor(3)
        a, b, _ = vclips(ed.timeline)
        self.p = dict(left=a.id, right=b.id)
        self.md = ed.media_dur()
        self.a = lambda: [(c.start // F, c.dur // F, c.src_in // F) for c in aclips(ed.timeline)]
        self.v = lambda: [(c.start // F, c.dur // F, c.src_in // F) for c in vclips(ed.timeline)]

    def do(self, op, **k): self.ed.do(op, media_dur=self.md, **self.p, **k)

    def test_nothing_left(self):
        """생성한 영상을 끝까지 다 썼으면 넘길 소리가 없다 → 화면을 줄여서 넘긴다."""
        self.assertEqual(ops.sound_room(self.ed.timeline, **self.p, media_dur=self.md), (0, 0))
        rev = self.ed.history.rev
        self.do("sound_cut", off=12 * F)
        self.assertEqual(self.ed.history.rev, rev)
        self.do("sound_pull", d=12 * F)
        self.assertEqual(self.v(), [(0, 108, 0), (108, 120, 0), (228, 120, 0)])
        self.assertEqual(self.a(), [(0, 120, 0), (120, 108, 12), (228, 120, 0)])         # 앞 소리는 끝까지, 뒤 소리는 화면과 맞는 채
        self.ed.undo()
        self.do("sound_pull", d=-12 * F)
        self.assertEqual(self.v(), [(0, 120, 0), (120, 108, 12), (228, 120, 0)])
        self.assertEqual(self.a(), [(0, 108, 0), (108, 120, 0), (228, 120, 0)])

    def test_move_and_trim(self):
        self.do("trim_cut", a_end=100 * F, b_start=None)
        self.do("trim_cut", b_start=10 * F)
        self.assertEqual(ops.sound_room(self.ed.timeline, **self.p, media_dur=self.md), (10 * F, 20 * F))
        v = self.v()
        self.do("sound_cut", off=8 * F)
        self.assertEqual((self.v(), self.a()[:2]), (v, [(0, 108, 0), (108, 102, 18)]))
        self.assertEqual(ops.sound_room(self.ed.timeline, **self.p, media_dur=self.md), (10 * F, 20 * F))   # 옮긴 뒤에도 같은 자리 기준
        x = next(s for s in self.ed.timeline.seams if s.kind == "xfade" and s.left == aclips(self.ed.timeline)[0].id)
        self.assertTrue(x.pre and x.post)
        self.do("sound_cut", off=-99 * F)                                                 # 있는 데까지만
        self.assertEqual(self.a()[:2], [(0, 90, 0), (90, 120, 0)])
        self.do("sound_cut", off=5 * F)
        self.do("trim_cut", a_end=97 * F)                                                 # 소리를 넘긴 채로 다듬기: 소리는 이어진 채
        self.assertEqual(self.v()[:2], [(0, 97, 0), (97, 110, 10)])
        self.assertEqual(self.a()[:2], [(0, 102, 0), (102, 105, 15)])
        ops.check(self.ed.timeline, self.md)
        self.do("sound_cut", off=0)
        self.assertEqual(self.a(), self.v())

    def test_random_edits_stay_in_sync(self):
        import random
        r = random.Random(7)
        for _ in range(400):
            op = r.choice(("trim_cut", "sound_cut", "sound_pull", "undo"))
            tl = self.ed.timeline
            a, b = tl.find(self.p["left"])[1], tl.find(self.p["right"])[1]
            if op == "undo":
                self.ed.undo()
                if len(vclips(self.ed.timeline)) < 3:
                    self.ed.redo()
            elif op == "trim_cut":
                self.do(op, a_end=a.src_in + a.dur + r.randint(-9, 9) * F if r.random() < .6 else None, b_start=b.src_in + r.randint(-9, 9) * F if r.random() < .6 else None)
            else:
                self.do(op, **{"off" if op == "sound_cut" else "d": r.randint(-20, 20) * F})
            tl = self.ed.timeline
            ops.check(tl, self.md)
            for v, s in zip(vclips(tl), aclips(tl)):
                self.assertEqual(v.start - v.src_in, s.start - s.src_in)                   # 어느 때나 화면과 소리가 맞는다
            for x, y in zip(aclips(tl), aclips(tl)[1:]):
                self.assertEqual(x.end, y.start)
            for x, y in zip(vclips(tl), vclips(tl)[1:]):
                self.assertEqual(x.end, y.start)

    def test_level_advice(self):
        import numpy as np
        from nfcedit import leveldesk as L
        n = 16000 * 5
        rng = np.random.default_rng(1)
        air = rng.normal(0, .01, n).astype(np.float32)
        talk = air.copy()
        talk[16000:32000] += .3 * np.sin(np.arange(16000) * .06)
        m = lambda x: L.measure(x)                                                        # noqa: E731
        self.assertAlmostEqual(m(air * 2)["lufs"] - m(air)["lufs"], 6.02, 1)
        rows = [dict(id=i, **m(x)) for i, x in (("t1", talk), ("t2", talk * .5), ("t3", talk), ("a1", air), ("a2", air * 1.05), ("a3", air * .4), ("z", air * 0))]
        got = {r["id"]: (r["kind"], r["d"]) for r in L.advise(rows)}
        self.assertEqual({k: v[0] for k, v in got.items()}, {"t1": "act", "t2": "act", "t3": "act", "a1": "amb", "a2": "amb", "a3": "amb", "z": "none"})
        self.assertAlmostEqual(got["t2"][1], 6.0, 1)
        self.assertAlmostEqual(got["a3"][1], 8.0, 1)
        self.assertEqual((got["t1"][1], got["a1"][1], got["a2"][1], got["z"][1]), (0, 0, 0, 0))   # 1dB보다 작은 차이는 그대로
        loud = L.advise([dict(id="p", lufs=-30.0, spread=20, peak=-3.0), dict(id="q", lufs=-20.0, spread=20, peak=-2.0)], ref="q")
        self.assertEqual(loud[0]["d"], 2.0)                                               # 찢어지지 않는 데까지만


class SharpOnceTest(unittest.TestCase):
    """중간본 47: 이어짐 + 선명도 맞춤 — 선명도까지 정한 뒤에 화면을 만들어, 같은 화면을 두 번 만들지 않는다."""

    def setup(self, gain, need=True):
        from nfcedit.api import Api
        a = Api(tempfile.mkdtemp())
        self.made, q = [], []
        ed = editor(3)
        a._ed.history = History(ed.project)
        d = a._seams
        d.auto = False
        a._changed_async = a._push_jobs = lambda *x: None
        a._q.add = lambda kind, fn, **k: q.append((kind, fn, k)) or type("J", (), {})()
        fx = Fx("color_match", ops.SEAM_MATCH, p={"ck": "c-1", "strength": 0.0, "sharp": 1.0}) if gain else None

        def sharp(tl, pair, ctx):
            if gain == "error":
                raise RuntimeError("시험")
            self.assertEqual(tl.find(pair[1])[1].src_in, 6 * F)               # 다시 자른 뒤 클립으로 잰다
            return fx
        d._sharp_fx = sharp

        def needed(p, tl, pair):
            has = any(x.id == ops.SEAM_MATCH for x in tl.find(pair[1])[1].fx)
            return [("색감 화면", lambda ctx: self.made.append(has))] if need else []
        d._needed = needed
        x, y, _ = vclips(a._ed.timeline)
        pair, rg = (x.id, y.id), ((x.src_in, x.src_in + x.dur), (y.src_in, y.src_in + y.dur))
        d.sharp_req[pair] = True
        d.sharp_wait.add(pair)
        dec = {"method": "hold", "a_end": 110 * F, "b_start": 6 * F, "pre": 2 * F, "post": 2 * F, "grade": {"gk": "g"}, "fit": None,
               "p": {"orig": rg[0] + rg[1], "method": "hold"}, "info": {}}
        return a, d, pair, dec, rg, q

    def run_job(self, a, d, q):
        kind, fn, _ = q.pop()
        self.assertEqual(kind, "seamprep")
        ctx = type("C", (), {"progress": lambda *x: None, "check": lambda *x: None})()
        d.on_done(type("J", (), {"kind": kind, "result": fn(ctx)})())

    def test_measured_before_rendering(self):
        a, d, pair, dec, rg, q = self.setup(True)
        before = a._ed.project
        d._prepare(pair, dec, rg)
        self.assertEqual(len(q), 1)
        self.assertEqual(a._ed.project, before)                               # 다 만들 때까지 타임라인은 그대로
        self.run_job(a, d, q)
        self.assertEqual(self.made, [True])                                   # 선명도가 든 모습으로 한 번만
        self.assertEqual([x.id for x in vclips(a._ed.timeline)[1].fx], [ops.SEAM_GRADE, ops.SEAM_MATCH])
        self.assertEqual((q, d.sharp_wait, d.sharp_req), ([], set(), {}))
        a._ed.undo()
        self.assertEqual(a._ed.project, before)                               # 되돌리기 한 번

    def test_measured_even_if_nothing_to_render(self):
        a, d, pair, dec, rg, q = self.setup(True, need=False)
        d._prepare(pair, dec, rg)
        self.run_job(a, d, q)
        self.assertIn(ops.SEAM_MATCH, [x.id for x in vclips(a._ed.timeline)[1].fx])

    def test_no_difference_or_failure_keeps_the_join(self):
        for gain in (None, "error"):
            a, d, pair, dec, rg, q = self.setup(gain)
            d._prepare(pair, dec, rg)
            self.run_job(a, d, q)
            self.assertEqual(self.made, [False])
            self.assertEqual([x.id for x in vclips(a._ed.timeline)[1].fx], [ops.SEAM_GRADE])
            self.assertEqual((d.sharp_wait, d.sharp_req), (set(), {}))


class LongVideoTest(unittest.TestCase):
    """중간본 45: 긴 영상 — 불러오기가 검사를 기다리지 않고, 24fps로 정리한 화면이 끝까지 소리와 맞는다."""

    def test_length_is_known_before_the_check(self):
        from nfc import cadence as c
        self.assertEqual(c.target({"vdur": 120.0, "duration": 120.02}), 2880)
        self.assertEqual(c.target({"vdur": 10.0667, "duration": 10.08}), 241)
        self.assertEqual(c.target({"duration": 5.0}), 120)

    def test_missed_or_extra_copies_do_not_drift(self):
        import numpy as np
        from nfc import cadence as c
        rng = np.random.default_rng(2)
        n = 3600
        d = rng.uniform(4, 6, n - 1)
        real = [j for j in range(4, n, 5)]                           # 진짜 복사 프레임: 다섯 장마다
        d[[j - 1 for j in real]] = .1
        lost = set(real[100:140]) | set(real[400:430])               # 멈춘 화면이라 못 찾은 것
        keep = [j for j in range(n) if j not in set(real) - lost]
        self.assertFalse(c._in_time(keep, n, 2880))
        self.assertTrue(c._in_time([j for j in range(n) if j not in set(real)], n, 2880))
        for found in ([j for j in real if j not in lost], sorted(set(real) | set(range(1001, 1200, 5)))):
            out = c._even_drop(d, found, n, 2880)
            self.assertEqual(len(out), 2880)
            self.assertTrue(c._in_time(out, n, 2880))
            self.assertEqual(sorted(set(out)), out)
        self.assertEqual(c._even_drop(d, real, n, 2880), [j for j in range(n) if j not in set(real)])      # 다 찾았으면 그대로

    def test_uneven_times_follow_the_clock(self):
        import numpy as np
        from nfc import cadence as c
        ts = np.array([j / 30 for j in range(900) if j % 7 != 3])
        out = c._by_time(list(ts), 700)
        self.assertEqual(len(out), 700)
        self.assertLess(np.abs(ts[out] - np.arange(700) / 24).max(), .035)

    def test_joined_file_is_not_uneven(self):
        import numpy as np
        from nfc import cadence as c
        t = np.arange(3600) / 30
        self.assertFalse(c._irregular(t + .02 * (np.arange(3600) // 900), 30))         # 네 개를 이어 0.06초 밀림
        self.assertTrue(c._irregular([j / 30 for j in range(900) if j % 7 != 3], 30))
        self.assertTrue(c._irregular(t + .1 * (np.arange(3600) // 900), 30))           # 많이 밀렸으면 시각대로

    def test_header_count_only_when_it_fits(self):
        from nfc import io
        v = {"nb_frames": "150", "avg_frame_rate": "30/1", "duration": "5.0", "start_time": "0.0"}
        self.assertEqual(io._fast_count(v, 5.0), 150)
        self.assertIsNone(io._fast_count(dict(v, duration="4.0"), 4.0))      # 앞을 숨긴 파일 등: 풀어서 센다
        self.assertIsNone(io._fast_count({"avg_frame_rate": "30/1"}, 5.0))

    def test_note_added_later_is_not_an_edit(self):
        """검사 결과는 되돌리기 단계를 늘리지 않고, 되돌린 뒤에도 남는다."""
        from dataclasses import replace
        ed = Editor(new_project("t"))
        ed.add_media(Media(id="m1", path="1.mp4", dur=5 * TPS, sig="s1"))
        V = next(c for t, c in ed.timeline.clips() if t.kind == "video")
        ed.do("split", t=2 * TPS)
        rev, n = ed.history.rev, len(ed.history._past)
        ed.history.patch(lambda p: replace(p, media=tuple(replace(m, conform={"type": "drop"}) for m in p.media)))
        self.assertEqual((ed.history.rev, len(ed.history._past)), (rev, n))
        ed.undo()
        self.assertEqual(ed.project.media[0].conform, {"type": "drop"})
        self.assertEqual(ed.timeline.find(V.id)[1].dur, 5 * TPS)

    def test_short_clips_keep_their_copies(self):
        """짧은 보통 컷은 예전 사본을 그대로 쓰고(이름표 같음), 긴 영상·들쭉날쭉한 영상만 새로 만든다."""
        from nfcedit import prep
        f = lambda dur, fps: prep._long(Media(id="m", path="a", dur=int(dur * TPS), fps=fps, sig="s"))      # noqa: E731
        self.assertFalse(f(10, (30, 1)))
        self.assertFalse(f(5, (30000, 1001)))
        self.assertTrue(f(120, (30, 1)))
        self.assertTrue(f(10, (23130, 899)))


class SeamLookTest(unittest.TestCase):
    """중간본 33: 컷에서 한 장 사이에 툭 바뀌는 것 잡기 · 겹치기 카메라 따라가기 · 질감 맞춤."""

    def test_spike_caught_even_when_camera_moves_after_cut(self):
        import numpy as np
        from nfcedit import seamscore as sc
        rng = np.random.default_rng(1)
        base = rng.integers(40, 200, (270, 480)).astype(np.uint8)
        frames, g = [], base.astype(np.float32)
        for i in range(60):                 # 0.3쯤의 잔 움직임 → 30장에서 툭 바뀜 → 40장부터 카메라가 크게 움직임
            g = g + rng.normal(0, 1.2, g.shape)
            if i == 30:
                g = g + rng.normal(0, 14, g.shape)
            if i >= 40:
                g = np.roll(g, 3 + (i - 40), axis=1)
            frames.append(np.clip(g, 0, 255).astype(np.uint8))
        chk = sc.check(frames, 30, 30, cut=30)
        self.assertGreater(chk["spike"], sc.SPIKE_X)
        self.assertFalse(chk["pass"])
        smooth = [np.clip(np.roll(base.astype(np.float32), i * 2, axis=1), 0, 255).astype(np.uint8) for i in range(60)]
        self.assertTrue(sc.check(smooth, 30, 30, cut=30)["pass"])      # 고른 움직임은 툭 튐이 아님

    def test_follow_transform_and_soft(self):
        import cv2
        import numpy as np
        from nfc import follow
        rng = np.random.default_rng(2)
        img = np.full((1080, 1920, 3), 90, np.uint8)
        for _ in range(400):                                            # 모서리가 많은 장면 (카메라 움직임 찾기용)
            x, y = int(rng.integers(0, 1900)), int(rng.integers(0, 1060))
            c = tuple(int(v) for v in rng.integers(0, 255, 3))
            cv2.rectangle(img, (x, y), (x + int(rng.integers(8, 60)), y + int(rng.integers(8, 60))), c, -1)
        M0 = cv2.getRotationMatrix2D((960, 540), 0.4, 1.06)
        moved = cv2.warpAffine(img, M0, (1920, 1080), borderMode=cv2.BORDER_REFLECT)
        M = follow.transform(img, moved)
        self.assertIsNotNone(M)
        self.assertAlmostEqual(float(np.hypot(M[0, 0], M[1, 0])), 1.06, delta=0.01)
        self.assertIsNotNone(follow.is_camera(img, moved))
        soft = cv2.GaussianBlur(img, (0, 0), 1.5)
        self.assertGreater(follow.soft_sigma(img, soft), 0.5)
        self.assertEqual(follow.soft_sigma(img, img), 0.0)
        edge = img.copy(); edge[0] = 0
        w = follow.warp(edge, M0)
        self.assertGreater(int(w[:2].min()), 0)                         # 맨 가장자리 어두운 줄이 선으로 안 보이게


class SeamPickTest(unittest.TestCase):
    """이음새 정확도 (중간본 57): 두 겹 검사 · 애매한 자리 고르기 · 기록 · 끝을 자르면 맞는 자리."""

    @staticmethod
    def v(key, total, ok=True, a=100, b=10, **kw):
        ck = {"pass": ok, "peak": kw.pop("peak", 1.0), "spike": kw.pop("spike", 0.0)}
        if "ghost" in kw:
            ck["ghost"] = kw.pop("ghost")
        return dict({"key": key, "label": key, "score": {"total": total}, "check": ck, "where": "", "dec": {"a_end": a, "b_start": b, "pre": 0, "post": 0}}, **kw)

    def judge(self, *vs):
        from nfcedit import seampick
        from nfcedit.seams import SeamDesk
        from unittest import mock
        with mock.patch("nfcedit.seamscore.describe", return_value=""):
            for v in vs:
                v.setdefault("opts", {})
                v["check"].setdefault("ratio", 1.0)
            ms = SeamDesk._ranking(list(vs))
        return seampick.judge(list(vs), ms), ms

    def test_two_layers(self):
        """어긋난 두 장은 넓게 다르고, 같은 두 장은 0. 넓으면 두 겹, 짧은 디졸브는 조금 더 봐준다."""
        import numpy as np
        from nfcedit import seamscore as sc
        a = np.full((270, 480), 90, np.uint8)
        a[60:220, 180:300] = 200
        b = np.roll(a, 30, axis=1)
        self.assertEqual(sc.apart(a, a), 0)
        self.assertGreater(sc.apart(a, b), 6)
        self.assertEqual(sc.apart(a, np.clip(a.astype(int) + 12, 0, 255).astype(np.uint8)), 0)      # 밝기만 다른 것은 두 겹이 아님
        self.assertTrue(sc.ghosted({"area": 10.9, "n": 16}))
        self.assertFalse(sc.ghosted({"area": .5, "n": 16}))
        self.assertFalse(sc.ghosted({"area": 5, "n": 4}))
        self.assertFalse(sc.ghosted(None))

    def test_ghost_never_first(self):
        (why, show), ms = self.judge(self.v("overlap", .1, ok=False, ghost=11.0), self.v("morph", 1.5, a=90))
        self.assertEqual(ms[0]["key"], "morph")
        self.assertEqual((why, show), ("", [1]))
        self.assertIn("두 겹", ms[1]["why"])

    def test_sure_is_not_asked(self):
        self.assertEqual(self.judge(self.v("cut", .1), self.v("morph", .2, a=90))[0][0], "")
        self.assertEqual(self.judge(self.v("overlap", .2), self.v("cut", 1.5, ok=False, peak=3.3, spike=8))[0][0], "")       # 눈에 띄게 튀는 것은 후보가 아님

    def test_differ_and_close(self):
        (why, show), _ = self.judge(self.v("dissolve", 2.3), self.v("cut", .5, ok=False, peak=1.8, spike=3.2))
        self.assertEqual((why, show), ("differ", [0, 1]))
        (why, show), _ = self.judge(self.v("dissolve", 1.4), self.v("morph", 1.5, a=90), self.v("overlap", 6.0))
        self.assertEqual((why, set(show)), ("close", {0, 1}))                    # 크게 못한 것은 보여 주지 않음
        (why, show), _ = self.judge(self.v("cut", .55, more=True, rank=3, b=20), self.v("cut", .66, ok=False, peak=1.8, spike=3.5))
        self.assertEqual((why, show[0]), ("close", 0))

    def test_almost_and_none(self):
        (why, show), ms = self.judge(self.v("cut", .8, ok=False, peak=1.9, spike=3), self.v("plain", 9, ok=False))
        self.assertEqual((why, show, ms[0]["ok"]), ("almost", [0], False))
        self.assertEqual(self.judge(self.v("cut", 8, ok=False, peak=9, spike=20), self.v("plain", 9, ok=False))[0], ("", []))

    def test_spoken_goes_back(self):
        _, ms = self.judge(self.v("cut", .5, spoken=True), self.v("cut", .7, a=90))
        self.assertEqual(ms[0]["vi"], 1)

    def test_notes(self):
        """고른 것이 화면·잰 값·답 한 벌로 남고, 오래된 영상만 치운다."""
        import tempfile
        from nfcedit import seampick
        d = tempfile.mkdtemp()
        clip = os.path.join(d, "x-0.mp4")
        with open(clip, "wb") as f:
            f.write(b"1")
        n = seampick.Notes(d)
        res = {"variants": [dict(self.v("cut", 1), label="ㄱ")], "cands": [], "kind": {}}
        for _ in range(3):
            n.add("pick", 11, ["a", "b"], ["a.mp4", "b.mp4"], [0, 1, 2, 3], res, 0, rec=0, shown=[0], clips={0: clip})
        with open(os.path.join(d, "labels", "picks.jsonl"), encoding="utf-8") as f:
            text = f.read()
        rows = [json.loads(x) for x in text.splitlines()]
        self.assertEqual([r["vi"] for r in rows], [0, 0, 0])
        self.assertEqual(len({r["clips"] for r in rows}), 3)
        self.assertNotIn(d, text)         # 경로는 남기지 않음

    def test_fit_end(self):
        """끝으로 갈수록 커지는 영상: 덜 커진 자리에서 끝내면 맞는다."""
        from nfcedit import regendesk as d
        from unittest import mock
        s = {0: 1.024, 1: 1.018, 2: 1.012, 3: 1.004, 4: 1.0035, 5: 1.0}
        with mock.patch.object(d, "match", lambda a, b: {"s": s[a], "dx": 0, "dy": 0, "n": 50}), mock.patch.object(d.seamfit, "estimate", lambda *a: None):
            j = d.fit_end([0, 1, 2, 3, 4, 5], 9)
            self.assertEqual(j["st"], "jump")
            self.assertLessEqual(d.off_by({"s": s[j["cut"]], "dx": 0, "dy": 0}), 1)
            self.assertIsNone(d.fit_end([5, 4], 9)["cut"])                       # 이미 맞으면 자르지 않음

    def test_where(self):
        from nfcedit import seampick
        v = {"dec": {"a_end": int(3.5 * TPS), "b_start": int(.25 * TPS)}}
        self.assertEqual(seampick.where(v, [0, 4 * TPS], [0, 9]), "앞 영상 끝 0.50초, 뒤 영상 앞 0.25초를 자름")
        self.assertEqual(seampick.where({"dec": {"a_end": 4 * TPS, "b_start": 0}}, [0, 4 * TPS], [0, 9]), "자르지 않음")


class SeamShotTest(unittest.TestCase):
    """장면이 바뀌는 자리에서 잇기 · 생긴 카메라 움직임 · 직접 눌러 볼 때 후보 채우기 (중간본 58-1)."""

    @staticmethod
    def scene(seed, soft=9):
        import cv2
        import numpy as np
        x = np.random.default_rng(seed).integers(0, 255, (270, 480, 3), dtype=np.uint8)
        x = cv2.GaussianBlur(x, (0, 0), soft).astype(np.float32)
        return np.clip((x - x.mean()) * (50 / x.std()) + 120, 0, 255).astype(np.uint8)

    def seam(self, b_turn=20, a_turn=None, move=False, n=60):
        """앞: 장면 S. 뒤: 살짝 다르게 다시 그린 S 가 b_turn 장 이어지다 다른 장면."""
        import cv2
        import numpy as np
        S, T, U = self.scene(1), self.scene(2), self.scene(3)
        S2 = cv2.addWeighted(S, .93, self.scene(4), .07, 0)
        slide = lambda i: np.roll(S2, i * 9, axis=1) if move else S2      # noqa: E731
        A = [U if a_turn is not None and i < n - a_turn else S for i in range(n)]
        B = [slide(i) if i < b_turn else T for i in range(n)]
        return A, B

    def find(self, A, B):
        from nfcedit import seamshot
        return seamshot.find(lambda i: A[i], len(A), lambda i: B[i], len(B))

    def test_repeat_then_turn(self):
        t, = self.find(*self.seam(20))
        self.assertEqual((t["side"], t["a_len"], t["b_from"], t["drop"], t["still"]), ("b", 60, 20, 20, True))

    def test_front_clip_side_and_order(self):
        t = self.find(*self.seam(30, a_turn=14))
        self.assertEqual([(x["side"], x["a_len"], x["b_from"], x["drop"]) for x in t], [("a", 46, 0, 14), ("b", 60, 30, 30)])      # 빼는 것이 짧은 것부터

    def test_not_a_place(self):
        A, B = self.seam(20)
        self.assertEqual(self.find(A, [self.scene(7)] * 60), [])      # 처음부터 다른 장면
        self.assertEqual(self.find(A, [B[0]] * 60), [])                # 전환이 없음
        self.assertEqual(self.find(*self.seam(50)), [])                # 전환이 너무 멀다
        self.assertEqual(self.find(*self.seam(20, n=26)), [])          # 전환 뒤에 남는 것이 거의 없음

    def test_new_action_is_not_auto(self):
        t = self.find(*self.seam(20, move=True))
        self.assertTrue(t and not t[0]["still"])

    def test_drift(self):
        import cv2
        import numpy as np
        from nfcedit import seamscore as sc
        S = cv2.resize(self.scene(5, 2.5), (960, 540), interpolation=cv2.INTER_CUBIC)

        def zoom(k, dx=0):
            return cv2.warpAffine(S, np.float32([[k, 0, 480 * (1 - k) + dx], [0, k, 270 * (1 - k)]]), (960, 540), borderMode=cv2.BORDER_REFLECT)
        d = sc.drift(S, zoom(.984, 6), S, S, S, S, 24, 0.0)          # 멈춘 화면이 1초 동안 1.6% 물러남
        self.assertGreater(d["px"], 12); self.assertGreater(d["pen"], .8)
        self.assertLess(sc.drift(S, S, S, S, S, S, 24, 0.0)["px"], 1)
        e = sc.drift(S, zoom(.984, 6), S, S, S, S, 24, 9.0)            # 원래 카메라가 크게 움직이는 화면이면 묻힌다
        self.assertEqual(e["pen"], 0)
        self.assertLess(sc.drift(S, zoom(.97), S, zoom(.97), S, S, 24, 0.0)["pen"], .05)      # 원본에 있던 움직임은 빼고 잰다
        self.assertIsNone(sc.drift(np.zeros_like(S), np.zeros_like(S), S, S, S, S, 24, 0.0))

    def test_fill(self):
        from nfcedit import seampick
        v = SeamPickTest.v
        vs = [v("shot", .8), v("cut", 28, ok=False, peak=9, spike=9), v("cut", 31, ok=False, a=90, peak=9), v("hardcut", 34, ok=False), v("plain", 35, ok=False)]
        ms = [{"vi": i} for i in range(5)]
        self.assertEqual(seampick.fill([0], vs, ms, lambda i: True), [0, 1, 3])
        self.assertEqual(seampick.fill([0], vs, ms, lambda i: i < 3), [0, 1, 2])      # 영상이 없는 것은 빼고, 자리가 다른 것으로
        self.assertEqual(seampick.fill([], vs, ms, lambda i: True, {"hardcut": True}), [])
        self.assertIn("추천보다 많이 어색함", seampick.note(vs[1], vs[0]))
        self.assertIn("되풀이된 부분을 빼고", seampick.note(vs[0], vs[0]))

    def test_watch_only_new(self):
        import types
        from nfcedit import seams
        d = types.SimpleNamespace(watch=set(), announce=False, _table_told=1, _kinds_at=1, boundaries=lambda tl, by: [(types.SimpleNamespace(id=x), types.SimpleNamespace(id=y)) for x, y in (("a", "b"), ("b", "n"), ("n", "c"), ("c2", "d"))])
        p = types.SimpleNamespace(timeline=None, media_by_id=lambda: {})
        seams.SeamDesk.watch_import(d, p, None, {"n"})
        self.assertEqual(d.watch, {("b", "n"), ("n", "c")})             # 갈라져서 새 번호가 된 클립의 다른 이음새는 올리지 않는다
        self.assertTrue(d.announce and d._table_told is None)


class PieceTest(unittest.TestCase):
    """자른 조각 다시 만들기: 원래 프롬프트에서 그 구간만 (중간본 61-2)."""
    O = {"kind": "redo", "sec": 4, "prompt": "SHOT", "part": {"a": 3.5, "b": 7.0, "of": 10.0}}

    def test_say(self):
        from nfcedit import regen
        say = lambda **k: regen.part_say({**self.O, **k})
        self.assertEqual((say(prompt=" "), say(part=None), say(kind="link")), ("", "", ""))
        t = say()
        for x in ("3.5~7.0초만", "3.5초를 뺀 값", "이미 그렇게 되어 있는", "일은 지운다", "0.5초 길다", "첨부를 말하는 문장은 그대로"):
            self.assertIn(x, t)
        self.assertGreater(len(t.splitlines()), 5)
        first, last = say(part={"a": 0, "b": 3.5, "of": 10.0}), say(part={"a": 7.0, "b": 10.0, "of": 10.0})
        self.assertTrue("원본의 맨 앞이다" in first and "일은 지운다" in first and "이미 그렇게" not in first)
        self.assertTrue("원본의 맨 끝이다" in last and "일은 지운다" not in last)

    def test_inherit(self):
        from nfcedit import regendesk
        from types import SimpleNamespace as N
        d = object.__new__(regendesk.OrderDesk)
        m = N(dur=int(10 * TPS))
        self.assertIsNone(d._part({"a": .2, "b": 10.0}, m, {}))                       # 이음새가 몇 장 덜어 낸 것은 조각이 아니다
        q = d._part({"a": 3.5, "b": 7.0}, m, {})
        self.assertEqual((round(q["a"], 2), round(q["b"], 2), round(q["of"], 2)), (3.5, 7.0, 10.0))


class AniTest(unittest.TestCase):
    """이미지 클립의 효과 · 합성 전에 바로 얹기 (중간본 63)."""
    FX = {"in": {"k": "slide", "d": .5, "dir": "l", "dist": 200}, "loop": {"k": "drift", "amp": 10, "sec": 5}, "out": {"k": "grow", "d": .5}}

    def base(self, fx=None):
        from nfcore.model import new_timeline
        m = Media("p", "p.png", kind="image", dur=3600 * TPS, size=(800, 600))
        v = Media("v", "v.mp4", dur=int(10 * TPS), audio=True)
        tl = ops.place_image(ops.append_media(new_timeline(), v), m, 2 * TPS, clip_id="i", dur=4 * TPS)
        return m, v, ops.set_ani(tl, "i", self.FX if fx is None else fx)

    def test_set_and_clean(self):
        from nfcore import gfx
        m, v, tl = self.base()
        self.assertEqual(gfx.ani(tl.find("i")[1])["loop"]["amp"], 10)
        self.assertIsNone(gfx.ani(ops.set_ani(tl, "i", {}).find("i")[1]))
        for bad in ({"in": {"k": "type"}}, {"in": {"k": "drift"}}, {"x": {"k": "fade"}}, {"in": {"k": "fade", "d": "nan"}}, {"loop": {"k": "fade"}}):
            self.assertRaises(ops.EditError, ops.set_ani, tl, "i", bad)
        self.assertRaises(ops.EditError, ops.set_ani, tl, next(c.id for t, c in tl.clips() if t.kind == "audio"), self.FX)
        self.assertEqual(gfx.clean_ani({"in": {"k": "slide", "d": 999, "dir": "z"}})["in"], {"k": "slide", "d": 60, "dir": "l", "dist": 120})

    def test_move_and_split(self):
        from nfcore import gfx
        _, _, tl = self.base()
        c = tl.find("i")[1]
        fx = gfx.ani(c)
        self.assertEqual(gfx.move(fx, c.dur, 0)["a"], 0)
        self.assertEqual((gfx.move(fx, c.dur, 2 * TPS)["a"], gfx.move(fx, c.dur, 2 * TPS)["k"]), (1, 1))
        a, b = [x for _, x in ops.split(tl, 4 * TPS, clip_ids=["i"]).clips() if gfx.ani(x)]
        self.assertEqual((sorted(a.data["ani"]), sorted(b.data["ani"])), (["in", "loop"], ["loop", "out"]))
        for t in (4 * TPS, 5 * TPS, 6 * TPS - TPS // 24):                            # 나눈 뒤에도 같은 모습
            p, q = gfx.move(fx, c.dur, t - c.start), gfx.move(b.data["ani"], b.dur, t - b.start)
            for k in ("a", "dx", "dy", "k"):
                self.assertAlmostEqual(p[k], q[k], 6)
        self.assertFalse(gfx.moving({"in": fx["in"], "out": fx["out"]}, 4 * TPS, TPS, 2 * TPS))
        self.assertTrue(gfx.moving(fx, 4 * TPS, TPS, 2 * TPS))

    def test_comp_key(self):
        from nfcedit import prep
        from nfcore import resolve
        m, v, tl = self.base({"in": self.FX["in"]})
        by, sigs, cs = {"p": m, "v": v}, {"p": "1", "v": "2"}, {c.id: c for _, c in tl.clips()}
        plain = {**cs, "i": replace(cs["i"], data={k: x for k, x in cs["i"].data.items() if k != "ani"})}
        key = lambda t0, c: prep.comp_key(resolve.Seg(t0, TPS, "comp", "v", t0, next(k for k, x in cs.items() if x.media == "v"), over=("i",)), c, by, sigs, (1920, 1080), (24, 1))      # noqa: E731
        self.assertNotEqual(key(2 * TPS, cs), key(2 * TPS, plain))
        self.assertEqual(key(4 * TPS, cs), key(4 * TPS, plain))                      # 가만히 있는 구간은 만들어 둔 것을 그대로 쓴다

    def test_frames_as_they_come(self):
        import base64
        import tempfile
        from types import SimpleNamespace
        from nfcedit import gfxdesk
        f = TPS // 24
        api = SimpleNamespace(_cache=tempfile.mkdtemp(), pos=10 * f, _notify=lambda e: None, _schedule_reload=lambda **k: None, _log=None)
        d = gfxdesk.GfxDesk(api)
        job = {"gfx": {}, "dur": 48 * f, "n": 48, "frame": f, "canvas": [1920, 1080], "view": [1920, 1080]}
        d.ask({"far": dict(job), "here": dict(job)}, at={"far": 1000 * f, "here": 4 * f})
        self.assertEqual([(j["key"], j["from"]) for j in d.jobs()], [("here", 6), ("far", 0)])       # 재생 위치에 걸린 것부터, 그 자리부터
        png = base64.b64encode(gfxdesk.PNG + b"x").decode()
        d.put("here", [png], [-1] * 6 + [0] * 3 + [-1] * 39, {"x": 2, "y": 4, "w": 10, "h": 10}, None, False)
        self.assertEqual(d.frame("here", 7)[0], ("here", 0))
        self.assertIsNone(d.frame("here", 20))
        self.assertIsNone(d.frame("far", 0))


class GfxTest(unittest.TestCase):
    """그래픽 클립: 글자·도형·이동 경로 (중간본 62)."""

    def base(self):
        from nfcore import gfx
        from nfcore.model import new_timeline
        v = Media("v", "v.mp4", dur=int(10 * TPS), audio=True)
        tl = ops.append_media(ops.append_media(new_timeline(), v), v)
        g = {"type": "route", "pts": [{"x": 0, "y": 0}, {"x": 300, "y": 0, "stop": 1}, {"x": 400, "y": 0}, {"x": 400, "y": 300, "stop": 1}], "fx": {"in": {"k": "fade", "d": .3}, "out": {"k": "fade", "d": .5}}}
        return gfx, v, ops.place_image(tl, gfx.GFX, 2 * TPS, clip_id="g", data={"gfx": g}, dur=12 * TPS, name="그래픽"), g

    def test_place_split(self):
        gfx, v, tl, g = self.base()
        tr, c = tl.find("g")
        self.assertEqual((tr.name, tr.kind, c.start, c.dur), ("그래픽 1", "video", 2 * TPS, 12 * TPS))
        t = gfx.times(g, c.src_in, c.dur)
        self.assertEqual(len(t), 3)
        self.assertAlmostEqual(t[1] / t[2], 300 / 700, 6)                                   # 정하지 않은 도착지는 거리만큼 (같은 빠르기)
        self.assertLess(t[2], 12 * TPS - TPS // 2)                                          # 사라지기 전에 다 닿는다
        two = [c for _, c in ops.split(tl, 6 * TPS, clip_ids=["g"]).clips() if gfx.of(c)]
        a, b = two
        self.assertEqual(("out" in a.data["gfx"]["fx"], "in" in b.data["gfx"]["fx"], "in" in a.data["gfx"]["fx"]), (False, False, True))
        for x, off in ((a, 0), (b, 4 * TPS)):                                               # 나눈 뒤에도 같은 시간에 닿는다
            for p, q in zip(gfx.times(x.data["gfx"], x.src_in, x.dur), t):
                self.assertAlmostEqual(p + off, q, delta=2)
        self.assertEqual(g["pts"][1].get("at"), None)                                       # 원래 것은 그대로

    def test_movie_goes_under(self):
        gfx, v, tl, _ = self.base()
        from nfcore.model import Clip
        tl2 = ops.insert_movie(tl, 10 * TPS, [(tl.first("video").id, Clip("n", 0, 3 * TPS, media="v"))])
        self.assertEqual([(c.id, c.start, c.dur) for _, c in tl2.clips() if gfx.of(c)], [("g", 2 * TPS, 12 * TPS)])

    def test_set_and_save(self):
        from nfcore import project as pf
        from dataclasses import replace as rep
        gfx, v, tl, g = self.base()
        t2 = ops.set_gfx(tl, "g", {"type": "text", "text": " 서울  1968\n겨울 "}, {"x": 1.4, "y": 2, "w": 30, "h": 9})
        c = t2.find("g")[1]
        self.assertEqual((gfx.title(gfx.of(c)), c.data["xf"]["x"]), ("서울 1968 겨울", 1))
        for bad in ({"type": "x"}, {"type": "arrow", "pts": [{"x": 1, "y": 1}]}, {"type": "text", "text": "가" * 30000}):
            self.assertRaises(ops.EditError, ops.set_gfx, tl, "g", bad)
        p = rep(new_project(), media=(v, gfx.GFX), timeline=t2)
        q = pf.loads(pf.dumps(p, base="/tmp"))
        self.assertEqual(q.timeline, t2)
        self.assertEqual([m.id for m in pf.missing_media(q)], ["v"])                        # 그래픽은 '파일 없음'이 아니다


class RecordsTest(unittest.TestCase):
    """기록 관리 (중간본 58): 이음새마다 하나로 모으기 · 끄기 · 지우기 · 이름 없는 숫자만 꺼내기 · 프롬프트 되돌리기."""

    def setUp(self):
        import tempfile
        import types
        from nfcedit import records, seampick
        self.dir = tempfile.mkdtemp()
        self.notes = seampick.Notes(self.dir)
        goods = []
        self.api = types.SimpleNamespace(_settings={}, _save_settings=lambda: None, _seams=types.SimpleNamespace(notes=self.notes, labels={}), _order=types.SimpleNamespace(goods=lambda: goods, tries=lambda: [], clear_tries=lambda: None, _good=lambda: os.path.join(self.dir, "없음")))
        self.r = self.api._records = records.Desk(self.api)
        v = SeamPickTest.v
        self.res = {"variants": [v("dissolve", 2, a=96, b=0), v("cut", 1, a=90, b=6, jump=1.234)], "kind": {"hardcut": False, "still": {"a_sec": .5, "b_sec": 0, "x": "비밀"}, "path": "C:/비밀/영화.mp4"}, "scene": {"move": 1.5, "bright": 80, "name": "김"}, "cands": [{"x": "비밀"}]}

    def add(self, what, vi, rec=0, orig=(0, 100, 0, 200), names=("비밀컷1.mp4", "비밀컷2.mp4"), **kw):
        return self.notes.add(what, 11, ["sigA", "sigB"], list(names), list(orig), self.res, vi, rec=rec, **kw)

    def final(self, vi, rec=0, orig=(0, 100, 0, 200), hand=False):
        from nfcedit import seampick
        p = os.path.join(self.dir, "labels", "final.jsonl")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"what": "final", "t": "20991231-000000", "ver": 11, "sigs": ["sigA", "sigB"], "names": ["비밀컷1.mp4", "비밀컷2.mp4"], "orig": list(orig), "vi": vi, "rec": rec, "hand": hand, "method": "cut",
                                "seen": {"kind": self.res["kind"], "scene": self.res["scene"]}, "methods": seampick.method_rows(self.res)}) + "\n")

    def st(self):
        return [x["st"] for x in self.r.seams()]

    def test_one_per_seam(self):
        self.add("pick", 1)
        self.assertEqual(self.st(), ["change"])
        self.add("undo", 1, now=0)                                  # 바꾼 것을 되돌려 추천으로 돌아감
        self.assertEqual(self.st(), ["as"])
        self.add("undo", 0, now=None)                               # 연결 자체를 되돌림
        self.assertEqual(self.st(), ["undo"])
        self.final(0)                                               # 다시 연결해서 내보냄
        self.assertEqual(self.st(), ["as"])
        self.add("keep", 0, orig=(0, 90, 0, 200))
        v = self.r.view()["seam"]
        self.assertEqual((v["n"], v["as"], v["change"], v["undo"]), (2, 2, 0, 0))

    def test_other_list_same_method(self):
        """'다른 방법도 시험'으로 번호가 달라져도 같은 방법이면 추천 그대로."""
        self.add("good", 0)
        self.res["variants"].reverse()
        self.final(1, rec=1)
        self.assertEqual((self.st(), self.r.seams()[0]["feel"]), (["as"], "good"))

    def test_hand_moved(self):
        self.final(None, hand=True)
        x = self.r.seams()[0]
        self.assertEqual((x["st"], x["hand"]), ("change", True))

    def test_pack_has_numbers_only(self):
        self.add("pick", 1, shown=[0, 1])
        t = self.r.pack("seam")["text"]
        for bad in ("비밀", "김", "sigA", self.dir, ".mp4", "20"  "99"):
            self.assertNotIn(bad, t)
        row = json.loads(t.splitlines()[1])
        self.assertEqual((row["state"], row["rec"], row["used"], row["shown"], row["scene"]), ("change", 0, 1, [0, 1], {"move": 1.5, "bright": 80, "still_a": .5, "still_b": 0}))
        self.assertEqual(row["methods"][1]["jump"], 1.234)
        self.assertEqual(row["methods"][1]["key"], "cut")
        out = os.path.join(self.dir, "o.txt")
        self.assertEqual(self.r.save("seam", out), 1)
        with open(out, encoding="utf-8") as f:
            self.assertEqual(f.read(), t)                           # 보여 준 그대로
        self.assertEqual(self.r.pack("seam")["text"], t)             # 다시 꺼내도 같은 번호

    def test_delete(self):
        clip = os.path.join(self.dir, "c.mp4")
        with open(clip, "wb") as f:
            f.write(b"1")
        self.add("pick", 1, shown=[1], clips={1: clip})
        self.add("keep", 0, orig=(0, 90, 0, 200), shown=[0], clips={0: clip})
        self.assertEqual(self.r.view()["clips"]["n"], 2)
        k = next(x["key"] for x in self.r.seams() if x["st"] == "change")
        self.r.delete("seam", k)
        v = self.r.view()
        self.assertEqual((v["seam"]["n"], v["clips"]["n"]), (1, 1))
        self.assertIn(k, self.r._gone())
        self.r.delete("clips")
        self.assertEqual((self.r.view()["seam"]["n"], self.r.view()["clips"]["n"], self.r.seams()[0]["clips"]), (1, 0, ""))
        self.r.delete("seam")
        self.assertEqual(self.r.view()["seam"]["n"], 0)
        self.assertRaises(ValueError, self.r.pack, "seam")
        self.assertRaises(ValueError, self.r.delete, "all")

    def test_switch(self):
        self.assertTrue(self.r.on("seam"))
        self.assertFalse(self.r.set("seam", False)["seam"]["on"])
        self.assertTrue(self.r.on("prompt"))
        self.assertEqual(self.r.note_all(None), 0)
        self.assertRaises(ValueError, self.r.set, "비밀", True)

    def test_prompt_undo(self):
        """되돌리기·다시 하기: 그 줄만 빼고 넣는다. 사용자가 지운 것은 되살리지 않는다. 꺼 두었으면 남기지 않는다."""
        import types
        from nfcedit import regendesk as d
        api = types.SimpleNamespace(_records=types.SimpleNamespace(on=lambda k: self.live), _log=None)
        o = d.OrderDesk.__new__(d.OrderDesk)
        o.api, o.past, o.next_, rows = api, [], [], []
        o.goods, o._write = lambda: list(rows), lambda x: rows.__setitem__(slice(None), x)
        base = {"root": "r", "kind": "redo", "model": "seedance", "sec": 4, "res": "480p", "ratio": "16:9", "how": "", "defects": [], "action": "", "qa": [], "text": "첫 글", "used": [], "must": "", "pick": ""}
        self.live = True
        from unittest import mock
        with mock.patch.object(d.regen, "items", lambda o: []), mock.patch.object(d.regen, "method", lambda o: next(iter(d.regen.METHODS))), mock.patch.object(d.regen, "web", lambda t: t):
            for t in ("첫 글", "둘째 글"):
                o.o = dict(base, text=t)
                o._keep({"join": None})
            now = lambda: [r["prompt"] for r in rows]      # noqa: E731
            self.assertEqual(now(), ["둘째 글"])
            o.after_undo(d.DONE)
            self.assertEqual(now(), ["첫 글"])
            o.after_undo(d.DONE, redo=True)
            self.assertEqual(now(), ["둘째 글"])
            rows.clear()                                             # 사용자가 지움
            o.after_undo(d.DONE)
            self.assertEqual(now(), [])
            o.after_undo(d.DONE, redo=True)
            self.assertEqual(now(), [])
            self.live = False
            o.o = dict(base, text="꺼 둔 동안")
            o._keep({"join": None})
            self.assertEqual(now(), [])
            o.after_undo(d.DONE)
            self.assertEqual(now(), [])

    def test_jump(self):
        """가만히 있는 장면에서 한 군데만 움찔하면 크고, 그대로면 작다."""
        import cv2
        import numpy as np
        from nfcedit import seamscore as sc
        g = cv2.GaussianBlur(np.random.default_rng(1).integers(0, 255, (270, 480), np.uint8), (0, 0), 3)
        g = cv2.normalize(g, None, 0, 255, cv2.NORM_MINMAX)
        f = [g] * 40
        h = g.copy()
        h[80:180, 150:300] = np.roll(g, 3, axis=1)[80:180, 150:300]
        self.assertEqual(sc.jump(f, 20, 20, 20), 0)
        self.assertGreater(sc.jump(f[:20] + [h] * 20, 20, 20, 20), 1)
        s = sc.scene(f[:12], f[20:32])
        self.assertLess(s["move"], .01)


class SeamManualPortTest(unittest.TestCase):
    """중간본 34: 손으로 한 장면 10 작업을 NFC 공통 보정으로 — 색 행렬, 인물 선명도·밝기, 정지 그대로여도 따라가기 겹치기."""

    def test_color_matrix_args(self):
        from nfc import io
        c = {"color_space": "bt709", "color_range": "tv", "color_primaries": "bt709", "color_transfer": "bt709"}
        self.assertIn("out_color_matrix=bt709", io.out_matrix(c))
        self.assertIn("in_color_matrix=bt709", io.in_matrix(c))
        self.assertEqual(io.out_matrix(None), "")
        self.assertEqual(io.out_matrix({"color_space": "unknown"}), "")
        self.assertIn("-colorspace", io.color_tags(c))
        self.assertEqual(io.color_tags({"color_space": None}), [])

    def test_focus_sharpness_finds_soft_subject(self):
        import cv2
        import numpy as np
        from nfc import texture
        rng = np.random.default_rng(3)
        bg = cv2.GaussianBlur(rng.integers(60, 120, (1080, 1920, 3)).astype(np.uint8), (0, 0), 8)   # 흐린 넓은 배경
        a = bg.copy()
        subj = rng.integers(0, 255, (400, 300, 3)).astype(np.uint8)
        a[300:700, 800:1100] = subj                                              # 또렷한 인물
        b = bg.copy()
        b[300:700, 800:1100] = cv2.GaussianBlur(subj, (0, 0), 1.2)               # 인물만 흐려진 뒤 컷
        amt, ea, eb = texture.sharp_amount([a], [b])
        self.assertGreater(amt, 0.5)                                             # 화면 전체로 재면 배경에 묻힘
        m = texture.focus_mask(a)
        self.assertGreater(m[300:700, 800:1100].mean(), 0.5)
        self.assertLess(m[:, :600].mean(), 0.1)
        dl = texture.focus_l_shift(a, cv2.add(b, (6, 6, 6, 0)))
        self.assertLess(dl, -0.8)                                               # 뒤 인물이 밝으면 낮춤
        self.assertEqual(texture.focus_l_shift(a, a), 0.0)

    def test_keep_still_allows_follow_overlap_only(self):
        from nfcedit import seamwork as sw
        base = {"kind": "overlap", "a": 130, "b": 12, "lmax": 24, "lmax_sec": 1.0, "grade": "멈춘 구간"}
        cut = {"kind": "cut", "a": 140, "b": 0, "cut_a_sec": 0.2, "cut_b_sec": 0.04, "grade": "잘 맞음"}
        r = {"cands": [dict(base), cut], "keep_still": True}
        self.assertNotIn("overlap", [v["key"] for v in sw.variants(r)])
        r = {"cands": [dict(base, follow="b"), cut], "keep_still": True}
        self.assertIn("overlap", [v["key"] for v in sw.variants(r)])


class SeamManualPort2Test(unittest.TestCase):
    """중간본 36: 손 작업 그대로 — 틀을 1.5초에 걸쳐 원래대로, 넘어가기 준비(흐림·밝기), 언샤프 크기."""

    def test_fit_eases_back(self):
        import numpy as np
        from nfcedit import seamfit
        fit = seamfit.eased({"m": [1.02, 0, -0.01, 0, 1.02, -0.01]}, 10, 24)
        self.assertEqual(fit["ease"], 36)
        self.assertEqual(seamfit.weight(fit, 5), 1.0)
        self.assertEqual(seamfit.weight(fit, 10), 1.0)
        self.assertTrue(0 < seamfit.weight(fit, 28) < 1)
        self.assertEqual(seamfit.weight(fit, 46), 0.0)
        self.assertEqual(seamfit.weight({"m": fit["m"]}, 999), 1.0)          # 예전 보정은 늘 1
        f = (np.random.default_rng(1).integers(0, 255, (108, 192, 3))).astype(np.uint8)
        self.assertIs(seamfit.apply(f, fit["m"], None, 0.0), f)

    def test_match_sigma(self):
        import cv2
        import numpy as np
        from nfc import follow
        rng = np.random.default_rng(4)
        a = rng.integers(0, 255, (540, 960, 3)).astype(np.uint8)
        b = cv2.GaussianBlur(a, (0, 0), 0.9)
        s = follow.match_sigma(a, b)
        self.assertGreater(s, 0.5)
        self.assertLess(s, 1.4)
        self.assertEqual(follow.match_sigma(a, a), 0.0)

    def test_prep_weight_ramps_to_edge(self):
        import numpy as np
        from nfc.engine import Job
        from nfc.seam import SeamPlan
        p = SeamPlan(100, 10, 120, 80)
        p.prep = {"side": "a", "n": 54, "edge": 120, "sigma": 0.0, "dl": 6.0}
        f = np.full((20, 20, 3), 100, np.uint8)
        L = lambda x: float(__import__("cv2").cvtColor(x, __import__("cv2").COLOR_BGR2LAB)[..., 0].mean())
        self.assertEqual(L(Job._prep_fx(p, "a", 60, f)), L(f))            # 준비 전
        mid, end = L(Job._prep_fx(p, "a", 95, f)), L(Job._prep_fx(p, "a", 120, f))
        self.assertTrue(L(f) < mid < end)
        self.assertIs(Job._prep_fx(p, "b", 5, f), f)                       # 다른 쪽은 그대로


class AIBaseTest(unittest.TestCase):
    """중간본 39: AI API 기반 (Claude·ChatGPT) — 키는 파일에 남지 않고, 꺼짐·한도·기억해 둔 답·다시 보내기·둘 다 묻기가 맞게."""

    class FakeCred:
        def __init__(self):
            self.v = None

        def get(self):
            return self.v

        def set(self, k):
            self.v = k

        def delete(self):
            self.v = None

    class Log:
        def __init__(self):
            self.lines = []

        def info(self, *a):
            self.lines.append(a[0] % a[1:] if len(a) > 1 else a[0])

        warning = info

    KEY = "sk-ant-test-0123456789abcdefSECRET"

    def make(self, post, limit=1.0, on=True, pv="claude", d=None, get_list=None, on_stat=None):
        from nfcedit import aiapi
        d = d or tempfile.mkdtemp()
        self.cred, self.log = self.FakeCred(), self.Log()
        c = aiapi.AI(pv, d, {}, lambda: None, lambda: d, self.log, keys=aiapi.KeyStore(self.cred), post=post,
                     get_list=get_list, on_stat=on_stat)
        c.set(notice=True, limit=limit)
        c.set(on=on)
        c.keys.set(self.KEY, remember=True)
        return c, d

    @staticmethod
    def ok(text="OK", tin=1000, tout=50):
        return {"content": [{"type": "text", "text": text}], "usage": {"input_tokens": tin, "output_tokens": tout},
                "stop_reason": "end_turn"}

    @staticmethod
    def ok_oa(text="OK", tin=1000, tout=50):
        return {"status": "completed", "output": [{"type": "reasoning"}, {"type": "message", "content": [
            {"type": "output_text", "text": text}]}], "usage": {"input_tokens": tin, "output_tokens": tout}}

    def test_key_store(self):
        from nfcedit import aiapi
        cred = self.FakeCred()
        k = aiapi.KeyStore(cred)
        with self.assertRaises(aiapi.AIError):
            k.set("짧음")
        k.set(self.KEY, remember=True)
        self.assertEqual(k.where(), {"where": "pc", "tail": "CRET"})
        k.set(self.KEY + "2", remember=False)              # 켜 둔 동안만: PC에 둔 것은 지운다
        self.assertIsNone(cred.v)
        self.assertEqual(k.where()["where"], "session")
        k.clear()
        self.assertEqual(k.where()["where"], "")
        self.assertEqual(aiapi.PROVIDERS["openai"]["cred"] != aiapi.PROVIDERS["claude"]["cred"], True)   # 키는 따로

    def test_off_limit_and_notice(self):
        from nfcedit import aiapi
        calls = []
        c, _ = self.make(lambda b, k, t: calls.append(1) or self.ok(), on=False)
        with self.assertRaises(aiapi.AIOff):
            c.send("t", "hi")
        self.assertEqual(calls, [])                                       # 꺼져 있으면 보내지 않는다
        c2 = aiapi.AI("openai", tempfile.mkdtemp(), {}, lambda: None, lambda: "", self.Log(), keys=aiapi.KeyStore(self.FakeCred()))
        with self.assertRaises(aiapi.AIError):
            c2.set(on=True)                                               # 안내 확인 전에는 켜지지 않는다
        c.set(on=True, limit=0.0001)
        with self.assertRaises(aiapi.AILimit):
            c.send("t", "hi", max_tokens=800)                             # 남은 한도보다 비싸면 보내지 않음
        self.assertEqual(calls, [])
        c.set(limit=100)
        self.assertEqual(c.view()["limit"], 100.0)

    def test_send_cache_usage_and_key_not_logged(self):
        seen = []

        def post(body, key, timeout):
            seen.append((body, key))
            return self.ok("{\"ok\": true}", 1000, 100)
        c, d = self.make(post)
        img = (b"\xff\xd8jpeg", "image/jpeg", 1024, 576)
        r = c.send("검사", "look", images=[img])
        self.assertFalse(r["cached"])
        self.assertAlmostEqual(r["usd"], (1000 * 2.0 + 100 * 10.0) / 1e6)
        body, key = seen[0]
        self.assertEqual(key, self.KEY)
        self.assertEqual(body["model"], "claude-sonnet-5-6")
        self.assertEqual(body["messages"][0]["content"][0]["source"]["media_type"], "image/jpeg")
        r2 = c.send("검사", "look", images=[img])                        # 같은 요청 → 다시 보내지 않음
        self.assertTrue(r2["cached"])
        self.assertEqual(len(seen), 1)
        u = c.usage.now()
        self.assertEqual((u["calls"], u["cached"]), (1, 1))
        for root, _ds, fs in os.walk(d):                                  # 키는 어떤 파일에도 없다
            for f in fs:
                with open(os.path.join(root, f), "rb") as fh:
                    self.assertNotIn(self.KEY.encode(), fh.read())
        self.assertFalse(any(self.KEY in x for x in self.log.lines))

    def test_openai_body_and_reply(self):
        seen = []

        def post(body, key, timeout):
            seen.append(body)
            return self.ok_oa("{\"a\": 1}", 800, 300)
        c, _ = self.make(post, pv="openai")
        img = (b"\xff\xd8jpeg", "image/jpeg", 1024, 576)
        r = c.send("검사", "look", images=[img], max_tokens=500, system="sys")
        b = seen[0]
        self.assertEqual(b["model"], "gpt-6.2-sol")
        self.assertTrue(b["input"][0]["content"][0]["image_url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(b["input"][0]["content"][-1], {"type": "input_text", "text": "look"})
        self.assertEqual(b["instructions"], "sys")
        self.assertGreaterEqual(b["max_output_tokens"], 2000)            # 생각하는 토큰 몫
        self.assertEqual((r["who"], r["text"]), ("openai", "{\"a\": 1}"))
        self.assertAlmostEqual(r["usd"], (800 * 2.0 + 300 * 10.0) / 1e6)

    def test_ask_both_and_fallback(self):
        from nfcedit import aiapi
        cl_, _ = self.make(lambda b, k, t: self.ok("claude"))
        oa, _ = self.make(lambda b, k, t: self.ok_oa("gpt"), pv="openai")
        r = aiapi.ask({"claude": cl_, "openai": oa}, "both", "t", "hi")
        self.assertEqual([x["who"] for x in r], ["claude", "openai"])
        oa.set(on=False)                                                   # 둘 다인데 한쪽이 꺼짐 → 켜진 쪽만
        r = aiapi.ask({"claude": cl_, "openai": oa}, "both", "t2", "hi")
        self.assertEqual([x["who"] for x in r], ["claude"])
        self.assertTrue(r[0]["skip"] and "ChatGPT" in r[0]["skip"][0])
        cl_.set(on=False)
        with self.assertRaises(aiapi.AIError):
            aiapi.ask({"claude": cl_, "openai": oa}, "both", "t3", "hi")

    def test_retry_then_fail_text(self):
        import io
        import urllib.error
        from nfcedit import aiapi
        aiapi.RETRY, old = (0, 0), aiapi.RETRY
        try:
            n = []

            def busy(body, key, timeout):
                n.append(1)
                if len(n) < 3:
                    raise urllib.error.HTTPError("u", 529, "x", {}, io.BytesIO(b'{"error":{"type":"overloaded"}}'))
                return self.ok()
            c, _ = self.make(busy)
            self.assertEqual(c.send("t", "hi", use_cache=False)["text"], "OK")
            self.assertEqual(len(n), 3)

            def quota(body, key, timeout):
                n.append(1)
                raise urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(b'{"error":{"type":"x","code":"insufficient_quota"}}'))
            n.clear()
            c, _ = self.make(quota, pv="openai")
            with self.assertRaises(aiapi.AIError) as e:
                c.send("t", "hi")
            self.assertEqual(len(n), 1)                                    # 결제 한도는 다시 보내지 않음
            self.assertIn("OpenAI 계정", str(e.exception))

            def bad(body, key, timeout):
                raise urllib.error.HTTPError("u", 401, "x", {}, io.BytesIO(b"{}"))
            c, _ = self.make(bad)
            with self.assertRaises(aiapi.AIError) as e:
                c.send("t", "hi")
            self.assertIn("키가 맞지 않습니다", str(e.exception))
            self.assertNotIn(self.KEY, str(e.exception))
        finally:
            aiapi.RETRY = old

    def test_parse_json_and_image(self):
        import numpy as np
        from nfcedit import aiapi
        self.assertEqual(aiapi.parse_json('설명 {"a": "x}y", "b": [1, {"c": 2}]} 끝'), {"a": "x}y", "b": [1, {"c": 2}]})
        b, mime, w, h = aiapi.make_image(np.zeros((1080, 1920, 3), np.uint8))
        self.assertEqual((mime, w, h), ("image/jpeg", 1024, 576))
        self.assertEqual(aiapi.image_tokens(w, h), 37 * 21)

    def test_api_off_does_not_load(self):
        """꺼 두면 aiapi 모듈을 불러오지 않고, 설정 파일에는 키가 없다. 검사에 쓸 AI 고르기."""
        from nfcedit.api import Api
        from nfcedit import aiapi
        d = tempfile.mkdtemp()
        a = Api(d)
        self.assertFalse(a.ai_ok())
        self.assertEqual(a._ai_objs, {})
        for pv in ("claude", "openai"):
            a._ai_objs[pv] = aiapi.AI(pv, d, a._settings.setdefault(pv, {}), a._save_settings, lambda: d, a._log,
                                      keys=aiapi.KeyStore(self.FakeCred()))
            self.assertTrue(a.ai_key(pv, self.KEY, True)["ok"])
        self.assertFalse(a.ai_set("claude", {"on": True})["ok"])          # 안내 확인 먼저
        r = a.ai_set("claude", {"on": True, "notice": True, "limit": 100})
        self.assertTrue(r["ok"] and r["settings"]["claude_on"] and not r["settings"]["openai_on"])
        self.assertTrue(a.ai_ok())
        self.assertEqual(a.ai_set_use("openai")["settings"]["ai_use"], "openai")
        self.assertFalse(a.ai_ok())                                        # ChatGPT는 꺼져 있음
        a.ai_set_use("both")
        self.assertTrue(a.ai_ok())
        self.assertFalse(a.ai_set_use("x")["ok"])
        for root, _ds, fs in os.walk(d):                                  # 설정·기록 어디에도 키가 없다
            for f in fs:
                with open(os.path.join(root, f), "rb") as fh:
                    self.assertNotIn(self.KEY.encode(), fh.read())

    def test_models_list_and_migration(self):
        """중간본 41: 새 모델은 목록에서 더해지고, 옛 모델은 줄줄이 붙지 않고, 가격 모르는 모델은 비싸게 셈."""
        from nfcedit import aiapi
        raw = {"data": [{"id": "claude-opus-6", "display_name": "Claude Opus 6", "lifecycle": "active"},
                        {"id": "claude-sonnet-5-6", "display_name": "Claude Sonnet 5.6", "lifecycle": "active"},
                        {"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5", "lifecycle": "deprecated"},
                        {"id": "claude-opus-4-1", "display_name": "Claude Opus 4.1", "lifecycle": "active"},
                        {"id": "claude-opus-4-5-20251101", "display_name": "x"}, {"id": "claude-haiku-9", "lifecycle": "retired"}]}
        c, d = self.make(lambda b, k, t: self.ok(), get_list=lambda k: raw)
        self.assertEqual({m["id"] for m in c.models()}, set(aiapi.PROVIDERS["claude"]["models"]))     # 받기 전에는 가격표대로
        for m in ("claude-opus-5-6", "claude-sonnet-5-6", "claude-fable-5-2"):
            c.set(model=m)
        self.assertEqual(c.check(), ["Opus 6"])
        ms = {m["id"]: m for m in c.models()}
        self.assertTrue("claude-opus-6" in ms and not ms["claude-opus-6"]["known"])
        self.assertNotIn("claude-opus-4-1", ms)
        self.assertTrue(ms["claude-sonnet-5-5"]["end"] and ms["claude-fable-5-2"]["gone"])
        self.assertEqual(aiapi.price("claude", "claude-opus-6", 1_000_000, 0), 8.0)
        c.set(model="claude-opus-6")
        self.assertEqual(c.view()["stat"]["state"], "ok")
        c2 = aiapi.AI("claude", d, {"model": "opus"}, lambda: None, lambda: d, self.Log(), keys=aiapi.KeyStore(self.FakeCred()))
        self.assertEqual(c2._s["model"], "claude-opus-5-5")                                            # 옛 짧은 이름
        self.assertIn("claude-opus-6", {m["id"] for m in c2.models()})                                  # 받은 목록은 남는다
        g = aiapi.merge_models("openai", aiapi.read_list("openai", {"data": [{"id": "gpt-7-sol"}, {"id": "gpt-6-sol"},
                                                                              {"id": "gpt-6.2-sol-2026-11-01"}, {"id": "whisper-1"}]}))
        self.assertEqual([m["name"] for m in g if not m["known"]], ["GPT-7 Sol"])

    def test_stat_and_limit(self):
        """켜짐 표시와 한도: 보내는 중 → 켜짐, 80% 알림은 한 번, 다 차면 멈추고 올리면 바로 이어진다."""
        import urllib.error
        from nfcedit import aiapi
        seen = []
        c, _ = self.make(lambda b, k, t: self.ok(tin=100_000, tout=0), limit=1.0, get_list=lambda k: {"data": []},
                         on_stat=lambda pv: seen.append(c_[0].stat()["state"]) if c_ else None)
        c_ = [c]
        self.assertEqual(c.stat()["state"], "wait")
        c.send("t", "a", use_cache=False)
        self.assertIn("send", seen)
        self.assertEqual(c.stat()["state"], "ok")
        self.assertFalse(c.near_limit())
        for _i in range(3):
            c.send("t", "a", use_cache=False)
        self.assertTrue(c.near_limit())
        self.assertFalse(c.near_limit())                                   # 한 달에 한 번만
        c.send("t", "a", use_cache=False)
        self.assertEqual(c.stat()["state"], "limit")
        with self.assertRaises(aiapi.AILimit):
            c.send("t", "a", use_cache=False)
        c.set(limit=50)                                                    # 올리면 바로 이어진다
        self.assertEqual(c.stat()["state"], "ok")
        c.send("t", "a", use_cache=False)

        def bad(k):
            raise urllib.error.HTTPError("u", 401, "x", {}, None)
        c._get_list = bad
        with self.assertRaises(aiapi.AIError):
            c.check()
        self.assertEqual(c.stat()["state"], "bad")
        c.set(on=False)
        self.assertEqual(c.stat()["state"], "off")

    def test_schema_and_plain_fallback(self):
        """정해진 답 형식을 붙이고, 그것을 받지 않는 모델이면 글로만 다시 묻는다 (다음부터는 처음부터)."""
        import io
        import urllib.error
        from nfcedit import aicheck as ac
        bodies = []

        def post(b, k, t):
            bodies.append(json.loads(json.dumps(b)))
            if "output_config" in b:
                raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b'{"error":{"type":"invalid_request_error","message":"no"}}'))
            return self.ok("{}")
        c, _ = self.make(post)
        c.send("t", "a", schema=ac.KIND_SCHEMA, use_cache=False)
        self.assertEqual(bodies[0]["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("output_config", bodies[1])
        c.send("t", "b", schema=ac.KIND_SCHEMA, use_cache=False)
        self.assertEqual(len(bodies), 3)

        def walk(x):                                                       # 두 회사 모두 받는 모양: 모든 칸 필수·다른 칸 없음
            if isinstance(x, dict):
                if x.get("type") == "object":
                    self.assertEqual(sorted(x["required"]), sorted(x["properties"]))
                    self.assertIs(x["additionalProperties"], False)
                for v in x.values():
                    walk(v)
        for sc in (ac.SEAM_SCHEMA, ac.GEN_SCHEMA, ac.KIND_SCHEMA, ac.CONFIRM_SCHEMA):
            walk(sc)


class AIEvalTest(unittest.TestCase):
    """중간본 40: AI 검사 공통 부품과 정확도 시험 — 답 읽기·판정·두 AI·보고서(장면·키·경로 없음)."""

    def ev_folder(self):
        import cv2
        import numpy as np
        d = tempfile.mkdtemp()
        cases = []
        for cid, g, truth, kind in (("s_bad", "seam", {"bad": True, "codes": ["double"]}, "cont"),
                                    ("s_ok", "seam", {"bad": False, "codes": []}, "shot"),
                                    ("g_ok", "gen", {"defects": [], "tag": "clear"}, None),
                                    ("g_un", "gen", {"defects": [], "tag": "unsure"}, None),
                                    ("g_pop", "gen", {"defects": [], "tag": "clear"}, None),
                                    ("g_bad", "gen", {"defects": ["ghost"], "tag": "clear"}, None),
                                    ("k_c", "kind", {"kind": "cont", "amb": False}, None),
                                    ("k_amb", "kind", {"kind": "cont", "amb": True}, None)):
            os.makedirs(os.path.join(d, "cases", cid))
            cv2.imwrite(os.path.join(d, "cases", cid, "01.jpg"), np.full((64, 96, 3), 90, np.uint8))
            c = {"id": cid, "group": g, "truth": truth, "note": cid, "layout": [{"text": "s=1.0" if g == "gen" else "t=+0"}, {"img": "01.jpg", "w": 96, "h": 64}]}
            if g == "gen":
                shade = {"g_pop": 40, "g_bad": 200}.get(cid, 90)          # 가짜 AI가 사례를 알아보게 밝기를 다르게
                cv2.imwrite(os.path.join(d, "cases", cid, "01.jpg"), np.full((64, 96, 3), shade, np.uint8))
                c["dense"] = [{"s": round(i * 0.2, 1), "img": "01.jpg", "w": 96, "h": 64} for i in range(7)]
            if kind:
                c["kind"] = kind
            cases.append(c)
        with open(os.path.join(d, "truth.json"), "w", encoding="utf-8") as f:
            json.dump({"ver": 3, "name": "시험", "cases": cases}, f, ensure_ascii=False)
        return d

    @staticmethod
    def answer(body):
        """가짜 AI: 사례에 따라 정해진 답."""
        s = json.dumps(body)
        if "This join is a CONTINUOUS join" in s:
            return '{"issues": [{"code": "double", "t": [0, 1], "where": "안개", "severity": 3, "sure": 0.9}], "note": "겹침"}'
        if "This join is a SHOT CHANGE" in s:
            return '앞 설명 {"issues": [{"code": "nope", "severity": 2}, {"code": "sharp", "t": [1], "severity": 1, "sure": 0.4}]}'
        if "Suspected defect" in s:                                        # 촘촘히 다시 봄: 등장은 자연스럽고, 반투명은 진짜
            return '{"what": "걸어 들어옴", "real": %s, "severity": 2, "sure": 0.9}' % ("false" if "Suspected defect: pop" in s else "true")
        if "defects" in s:
            import base64
            import cv2
            import numpy as np
            im = next(x for x in body.get("messages", body.get("input"))[0]["content"] if "image" in x["type"])
            b = im["source"]["data"] if "source" in im else im["image_url"].split(",")[1]
            v = cv2.imdecode(np.frombuffer(base64.b64decode(b), np.uint8), 1).mean()
            code = "pop" if v < 60 else "ghost" if v > 180 else None
            if code:
                return '{"defects": [{"code": "%s", "s": [1.0], "where": "가운데", "severity": 2, "sure": 0.5}], "note": ""}' % code
            return '{"defects": [], "note": "깨끗"}'
        return '{"kind": "shot", "sure": 0.7, "why": "다른 각도"}'

    def ais(self, d):
        from nfcedit import aiapi
        out = {}
        for pv in ("claude", "openai"):
            def post(body, key, timeout, pv=pv):
                t = self.answer(body)
                if pv == "claude":
                    return {"content": [{"type": "text", "text": t}], "usage": {"input_tokens": 500, "output_tokens": 60}}
                return {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": t}]}],
                        "usage": {"input_tokens": 500, "output_tokens": 60}}
            a = aiapi.AI(pv, d, {}, lambda: None, lambda: d, AIBaseTest.Log(), keys=aiapi.KeyStore(AIBaseTest.FakeCred()), post=post)
            a.set(notice=True, limit=10)
            a.set(on=True)
            a.keys.set(AIBaseTest.KEY)
            out[pv] = a
        return out

    def test_read_and_judge(self):
        from nfcedit import aicheck as ac, aieval
        r = ac.read_seam('x {"issues": [{"code": "warp", "t": [0, "a", 1], "severity": 9, "sure": 2}, {"code": "zzz"}]}')
        self.assertEqual(r["issues"], [{"code": "warp", "t": [0, 1], "where": "", "severity": 3, "sure": 1.0}])
        bad = {"group": "seam", "truth": {"bad": True, "codes": ["double"]}}
        ok = {"group": "seam", "truth": {"bad": False, "codes": []}}
        shp = {"group": "seam", "truth": {"bad": True, "codes": ["sharp"]}}

        def j(c, t, over=False):
            return aieval.judge(c, None if t is None else ac.read_seam(t), over)
        self.assertEqual(j(bad, '{"issues": [{"code": "double", "severity": 2}]}')["verdict"], "right")
        self.assertEqual(j(bad, '{"issues": [{"code": "warp", "severity": 2}]}')["verdict"], "code")
        self.assertEqual(j(bad, '{"issues": [{"code": "double", "severity": 1}]}')["verdict"], "miss")
        self.assertEqual(j(ok, '{"issues": [{"code": "sharp", "severity": 3}]}')["verdict"], "right")   # 과선명은 AI 답을 쓰지 않음
        self.assertEqual(j(shp, '{"issues": []}', True)["verdict"], "right")                             # NFC가 잰 값으로
        self.assertEqual(j(ok, '{"issues": []}', True)["verdict"], "false")
        self.assertEqual(j(ok, None)["verdict"], "unread")
        k = aieval.judge({"group": "kind", "truth": {"kind": "cont", "amb": True}}, ac.read_kind('{"kind": "shot"}'))
        self.assertEqual((k["verdict"], k["scored"]), ("wrong", False))
        with self.assertRaises(Exception):
            ac.read_kind('{"kind": "maybe"}')

    def test_focus_box_and_times(self):
        import cv2
        import numpy as np
        from nfcedit import aicheck as ac
        f = np.full((1080, 1920, 3), 60, np.uint8)
        f[300:700, 1200:1600] = (np.indices((400, 400)).sum(0) % 2 * 255)[..., None]   # 잔결이 많은 곳
        x, y, s = ac.focus_box(f)
        self.assertTrue(x <= 1300 and x + s >= 1500 and y <= 400 and y + s >= 600, (x, y, s))
        g = f.copy()                                                         # 처리로 바뀐 곳 (왼쪽 위만 겹침)
        g[100:400, 100:400] = cv2.addWeighted(f[100:400, 100:400], 0.5, np.roll(f, 40, 1)[100:400, 100:400], 0.5, 0)
        g[100:400, 100:400] = cv2.GaussianBlur(g[100:400, 100:400], (0, 0), 0.1)
        g[150:350, 150:350] = (np.indices((200, 200)).sum(0) % 3 * 120)[..., None]
        box, peak = ac.change_box([(g, f)])
        self.assertIsNotNone(box)
        self.assertTrue(box[0] <= 200 and box[1] <= 200, box)
        self.assertEqual(ac.change_box([(f, f)])[0], None)                  # 바뀐 곳 없음 → 초점 맞은 곳으로
        t = ac.gen_times(10.0)
        self.assertEqual(len(t), 8)
        self.assertTrue(max(t) <= 9.75 and min(t) > 0)

    def test_over_sharp_and_confirm_times(self):
        import cv2
        import numpy as np
        from nfcedit import aicheck as ac
        rng = np.random.default_rng(4)
        a = cv2.GaussianBlur(np.clip(rng.normal(110, 60, (540, 960, 3)), 0, 255).astype(np.uint8), (0, 0), 1.6)
        soft = cv2.GaussianBlur(a, (0, 0), 1.5)
        hard = cv2.addWeighted(a, 3.0, cv2.GaussianBlur(a, (0, 0), 1.2), -2.0, 0)
        self.assertTrue(ac.over_sharp([hard], a, soft)[0])
        self.assertFalse(ac.over_sharp([a], a, soft)[0])                    # 흐린 뒤 컷을 앞 컷만큼 맞춘 것은 괜찮다
        self.assertEqual(ac.over_sharp([], a, soft), (False, 0.0))
        t = ac.confirm_times([3.0, 3.8], 10)
        self.assertEqual(len(t), ac.CONFIRM_N)
        self.assertTrue(t[0] <= 3.0 and t[-1] >= 3.8)
        self.assertLessEqual(max(ac.confirm_times([4.9], 5.0)), 4.95)
        self.assertLessEqual(ac.confirm_times([1.0, 9.0], 10)[0], 1.0)       # 구간이 길면 처음 의심된 때
        self.assertTrue(ac.confirm_times([], 0.5))

    def test_seam_layout(self):
        import numpy as np
        from nfcedit import aicheck as ac
        rng = np.random.default_rng(1)
        base = [np.clip(rng.normal(100, 40, (270, 480, 3)), 0, 255).astype(np.uint8) for _ in range(40)]
        proc = [f.copy() for f in base]
        for f in proc[12:20]:
            f[20:90, 20:90] = 255 - f[20:90, 20:90]            # 왼쪽 위만 처리로 바뀜
        parts = ac.seam_layout(lambda i: proc[i], 12, 40, base[11], base[12], orig=lambda i: base[i])
        labels = [p for p in parts if isinstance(p, str)]
        self.assertEqual(labels[:2], [labels[0], labels[1]])
        self.assertIn("t=-12", labels)
        self.assertIn("t=+24", labels)
        self.assertEqual(sum(1 for x in labels if x.startswith("CROP t=")), 3)
        self.assertEqual(len([p for p in parts if not isinstance(p, str)]), len(labels))   # 이름표마다 장면 하나
        self.assertEqual(ac.seam_ask("shot")[0][:30], "This join is a SHOT CHANGE: cl"[:30])

    def test_run_both_and_report(self):
        from nfcedit import aieval
        d = self.ev_folder()
        ev = aieval.load(d)
        self.assertEqual(aieval.counts(ev), {"seam": 2, "gen": 4, "kind": 2})
        ais = self.ais(tempfile.mkdtemp())
        cl_ = ais["claude"]
        self.assertGreater(aieval.estimate(ev, cl_, "claude-opus-5-6"), aieval.estimate(ev, cl_, "claude-sonnet-5-6"))
        tg = [(cl_, "claude-sonnet-5-6", "Sonnet 5.6"), (cl_, "claude-opus-5-6", "Opus 5.6"), (ais["openai"], "gpt-6.2-sol", "GPT-6.2 Sol")]
        res = aieval.run(ev, tg)
        for w in res["whos"]:
            s = res["summary"][w]
            self.assertEqual((s["seam"]["right"], s["seam"]["scored"]), (2, 2))
            self.assertEqual(s["seam"]["by_code"], {"double": [1, 1]})
            self.assertEqual((s["gen"]["scored"], s["gen"]["right"], s["gen"]["dropped"]), (3, 3, 1))   # 등장은 다시 보고 뺌
            self.assertEqual((s["kind"]["scored"], s["kind"]["wrong"]), (1, 1))
        t = aieval.table(res)
        self.assertEqual(t["head"], ["Sonnet 5.6", "Opus 5.6", "GPT-6.2 Sol"])
        self.assertTrue(all(len(r) == 5 for r in t["rows"]))
        m = res["money"]
        self.assertAlmostEqual(m["claude|claude-opus-5-6"]["cost"], 2 * m["claude|claude-sonnet-5-6"]["cost"], places=3)
        again = aieval.run(ev, tg[:1])                                       # 다시 하면 기억해 둔 답: 비용 0, 값은 그대로 보임
        self.assertEqual(again["usd"], 0)
        self.assertEqual(again["money"]["claude|claude-sonnet-5-6"]["cost"], m["claude|claude-sonnet-5-6"]["cost"])
        txt = aieval.report_text(res)
        self.assertIn("Sonnet 5.6 | Opus 5.6", txt)
        self.assertNotIn(AIBaseTest.KEY, txt)
        self.assertNotIn(d, txt)                                            # 폴더 경로 없음
        self.assertNotIn("base64", txt)
        self.assertTrue(aieval.misses(res))                                  # kind 틀린 곳

    def test_cancel_and_missing_files(self):
        from nfcedit import aieval

        class Stop(Exception):
            pass

        class Ctx:
            n = 0

            def check(self):
                self.n += 1
                if self.n > 3:
                    raise Stop()

            def progress(self, *a):
                pass
        d = self.ev_folder()
        ev = aieval.load(d)
        with self.assertRaises(Stop):
            aieval.run(ev, [(self.ais(tempfile.mkdtemp())["claude"], "claude-sonnet-5-6", "S")], ctx=Ctx())
        old = self.ev_folder()                                              # 촘촘한 장면이 없는 예전 묶음은 새 묶음을 고르라고
        with open(os.path.join(old, "truth.json"), encoding="utf-8") as f:
            t = json.load(f)
        for c in t["cases"]:
            c.pop("dense", None)
        with open(os.path.join(old, "truth.json"), "w", encoding="utf-8") as f:
            json.dump(t, f)
        with self.assertRaisesRegex(aieval.EvalError, "예전"):
            aieval.load(old)
        os.remove(os.path.join(d, "cases", "s_ok", "01.jpg"))
        with self.assertRaises(aieval.EvalError):
            aieval.load(d)
        with self.assertRaises(aieval.EvalError):
            aieval.load(tempfile.mkdtemp())

    def test_api_flow(self):
        from nfcedit.api import Api
        d = tempfile.mkdtemp()
        ev = self.ev_folder()

        class Dlg:
            out = os.path.join(tempfile.mkdtemp(), "보고서.txt")

            def pick_folder(self, start):
                return ev

            def save_file(self, start, name, kind):
                return self.out
        a = Api(d, dialogs=Dlg())
        a._ai_objs.update(self.ais(d))
        a._settings["claude"], a._settings["openai"] = a._ai_objs["claude"]._s, a._ai_objs["openai"]._s
        self.assertFalse(a.aieval_info()["loaded"])
        self.assertTrue(a.aieval_pick()["picked"])
        info = a.aieval_info()
        self.assertTrue(info["loaded"] and info["ais"][0]["models"][0]["usd"] > 0)
        done = threading.Event()
        a._notify = lambda e: e.get("type") == "aieval" and done.set()
        self.assertTrue(a.aieval_run([["claude", "claude-sonnet-5-6"], ["claude", "claude-opus-5-6"]])["ok"])
        self.assertTrue(done.wait(30))
        r = a.aieval_result()
        self.assertTrue(r["has"] and r["table"])
        self.assertFalse(a.aieval_run([])["ok"])
        self.assertTrue(Api(d).aieval_result()["has"])                      # 껐다 켜도 지난 결과가 남는다
        self.assertTrue(a.aieval_save()["saved"])
        with open(Dlg.out, encoding="utf-8") as f:
            t = f.read()
        self.assertIn("AI 검사 시험 보고서", t)
        self.assertNotIn(AIBaseTest.KEY, t)
