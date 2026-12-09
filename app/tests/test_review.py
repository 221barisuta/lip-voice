"""未確認（自動で保存した）クリップ: 確認されるまで、学習・評価に使わない。確認は、OK / フレーズではない動き / 削除。"""
import pytest
from fastapi.testclient import TestClient

from lipvoice.api.app import create_app
from lipvoice.collect import CollectSession
from lipvoice.ml.data import load_items, select_rows
from lipvoice.ml.features import FeatureConfig
from lipvoice.ml.synthetic import generate_into_store
from lipvoice.settings import SettingsHolder
from lipvoice.storage.store import ClipRecord, Store

from .test_collect_api import H, PORT, TOKEN, FakeEngine, make_clip

PHRASES = ["p01", "p02", "p03"]


@pytest.fixture
def env(paths):
    holder = SettingsHolder(paths.config)
    store = Store(paths, holder.get)
    generate_into_store(store, [3, 3], PHRASES, {"あくび": 2}, seed=1)
    collect = CollectSession(store, holder.get)
    app = create_app(FakeEngine(collect), store, collect, holder, port=PORT, token=TOKEN, models_root=paths.models)
    yield TestClient(app, base_url=f"http://127.0.0.1:{PORT}"), store, collect, paths


def add_pending(store, n=2, phrase="p01"):
    ids = []
    for _ in range(n):
        clip = make_clip()
        rec = ClipRecord(kind="phrase", phrase_id=phrase, session_id="auto", duration_ms=clip.duration_ms, frame_count=clip.frame_count,
                         fps_measured=30.0, detected_ratio=1.0, stop_reason="still", width=640, height=480, pending_review=True)
        ids.append(store.save_clip(rec, clip.to_npz(), b"\x1a\x45\xdf\xa3webm"))
    return ids


def test_pending_clips_are_excluded_from_training_until_confirmed(env):
    c, store, collect, paths = env
    base = len(select_rows(store))
    ids = add_pending(store, 3)
    assert store.pending_count() == 3 and len(select_rows(store)) == base          # 学習・評価に使わない
    assert len(load_items(store, FeatureConfig())) == base
    assert c.post("/api/review", headers=H, json={"ids": ids[:2], "action": "ok"}).json() == {"done": 2, "pending": 1}
    assert len(select_rows(store)) == base + 2                                      # 確認されたものだけ入る


def test_review_negative_converts_to_a_negative_example(env):
    c, store, collect, paths = env
    (cid,) = add_pending(store, 1, "p02")
    r = c.post("/api/review", headers=H, json={"ids": [cid], "action": "negative"}).json()
    assert r["pending"] == 0
    row = next(x for x in store.clip_rows() if x["id"] == cid)
    assert row["kind"] == "negative" and row["phrase_id"] is None and row["negative_label"] == "自動収集の誤検知"
    assert any(it.id == cid and it.kind == "negative" for it in load_items(store, FeatureConfig()))


def test_review_delete_removes_files_and_records(env):
    c, store, collect, paths = env
    ids = add_pending(store, 2)
    lm = store.clip_path(next(x for x in store.clip_rows() if x["id"] == ids[0])["landmarks_path"])
    assert lm.exists()
    c.post("/api/review", headers=H, json={"ids": ids, "action": "delete"})
    assert not lm.exists() and store.pending_count() == 0 and all(x["id"] not in ids for x in store.clip_rows())
    assert store.db.execute("SELECT COUNT(*) FROM clip_review").fetchone()[0] == 0


def test_list_flags_pending_and_filters(env):
    c, store, collect, paths = env
    ids = add_pending(store, 2)
    allr = c.get("/api/clips?limit=500", headers=H).json()
    assert allr["pending_total"] == 2 and sum(x["pending"] for x in allr["clips"]) == 2
    only = c.get("/api/clips?pending=true", headers=H).json()
    assert only["total"] == 2 and {x["id"] for x in only["clips"]} == set(ids)
    assert c.get("/api/stats", headers=H).json()["pending_review"] == 2


def test_review_ignores_unknown_and_already_confirmed_ids_and_bad_action(env):
    c, store, collect, paths = env
    (cid,) = add_pending(store, 1)
    confirmed = next(x["id"] for x in store.clip_rows() if x["id"] != cid)
    r = c.post("/api/review", headers=H, json={"ids": [confirmed, "0" * 32, "bad"], "action": "delete"}).json()
    assert r["done"] == 0 and any(x["id"] == confirmed for x in store.clip_rows())           # 未確認でないものは、消えない
    assert c.post("/api/review", headers=H, json={"ids": [cid], "action": "x"}).status_code == 422
    assert c.post("/api/review", headers=H, json={"ids": ["a"] * 501, "action": "ok"}).status_code == 422


def test_auto_trainer_ignores_pending_clips(env):
    from lipvoice.ml.auto_train import AutoTrainer
    from types import SimpleNamespace
    c, store, collect, paths = env
    tr = AutoTrainer(paths, store, store.settings, SimpleNamespace(phase="idle", reload_model=lambda: None), collect)
    assert tr.has_new_data()                                                                  # 最初のモデルがない
    add_pending(store, 5)
    ids = {r["id"] for r in select_rows(store)}
    assert not (store.pending_ids() & ids)
