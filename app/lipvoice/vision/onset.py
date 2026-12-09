"""口の動きの「始まり」の検出（自動開始用）。

録画の終わりの判定（stillness.py）は、直近 still_sec 秒（1 秒）の窓で見るため、一瞬の動き（飲み込み、咳の一瞬など）でも、
1 秒間は「動いている」になる。開始の判定は、短い窓（0.4 秒）で、静止していた時の値（基準）から外れている時間が、窓の 6 割以上
続いていること（一瞬の動きではなく、続いていること）を確かめる。顔の検出が途切れたら、やり直す。
"""
from collections import deque
from typing import Sequence

WINDOW_SEC = 0.4
MIN_SAMPLES = 3
ACTIVE_FRACTION = 0.6           # 窓の中で、基準から外れている時間の割合


def _range(samples: Sequence[tuple[float, tuple[float, ...]]]) -> float:
    if len(samples) < 2:
        return 0.0
    cols = list(zip(*[v for _, v in samples]))
    return max(max(c) - min(c) for c in cols)


class OnsetDetector:
    def __init__(self, window_sec: float = WINDOW_SEC):
        self.window = window_sec
        self._buf: deque[tuple[float, tuple[float, ...]]] = deque()
        self.ready = False              # 静止を、窓いっぱい観測したあとだけ、開始を受け付ける
        self._base: tuple[float, ...] | None = None     # 静止していた時の指標の値（中央値）

    def reset(self) -> None:
        self._buf.clear()
        self.ready = False
        self._base = None

    def push(self, t: float, v, quiet: float, start: float) -> bool:
        """t: 秒、v: 口の動きの指標（口の開き、口の幅）。顔を見失ったら None。quiet: 静止とみなす変動幅、start: 開始とみなす変動幅。"""
        if v is None:
            self._buf.clear()                       # 顔が途切れたら、連続していないので、やり直す
            self.ready = False
            self._base = None
            return False
        self._buf.append((t, tuple(float(x) for x in v)))
        while self._buf and self._buf[0][0] < t - self.window:
            self._buf.popleft()
        samples = list(self._buf)
        if len(samples) < MIN_SAMPLES or samples[-1][0] - samples[0][0] < self.window * 0.8:
            return False                            # 窓がまだ満たされていない
        whole = _range(samples)
        if whole <= quiet:                          # 静止している間は、基準を更新する
            cols = list(zip(*[v for _, v in samples]))
            self._base = tuple(float(sorted(c)[len(c) // 2]) for c in cols)
            self.ready = True
            return False
        if not self.ready or self._base is None:
            return False
        base = self._base
        active = sum(1 for _, v in samples if max(abs(x - b) for x, b in zip(v, base)) > 0.5 * start)
        if whole > start and active / len(samples) >= ACTIVE_FRACTION:
            self.ready = False
            self._buf.clear()
            return True
        return False
