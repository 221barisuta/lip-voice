"""フレーズごとの声（WAV）の登録・削除・試聴の API。本体は、そのままの WAV を受け取る（読みながら、上限を超えたら切る）。"""
from fastapi import FastAPI, HTTPException, Request

from ..audio_out import AudioOut
from ..settings import SettingsHolder
from ..storage.voices import VoiceStore


def register(app: FastAPI, voices: VoiceStore, audio: AudioOut, holder: SettingsHolder) -> None:
    @app.put("/api/voices/{phrase_id}")
    async def put_voice(phrase_id: str, request: Request):
        limit = int(holder.get().max_voice_mb * 1024 * 1024)
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise HTTPException(413, f"大きすぎます（{holder.get().max_voice_mb:g}MB まで）")
        chunks, size = [], 0
        async for c in request.stream():                      # Content-Length を信用せず、読みながら上限を確かめる
            size += len(c)
            if size > limit:
                raise HTTPException(413, f"大きすぎます（{holder.get().max_voice_mb:g}MB まで）")
            chunks.append(c)
        audio.stop()                                          # Windows で、鳴っているファイルは置き換えられないため
        try:
            return {"voice": voices.save(phrase_id, b"".join(chunks))}
        except KeyError:
            raise HTTPException(404, "そのフレーズがありません")

    @app.delete("/api/voices/{phrase_id}")
    def delete_voice(phrase_id: str):
        audio.stop()
        voices.delete(phrase_id)
        return {"ok": True}

    @app.post("/api/voices/{phrase_id}/play")
    def play_voice(phrase_id: str):
        path = voices.path_for(phrase_id)
        if path is None:
            raise HTTPException(404, "声が登録されていません")
        return {"played": audio.play(path)}

    @app.post("/api/voices/stop")
    def stop_voice():
        audio.stop()
        return {"ok": True}
