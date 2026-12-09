"""フレーズごとの声（WAV）の保存・検査。voices/<phrase_id>.wav。本人の声のデータなので、フレーズが消えたら一緒に消す。

検査は、拡張子ではなく中身（標準の wave モジュールで読めるか）で行う。16bit の PCM、モノラル／ステレオだけを受け付ける
（Windows の標準機能で確実に再生できる形。浮動小数点・mp3・ADPCM などは断る）。
"""
import io
import os
import re
import wave
from datetime import datetime, timezone
from pathlib import Path

from .store import ID_RE, Store

MAX_SECONDS = 60.0
RATES = (8000, 96000)


class VoiceError(ValueError):
    pass


def inspect_wav(data: bytes) -> dict:
    """WAV の中身を検査して、長さなどを返す。形式が違えば VoiceError。"""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise VoiceError("WAV ファイルではありません（mp3 などは取り込めません。WAV に変換してください）")
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            ch, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    except (wave.Error, EOFError):
        raise VoiceError("WAV として読めません（16bit の PCM にしてください。浮動小数点や圧縮された WAV は使えません）")
    if width != 2:
        raise VoiceError(f"{width * 8}bit の WAV は使えません（16bit の PCM にしてください）")
    if ch not in (1, 2):
        raise VoiceError("モノラルかステレオの WAV にしてください")
    if not RATES[0] <= rate <= RATES[1]:
        raise VoiceError(f"サンプリング周波数 {rate}Hz は使えません（44100Hz か 48000Hz がおすすめです）")
    if frames <= 0:
        raise VoiceError("音が入っていません")
    seconds = frames / rate
    if seconds > MAX_SECONDS:
        raise VoiceError(f"長すぎます（{seconds:.0f} 秒。{MAX_SECONDS:.0f} 秒まで）")
    return {"channels": ch, "rate": rate, "duration_ms": int(seconds * 1000)}


class VoiceStore:
    def __init__(self, store: Store):
        self._store = store
        self.dir: Path = store.paths.voices
        self.dir.mkdir(parents=True, exist_ok=True)

    def max_bytes(self) -> int:
        return int(self._store.settings().max_voice_mb * 1024 * 1024)

    def _phrase_text(self, phrase_id: str) -> str:
        if not ID_RE.match(phrase_id or ""):
            raise VoiceError("フレーズの id が正しくありません")
        for p in self._store.phrases():
            if p["id"] == phrase_id:
                return p["text"]
        raise KeyError(phrase_id)

    def path_for(self, phrase_id: str) -> Path | None:
        """登録されていて、ファイルがあれば、その場所。"""
        if not ID_RE.match(phrase_id or ""):
            return None
        p = self.dir / f"{phrase_id}.wav"
        return p if p.is_file() and self.info().get(phrase_id) else None

    def save(self, phrase_id: str, data: bytes) -> dict:
        text = self._phrase_text(phrase_id)                       # 無ければ KeyError（API は 404）
        if len(data) > self.max_bytes():
            raise VoiceError(f"大きすぎます（{len(data) / 1048576:.1f}MB。{self._store.settings().max_voice_mb:g}MB まで）")
        meta = inspect_wav(data)
        dest, tmp = self.dir / f"{phrase_id}.wav", self.dir / f".{phrase_id}.wav.part"
        try:
            with open(tmp, "wb") as f:                            # 一時ファイル → 確実に書き出し → 名前変更 → 記録
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
        with self._store.lock:
            self._store.db.execute(
                "INSERT INTO voices(phrase_id, text, size, duration_ms, created_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(phrase_id) DO UPDATE SET text=excluded.text, size=excluded.size, "
                "duration_ms=excluded.duration_ms, created_at=excluded.created_at",
                (phrase_id, text, len(data), meta["duration_ms"], datetime.now(timezone.utc).isoformat(timespec="seconds")))
        return self.info()[phrase_id]

    def delete(self, phrase_id: str) -> None:
        if not ID_RE.match(phrase_id or ""):
            raise VoiceError("フレーズの id が正しくありません")
        (self.dir / f"{phrase_id}.wav").unlink(missing_ok=True)
        with self._store.lock:
            self._store.db.execute("DELETE FROM voices WHERE phrase_id=?", (phrase_id,))

    def info(self) -> dict[str, dict]:
        """登録済みの声。言葉が登録時と違えば text_matches=False（声と文字が食い違っている警告用）。"""
        now = {p["id"]: p["text"] for p in self._store.phrases()}
        out = {}
        for r in self._store.db.execute("SELECT phrase_id, text, size, duration_ms FROM voices"):
            if r["phrase_id"] in now and (self.dir / f"{r['phrase_id']}.wav").is_file():
                out[r["phrase_id"]] = {"size": r["size"], "duration_ms": r["duration_ms"], "text": r["text"],
                                       "text_matches": r["text"] == now[r["phrase_id"]]}
        return out

    def prune(self) -> int:
        """消されたフレーズの声のファイルと記録を消す（本人の声なので、残さない）。途中の一時ファイルも消す。"""
        keep = {p["id"] for p in self._store.phrases()}
        n = 0
        for f in self.dir.glob("*.wav"):
            if f.stem not in keep:
                f.unlink(missing_ok=True)
                n += 1
        for f in self.dir.glob(".*.part"):
            f.unlink(missing_ok=True)
        with self._store.lock:
            for (pid,) in self._store.db.execute("SELECT phrase_id FROM voices").fetchall():
                if pid not in keep or not (self.dir / f"{pid}.wav").is_file():
                    self._store.db.execute("DELETE FROM voices WHERE phrase_id=?", (pid,))
        return n
