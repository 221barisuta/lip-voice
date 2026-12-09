"""口の動きで、録画を自動で始める（収集用）。誰も見ていない時に録画しないよう、次のように守る。

- 既定は OFF。設定は、ボタンを出すかどうかだけ。実際の作動（armed）は、画面の大きなボタンで入れた時だけで、設定ファイルには書かない（起動直後は必ず解除）
- 画面が 1 秒ごとに許可を更新する（lease）。3 秒更新が途絶えたら（画面を閉じた、隠れた、固まった）、自動で解除する
- 解除の条件: セッション終了、認識が使用中、校正中、顔を見失って 10 秒、誤検知が続く、一定時間保存がない、本数の上限、処理が重い
- 動き始めを逃さないよう、直前 0.6 秒のフレーム（検出結果と口元の切り出し。全体の画像は持たない）を保持して、録画の先頭に足す
"""
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

from ..vision.onset import OnsetDetector

LEASE_SEC = 3.0
PREROLL_SEC = 0.6
FACE_LOST_SEC = 10.0
MAX_FALSE_TRIGGERS = 3         # 連続して、保存できない録画（誤検知）が続いたら解除
MIN_MOTION_SEC = 0.4           # 動いている区間がこれ未満の録画は、保存しない


@dataclass
class Sample:
    t: float
    det: object
    indicators: tuple | None
    opening: float | None
    crop: np.ndarray | None


def motion_seconds(t_ms: np.ndarray, opening: np.ndarray, threshold: float, window: float = 0.3) -> float:
    """録画の中で、口が動いていた区間の長さ（秒）。口の開きの、窓（0.3 秒）の変動幅が、閾値を超えている範囲。"""
    t = np.asarray(t_ms, dtype=float) / 1000.0
    o = np.asarray(opening, dtype=float)
    active = []
    for i in range(len(t)):
        m = (t >= t[i] - window) & (t <= t[i]) & np.isfinite(o)
        if m.sum() >= 2 and (o[m].max() - o[m].min()) > threshold:
            active.append(t[i])
    return float(active[-1] - active[0]) if len(active) >= 2 else 0.0


class AutoStart:
    def __init__(self, settings_fn, clock=time.monotonic):
        self._settings, self._clock = settings_fn, clock
        self.armed = False
        self.message = ""
        self.saved = 0
        self.false_streak = 0
        self._lease = 0.0
        self._cooldown_until = 0.0
        self._last_progress = 0.0
        self._face_lost_since: float | None = None
        self._buf: deque[Sample] = deque()
        self._onset = OnsetDetector()

    # ---- 操作 ----
    def arm(self) -> None:
        now = self._clock()
        self.armed, self.message, self.saved, self.false_streak = True, "", 0, 0
        self._lease, self._last_progress, self._cooldown_until, self._face_lost_since = now + LEASE_SEC, now, 0.0, None
        self._buf.clear()
        self._onset.reset()

    def renew(self) -> None:
        if self.armed:
            self._lease = self._clock() + LEASE_SEC

    def disarm(self, reason: str = "") -> None:
        self.armed = False
        self.message = reason
        self._buf.clear()
        self._onset.reset()

    # ---- フレームごと（待機中だけ）----
    def observe(self, t: float, det, indicators, opening, crop) -> list[Sample] | None:
        """動きの始まりを見つけたら、録画の先頭に足す、直前のフレームを返す。"""
        if not self.armed:
            return None
        self._buf.append(Sample(t, det, indicators, opening, crop))
        while self._buf and self._buf[0].t < t - PREROLL_SEC:
            self._buf.popleft()
        s = self._settings()
        quiet = s.threshold
        started = self._onset.push(t, indicators, quiet, quiet * s.auto_start_factor)
        if started and self._clock() >= self._cooldown_until:
            pre = list(self._buf)
            self._buf.clear()
            return pre
        return None

    # ---- 録画のあと ----
    def on_finished(self, result: str) -> None:
        """result: saved（未確認として保存した）/ discarded（保存できない録画＝誤検知）。"""
        now = self._clock()
        self._cooldown_until = now + self._settings().auto_start_cooldown_sec     # 新しいフレーズの表示と、言い直しを待つ
        self._onset.reset()                                                      # 次は、静止を観測してから
        self._buf.clear()
        if result == "saved":
            self.saved += 1
            self.false_streak = 0
            self._last_progress = now
        else:
            self.false_streak += 1

    # ---- 解除の条件（エンジンが毎周回、呼ぶ）----
    def check(self, *, collect_phase: str, speak_idle: bool, calibrating: bool, camera_ok: bool, face: bool, recording: bool) -> None:
        if not self.armed:
            return
        now, s = self._clock(), self._settings()
        reason = None
        if now > self._lease:
            reason = "画面が閉じられた（または見えなくなった）ため、自動開始を止めました"
        elif collect_phase == "ended":
            reason = "収集のセッションが終わったため、自動開始を止めました"
        elif not speak_idle or calibrating:
            reason = "ほかの操作が始まったため、自動開始を止めました"
        elif not camera_ok:
            reason = "カメラが使えないため、自動開始を止めました"
        elif self.false_streak >= MAX_FALSE_TRIGGERS:
            reason = "保存できない録画（誤検知）が続いたため、自動開始を止めました"
        elif self.saved >= s.auto_start_max_clips:
            reason = f"{s.auto_start_max_clips} 本撮れたので、自動開始を止めました"
        elif not recording and now - self._last_progress > s.auto_start_idle_minutes * 60:
            reason = f"{s.auto_start_idle_minutes:g} 分間、保存がなかったため、自動開始を止めました"
        if not face:
            self._face_lost_since = self._face_lost_since or now
            if reason is None and now - self._face_lost_since > FACE_LOST_SEC:
                reason = "顔が見えなくなったため、自動開始を止めました"
        else:
            self._face_lost_since = None
        if reason:
            self.disarm(reason)
