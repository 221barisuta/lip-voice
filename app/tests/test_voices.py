"""フレーズごとの声（WAV）の登録・検査・再生。実際の声は使わず、wave モジュールで作った無音の WAV を使う。"""
import io
import struct
import wave

import pytest
from fastapi.testclient import TestClient

from lipvoice.api.app import create_app
from lipvoice.audio_out import AudioOut
from lipvoice.collect import CollectSession
from lipvoice.ml.features import FeatureConfig
from lipvoice.ml.synthetic import generate_into_store
from lipvoice.ml.train import run_training
from lipvoice.settings import SettingsHolder
from lipvoice.speak import SpeakSession
from lipvoice.storage.store import Store
from lipvoice.storage.voices import VoiceStore, inspect_wav, VoiceError

from .test_speak_api import H, PHRASES, PORT, TOKEN, FakeEngine, real_clip


def make_wav(seconds=0.5, rate=22050, width=2, channels=1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00" * int(seconds * rate) * width * channels)
    return buf.getvalue()


def float_wav() -> bytes:                         # IEEE float（format 3）の WAV
    data = struct.pack("<f", 0.0) * 100
    fmt = struct.pack("<HHIIHH", 3, 1, 22050, 22050 * 4, 4, 32)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


class FakePlayer:
    def __init__(self):
        self.played, self.stops = [], 0

    def play(self, path):
        self.played.append(path)

    def stop(self):
        self.stops += 1


@pytest.fixture
def env(paths):
    holder = SettingsHolder(paths.config)
    store = Store(paths, holder.get)
    generate_into_store(store, [4, 4, 3], PHRASES, {"あくび": 5}, seed=1)
    run_training(store, paths, FeatureConfig(), use_cnn=False, log=lambda *_: None)
    collect = CollectSession(store, holder.get)
    speak = SpeakSession(store, holder.get, paths.models)
    player = FakePlayer()
    app = create_app(FakeEngine(collect, speak), store, collect, holder, port=PORT, token=TOKEN, speak=speak,
                     models_root=paths.models, audio=AudioOut(player))
    yield TestClient(app, base_url=f"http://127.0.0.1:{PORT}"), store, paths, player, holder, speak


def put(c, pid, data, **kw):
    return c.put(f"/api/voices/{pid}", content=data, headers={**H, "Content-Type": "audio/wav"}, **kw)


# ---- 検査 ----
def test_inspect_accepts_16bit_pcm_and_rejects_others():
    assert inspect_wav(make_wav(0.5))["duration_ms"] == 500
    assert inspect_wav(make_wav(0.5, rate=48000, channels=2))["channels"] == 2
    for bad, why in ((b"ID3\x04" + b"\x00" * 200, "WAV ファイルではありません"), (float_wav(), "読めません"),
                     (make_wav(width=1), "8bit"), (make_wav(width=3), "24bit"), (make_wav(rate=4000), "サンプリング"),
                     (b"RIFF\x04\x00\x00\x00WAVE", "読めません")):
        with pytest.raises(VoiceError, match=why):
            inspect_wav(bad)
    with pytest.raises(VoiceError, match="音が入っていません"):
        inspect_wav(make_wav(0.0))


# ---- API ----
def test_register_list_replace_and_delete(env):
    c, store, paths, player, holder, speak = env
    r = put(c, "p01", make_wav(0.5))
    assert r.status_code == 200 and r.json()["voice"]["duration_ms"] == 500 and r.json()["voice"]["text_matches"]
    assert (paths.voices / "p01.wav").is_file() and not list(paths.voices.glob(".*.part"))
    info = {p["id"]: p for p in c.get("/api/phrases/info", headers=H).json()["phrases"]}
    assert info["p01"]["voice"]["size"] > 0 and info["p02"]["voice"] is None
    assert put(c, "p01", make_wav(1.0)).json()["voice"]["duration_ms"] == 1000          # 上書き
    assert c.delete("/api/voices/p01", headers=H).status_code == 200
    assert not (paths.voices / "p01.wav").exists()
    assert {p["id"]: p for p in c.get("/api/phrases/info", headers=H).json()["phrases"]}["p01"]["voice"] is None


def test_rejects_mp3_float_unknown_phrase_bad_id_and_oversize(env):
    c, store, paths, player, holder, speak = env
    assert put(c, "p01", b"ID3\x04" + b"\x00" * 500).status_code == 422
    assert put(c, "p01", float_wav()).status_code == 422
    assert put(c, "p99", make_wav()).status_code == 404                        # フレーズがない
    assert put(c, "..%2F..%2Fevil", make_wav()).status_code in (404, 422)
    holder.update({"max_voice_mb": 0.1})
    big = make_wav(5.0)                                                       # 約 220KB > 0.1MB
    assert put(c, "p01", big).status_code == 413
    assert not list(paths.voices.glob("*"))                                    # 何も残らない
    assert c.put("/api/voices/p01", content=make_wav(), headers={"Content-Type": "audio/wav"}).status_code in (401, 403)   # トークンなし


def test_text_change_is_flagged_and_phrase_removal_deletes_the_voice(env):
    c, store, paths, player, holder, speak = env
    new = c.post("/api/phrases", headers=H, json={"text": "水がほしい"}).json()["added"]
    put(c, new["id"], make_wav())
    phrases = store.phrases()
    edited = [{**p, "text": "お水がほしい"} if p["id"] == new["id"] else p for p in phrases]
    c.put("/api/phrases", headers=H, json={"phrases": edited})
    v = {p["id"]: p for p in c.get("/api/phrases/info", headers=H).json()["phrases"]}[new["id"]]["voice"]
    assert v["text_matches"] is False and v["text"] == "水がほしい"             # 言葉が変わった警告
    kept = [p for p in store.phrases() if p["id"] != new["id"]]                  # 録画のないフレーズは消せる
    assert c.put("/api/phrases", headers=H, json={"phrases": kept}).status_code == 200
    assert not (paths.voices / f"{new['id']}.wav").exists()
    assert store.db.execute("SELECT COUNT(*) FROM voices").fetchone()[0] == 0


def test_play_and_stop(env):
    c, store, paths, player, holder, speak = env
    assert c.post("/api/voices/p01/play", headers=H).status_code == 404         # 未登録
    put(c, "p01", make_wav())
    assert c.post("/api/voices/p01/play", headers=H).json() == {"played": True}
    assert player.played == [paths.voices / "p01.wav"]
    c.post("/api/voices/stop", headers=H)
    assert player.stops >= 1


def test_unavailable_player_reports_not_played(env, paths):
    assert AudioOut(None).play(paths.voices) is False and not AudioOut(None).available


# ---- 認識で選んだら、声が鳴る ----
def test_choosing_a_phrase_with_a_voice_plays_it_otherwise_falls_back(env):
    c, store, paths, player, holder, speak = env
    put(c, "p03", make_wav())
    c.post("/api/speak/start", headers=H); speak.finish(real_clip(2))
    r = c.post("/api/speak/choose", headers=H, json={"phrase_id": "p03"}).json()
    assert r["voice_played"] is True and player.played[-1] == paths.voices / "p03.wav"
    n = len(player.played)
    c.post("/api/speak/start", headers=H); speak.finish(real_clip(0))
    r = c.post("/api/speak/choose", headers=H, json={"phrase_id": "p01"}).json()      # 声のないフレーズ
    assert r["voice_played"] is False and len(player.played) == n
    c.post("/api/speak/start", headers=H); speak.finish(real_clip(1))
    r = c.post("/api/speak/choose", headers=H, json={"negative": True}).json()         # 「フレーズではない動き」は鳴らさない
    assert r["voice_played"] is False and len(player.played) == n


def test_prune_removes_orphans_and_partial_files(env):
    c, store, paths, player, holder, speak = env
    put(c, "p01", make_wav())
    (paths.voices / "p77.wav").write_bytes(make_wav())          # 記録も、フレーズもない孤児
    (paths.voices / ".p01.wav.part").write_bytes(b"x")
    assert VoiceStore(store).prune() == 1
    assert not (paths.voices / "p77.wav").exists() and not (paths.voices / ".p01.wav.part").exists()
    assert (paths.voices / "p01.wav").exists()
