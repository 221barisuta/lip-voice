"""設定ファイル（config.json）。制限値はハードコードせず、ここに置く（既定は緩い）。"""
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

# 設定ごとの許容範囲（画面のスライダーにも使う）
LIMITS: dict[str, tuple[float, float]] = {
    "threshold": (0.002, 0.05),     # 口の開きの変動幅（目尻間の距離を 1 とした値）
    "active_threshold": (0.002, 0.05),   # 学習・認識で「口が動いている区間」を切り出す閾値
    "still_sec": (0.5, 3.0),        # 止まってから録画を終えるまで
    "max_sec": (3.0, 30.0),         # 最大の録画時間
    "session_minutes": (1.0, 60.0),
    "min_detected_ratio": (0.0, 1.0),
    "face_detection_confidence": (0.1, 0.9),
    "face_presence_confidence": (0.1, 0.9),
    "tracking_confidence": (0.1, 0.9),
    "day_start_hour": (0.0, 6.0),           # この時刻までは前日の撮影日として扱う（夜更かしの収集を前日にまとめる）
    "auto_start_factor": (1.0, 4.0),        # 自動開始の動きの閾値 = threshold × この倍率
    "auto_start_cooldown_sec": (1.0, 10.0), # 保存のあと、次の自動開始を受け付けるまで（言い直し・次のフレーズの表示を待つ）
    "auto_start_idle_minutes": (1.0, 30.0), # この時間、保存がなければ、自動開始を止める
    "max_voice_mb": (0.1, 50.0),            # 声のファイル（WAV）1 つの大きさの上限
    "auto_activate_min_top3": (0.0, 1.0),   # 自動学習の新しいモデルを、自動で使い始める最低の上位 3 正解率
}
AUTO_TRAIN_MODES = ("off", "nightly", "after_session", "on_start")
TRAIN_SOURCES = {"collect": ("collect",), "collect_use_top1": ("collect", "use_top1"), "collect_use_all": ("collect", "use")}

DEFAULT_NEGATIVE_KINDS = ["あくび", "咳", "口を湿らせる", "飲み込み", "自由な口パク", "その他"]


@dataclass
class Settings:
    # 録画の終了条件（収集 7.1 と認識 7.2 で共通）
    threshold: float = 0.01
    still_sec: float = 1.0
    max_sec: float = 10.0
    # 学習・認識の特徴の切り出しに使う閾値（校正で threshold と一緒に更新する）。モデルには、学習時の値が保存される
    active_threshold: float = 0.01
    calibrated_still_sec: float = 0.0    # 校正した時の still_sec（0 は未校正）。still_sec を変えたら再校正を促す
    # 収集セッション
    session_minutes: float = 5.0
    min_detected_ratio: float = 0.7      # 検出できたフレームの割合がこれ未満なら保存させない
    negative_kinds: list[str] = field(default_factory=lambda: list(DEFAULT_NEGATIVE_KINDS))
    # カメラ
    camera_source: str = "0"             # カメラ番号、または動画ファイルのパス（試験用）
    camera_width: int = 640
    camera_height: int = 480
    camera_fps: int = 30
    camera_backend: str = "any"          # any | msmf | dshow（Windows のカメラの癖に備える）
    camera_rotate: int = 0               # 0 / 90 / 180 / 270。カメラが上下逆などの時に画像を回してから検出する
    idle_fps: int = 15                   # 録画していない間の検出の頻度（負荷を下げる。0 は間引かない）
    face_detection_confidence: float = 0.5   # 斜めの顔などで検出が落ちる時は下げて試す
    face_presence_confidence: float = 0.5
    tracking_confidence: float = 0.5
    timezone: str = "Asia/Tokyo"         # 撮影日（学習/評価を分ける単位）の基準
    # 試験用: 1 日でまとめて集めても「1 日目」「2 日目」として記録できる。実際の収集では空にする
    date_override: str = ""
    auto_save: bool = False              # 試験用: 保存できる録画は確認なしで保存して次へ進む
    # 運用: 自動学習（DTW のみ。別プロセス・低い優先度）。新しいモデルは、評価が基準を満たす時だけ自動で使い始める
    auto_train: str = "nightly"          # off | nightly（日付の切り替えの 1 時間後）| after_session | on_start
    train_sources: str = "collect"       # collect | collect_use_top1（実使用のうち 1 位が合っていたもの）| collect_use_all
    auto_activate_min_top3: float = 0.7
    day_start_hour: float = 0.0
    max_voice_mb: float = 5.0
    # 自動開始（口の動きで録画が始まる。収集用）。enabled は「画面にボタンを出すか」だけ。実際に作動させるのは、画面のボタンを押した時だけ
    auto_start_enabled: bool = False
    auto_start_factor: float = 1.5
    auto_start_cooldown_sec: float = 3.0
    auto_start_idle_minutes: float = 5.0
    auto_start_max_clips: int = 30
    # 制限（0 は無制限）。既定は緩く、必要になったら絞る
    max_phrases: int = 1000
    max_phrase_chars: int = 200
    max_clips_per_day: int = 0


def sanitize(raw: dict) -> Settings:
    base = Settings()
    out = asdict(base)
    for f in fields(Settings):
        if f.name not in raw:
            continue
        v, default = raw[f.name], getattr(base, f.name)
        if f.name == "date_override":
            out[f.name] = v.strip() if isinstance(v, str) and re.fullmatch(r"[0-9A-Za-z_-]{1,20}", v.strip()) else ""
            continue
        if isinstance(default, bool):
            if isinstance(v, bool):
                out[f.name] = v
            continue
        if isinstance(default, (int, float)) and isinstance(v, (int, float)) and not isinstance(v, bool):
            if f.name in LIMITS:
                lo, hi = LIMITS[f.name]
                v = min(hi, max(lo, float(v)))
            out[f.name] = type(default)(v) if f.name not in LIMITS else float(v)
        elif isinstance(default, str) and isinstance(v, str) and v.strip():
            out[f.name] = v.strip()
        elif isinstance(default, list) and isinstance(v, list):
            items = [str(x).strip() for x in v if str(x).strip()]
            out[f.name] = items[:200] or default
    for k in ("max_phrases", "max_phrase_chars", "max_clips_per_day", "auto_start_max_clips", "camera_width", "camera_height", "camera_fps", "idle_fps"):
        out[k] = max(0, int(out[k]))
    if out["auto_train"] not in AUTO_TRAIN_MODES:
        out["auto_train"] = base.auto_train
    if out["train_sources"] not in TRAIN_SOURCES:
        out["train_sources"] = base.train_sources
    if out["camera_backend"] not in ("any", "msmf", "dshow"):
        out["camera_backend"] = "any"
    if out["camera_rotate"] not in (0, 90, 180, 270):
        out["camera_rotate"] = 0
    for k in ("camera_width", "camera_height", "camera_fps"):
        out[k] = out[k] or getattr(base, k)
    return Settings(**out)


def load(path: Path) -> Settings:
    try:
        return sanitize(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return Settings()


def save(path: Path, s: Settings) -> None:
    """途中で電源が落ちても壊れないよう、一時ファイルに書いてから置き換える。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(asdict(s), f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class SettingsHolder:
    """最新の設定を保持し、変更をファイルに書く（画面・エンジン・保存処理が同じものを見る）。"""

    def __init__(self, path: Path):
        self.path = path
        self._s = load(path)

    def get(self) -> Settings:
        return self._s

    def update(self, changes: dict) -> Settings:
        merged = {**asdict(self._s), **{k: v for k, v in changes.items() if k in asdict(self._s)}}
        self._s = sanitize(merged)
        save(self.path, self._s)
        return self._s
