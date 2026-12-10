"""自動開始（口の動きで録画が始まる）: 開始の判定、守りの条件（許可の失効・解除・冷却・誤検知）、未確認としての保存。"""
import time
from dataclasses import replace

import numpy as np
import pytest

from lipvoice.collect import CollectSession
from lipvoice.recording.autostart import AutoStart, motion_seconds
from lipvoice.settings import Settings
from lipvoice.vision.onset import OnsetDetector

from .test_collect_api import make_clip
from .test_engine import FakeDetector, FakeSource, make, wait

Q, S = 0.01, 0.015       # 静止とみなす変動幅、開始とみなす変動幅


def feed(det, t0, t1, fn, fps=15):
    out = False
    t = t0
    while t < t1 - 1e-9:
        out = det.push(t, (fn(t), 0.3), Q, S) or out
        t += 1.0 / fps
    return out


# ---- 開始の判定 ----
def test_onset_ignores_stillness_and_triggers_on_sustained_motion():
    d = OnsetDetector()
    assert not feed(d, 0, 2, lambda t: 0.05)                                    # 静止だけでは、開始しない
    assert d.ready                                                              # 静止を窓いっぱい観測した
    assert feed(d, 2, 3, lambda t: 0.05 + 0.04 * np.sin(t * 14))                # 続く動き → 開始


def test_onset_ignores_a_single_blip_and_requires_quiet_first():
    d = OnsetDetector()
    feed(d, 0, 2, lambda t: 0.05)
    blip = lambda t: 0.05 + (0.06 if 2.00 <= t < 2.10 else 0.0)                 # 0.1 秒だけの一瞬の動き（飲み込みなど）
    assert not feed(d, 2, 3, blip)
    d2 = OnsetDetector()
    assert not feed(d2, 0, 1, lambda t: 0.05 + 0.04 * np.sin(t * 14))           # 最初から動いている → まだ受け付けない
    feed(d2, 1, 3, lambda t: 0.05)
    assert feed(d2, 3, 4, lambda t: 0.05 + 0.04 * np.sin(t * 14))               # 静止を観測したあとなら開始


def test_onset_resets_when_the_face_is_lost():
    d = OnsetDetector()
    feed(d, 0, 2, lambda t: 0.05)
    assert d.push(2.0, None, Q, S) is False and not d.ready                     # 顔が途切れたら、やり直し


def test_motion_seconds():
    t = np.arange(0, 3000, 66)
    o = np.where((t > 1000) & (t < 2000), 0.05 + 0.04 * np.sin(t / 70), 0.05).astype(np.float32)
    assert 0.7 < motion_seconds(t, o, 0.01) < 1.2
    assert motion_seconds(t, np.full(len(t), 0.05, np.float32), 0.01) == 0.0


# ---- 許可・解除・冷却 ----
class Clk:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def auto():
    cfg = {"s": replace(Settings(), auto_start_enabled=True)}
    clk = Clk()
    a = AutoStart(lambda: cfg["s"], clock=clk)
    return a, cfg, clk


CTX = dict(collect_phase="idle", speak_idle=True, calibrating=False, camera_ok=True, face=True, recording=False)


def test_lease_expires_without_renewal_and_renewal_keeps_it(auto):
    a, cfg, clk = auto
    a.arm()
    clk.t += 2.5
    a.renew(); a.check(**CTX)
    assert a.armed
    clk.t += 2.5
    a.check(**CTX)
    assert a.armed
    clk.t += 1.0                                                  # 3 秒を超えて更新がない → 画面が閉じた・固まった
    a.check(**CTX)
    assert not a.armed and "画面" in a.message


@pytest.mark.parametrize("override,word", [
    (dict(collect_phase="ended"), "セッション"), (dict(speak_idle=False), "ほかの操作"), (dict(calibrating=True), "ほかの操作"),
    (dict(camera_ok=False), "カメラ")])
def test_disarms_on_other_activity(auto, override, word):
    a, cfg, clk = auto
    a.arm()
    a.check(**{**CTX, **override})
    assert not a.armed and word in a.message


def test_disarms_when_face_is_lost_for_long(auto):
    a, cfg, clk = auto
    a.arm()
    for _ in range(12):                                             # 10 秒を超えて、顔が見えない
        clk.t += 1.0; a.renew(); a.check(**{**CTX, "face": False})
    assert not a.armed and "顔" in a.message


def test_false_streak_max_clips_and_idle_timeout(auto):
    a, cfg, clk = auto
    a.arm()
    for _ in range(3):
        a.on_finished("discarded")
    a.check(**CTX)
    assert not a.armed and "誤検知" in a.message
    a.arm(); cfg["s"] = replace(cfg["s"], auto_start_max_clips=2)
    a.on_finished("saved"); a.on_finished("saved"); a.check(**CTX)
    assert not a.armed and "2 本" in a.message
    a.arm(); cfg["s"] = replace(cfg["s"], auto_start_idle_minutes=1.0)
    clk.t += 30; a.renew(); a.check(**CTX); assert a.armed
    clk.t += 40; a.renew(); a.check(**CTX)
    assert not a.armed and "保存がなかった" in a.message


def test_cooldown_blocks_the_next_start_and_preroll_is_returned(auto):
    a, cfg, clk = auto
    a.arm()
    t = 0.0
    got = None
    while t < 2.0:                                                # 静止
        a.renew(); a.observe(t, object(), (0.05, 0.3), 0.05, None); t += 1 / 15
    while t < 3.0 and got is None:                                # 動き
        a.renew(); got = a.observe(t, object(), (0.05 + 0.04 * np.sin(t * 14), 0.3), 0.05, None); t += 1 / 15
    assert got and 0.4 <= got[-1].t - got[0].t <= 0.7             # 直前 0.6 秒ほどのフレームが付く
    a.on_finished("saved")                                        # 冷却に入る
    got2 = None
    for _ in range(40):
        a.renew(); got2 = got2 or a.observe(t, object(), (0.05 + 0.04 * np.sin(t * 14), 0.3), 0.05, None); t += 1 / 15
    assert got2 is None                                           # 冷却中・静止の観測前は開始しない


# ---- 保存（未確認）----
def test_auto_started_clip_is_saved_as_pending_and_bad_ones_are_discarded(store, settings):
    collect = CollectSession(store, lambda: settings)
    collect.begin(auto=True)
    clip = make_clip("still")
    clip.opening = (0.05 + 0.04 * np.sin(np.arange(len(clip.opening)) / 3)).astype(np.float32)
    assert collect.finish(clip) == "saved"
    assert store.pending_count() == 1 and collect.snapshot()["phase"] == "idle" and store.stats()["pending_review"] == 1
    collect.begin(auto=True)
    assert collect.finish(make_clip("max")) == "discarded"          # 最大時間まで続いた → 自動保存しない
    collect.begin(auto=True)
    still = make_clip("still")
    still.opening = np.full(len(still.opening), 0.05, np.float32)    # 動いていた区間がない
    assert collect.finish(still) == "discarded"
    collect.begin(auto=True)
    assert collect.finish(make_clip("no_motion")) == "discarded"
    assert store.pending_count() == 1 and store.stats()["total"] == 1
    collect.begin()                                                   # 手動の開始は、従来どおり（確認してから保存）
    assert collect.finish(make_clip("still")) is None and collect.snapshot()["phase"] == "review"
    collect.save()
    assert store.pending_count() == 1                                  # 手動で保存したものは、未確認にならない


# ---- エンジン全体（偽のカメラ）----
def test_engine_auto_start_records_a_clip_when_the_mouth_moves_and_not_before(store, paths):
    src = FakeSource()
    eng, collect = make(store, paths, src)
    s = eng._settings
    eng._settings().__class__  # noqa
    eng.autostart._settings = lambda: replace(s(), auto_start_enabled=True, auto_start_cooldown_sec=1.0)
    eng.start()
    try:
        assert wait(lambda: eng.snapshot().face_found)
        eng.autostart.arm()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 1.6:                         # 口が静止している間は、何も録らない
            eng.autostart.renew(); time.sleep(0.1)
        assert store.stats()["total"] == 0 and collect.snapshot()["phase"] == "idle"
        now = time.monotonic() - src.t0
        src.speak_from, src.speak_to = now + 0.1, now + 1.4          # 口を動かす
        assert wait(lambda: (eng.autostart.renew() or True) and store.pending_count() == 1, 10)
        assert store.stats()["total"] == 1 and eng.autostart.saved == 1
        row = store.clip_rows()[0]
        assert row["stop_reason"] == "still" and row["id"] in store.pending_ids()
    finally:
        eng.stop()


def test_engine_does_not_auto_start_when_not_armed(store, paths):
    src = FakeSource()
    eng, collect = make(store, paths, src)
    eng.start()
    try:
        assert wait(lambda: eng.snapshot().face_found)
        now = time.monotonic() - src.t0
        src.speak_from, src.speak_to = now + 0.3, now + 1.5
        time.sleep(2.5)
        assert store.stats()["total"] == 0 and collect.snapshot()["phase"] == "idle"      # 作動させていなければ、動いても録らない
    finally:
        eng.stop()


# ---- 負荷のガード ----
def test_load_guard_lowers_idle_rate_then_recovers_and_disarms_if_still_heavy(store, paths):
    eng, _ = make(store, paths, FakeSource())
    st: dict = {}
    eng.autostart.arm()
    for i in range(20):                                              # 重い状態が続く
        eng._update_guard(90.0, 100.0 + i, st)
    assert eng._guard < 1.0
    for i in range(40):
        eng._update_guard(150.0, 200.0 + i, st)
    assert eng._guard <= 0.4 and not eng.autostart.armed and "重い" in eng.autostart.message
    st2: dict = {}
    for i in range(200):                                             # 軽くなったら、少しずつ戻る
        eng._update_guard(20.0, 400.0 + i, st2)
    assert eng._guard > 0.4
