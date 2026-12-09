"""自動開始（口の動きで録画が始まる。収集用）の API。作動させるのは、画面の大きなボタンだけ。画面は 1 秒ごとに許可を更新する。"""
from fastapi import FastAPI

from ..collect import CollectSession, StateError
from ..engine import Engine
from ..settings import SettingsHolder


def register(app: FastAPI, engine: Engine, collect: CollectSession, holder: SettingsHolder, speak=None) -> None:
    @app.post("/api/auto/arm")
    def arm():
        if not holder.get().auto_start_enabled:
            raise StateError("自動開始は、設定でオフになっています")
        live = engine.snapshot()
        if live.camera != "ok":
            raise StateError("カメラが使えません")
        if not live.face_found:
            raise StateError("顔が検出できていません。カメラの正面に顔を向けてください")
        if collect.phase != "idle":
            raise StateError("いまは始められません（録画中・確認中・セッション終了）")
        if speak is not None and speak.phase != "idle":
            raise StateError("認識の途中です")
        engine.autostart.arm()
        return {"armed": True}

    @app.post("/api/auto/renew")
    def renew():
        engine.autostart.renew()                    # 画面が見えている間だけ、1 秒ごとに呼ばれる。3 秒途絶えたら自動で止まる
        return {"armed": engine.autostart.armed, "message": engine.autostart.message}

    @app.post("/api/auto/disarm")
    def disarm():
        engine.autostart.disarm()
        return {"armed": False}
