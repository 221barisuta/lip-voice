"""声（WAV）の再生。アプリ本体（Python）が鳴らす。ブラウザの自動再生の制限（ユーザーの操作がないと鳴らない）を受けず、
画面を出さなくても、ブラウザが落ちていても、鳴る。Windows は標準の winsound、Mac は afplay、Linux は aplay / paplay。"""
import shutil
import subprocess
import sys
from pathlib import Path


class WinsoundPlayer:
    def play(self, path: Path) -> None:
        import winsound
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)     # すぐ戻る（鳴っている間も、画面は動く）

    def stop(self) -> None:
        import winsound
        winsound.PlaySound(None, winsound.SND_PURGE)


class CommandPlayer:
    def __init__(self, cmd: str):
        self._cmd, self._proc = cmd, None

    def play(self, path: Path) -> None:
        self.stop()
        self._proc = subprocess.Popen([self._cmd, str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
        self._proc = None


def default_player():
    if sys.platform == "win32":
        return WinsoundPlayer()
    for cmd in (("afplay",) if sys.platform == "darwin" else ("paplay", "aplay")):
        if shutil.which(cmd):
            return CommandPlayer(cmd)
    return None


class AudioOut:
    def __init__(self, player="default"):
        self._player = default_player() if player == "default" else player

    @property
    def available(self) -> bool:
        return self._player is not None

    def play(self, path: Path) -> bool:
        """鳴らす。再生できなければ False（呼び出し側は、標準の読み上げに切り替える）。"""
        if self._player is None:
            return False
        try:
            self._player.play(path)
            return True
        except Exception:
            return False

    def stop(self) -> None:
        if self._player is not None:
            try:
                self._player.stop()
            except Exception:
                pass
