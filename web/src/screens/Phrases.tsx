import { useCallback, useEffect, useState } from "react";
import { BigButton } from "../components/BigButton";
import { NavBar } from "../components/NavBar";
import { api } from "../lib/api";
import type { PhraseInfo } from "../types/phrase";

/** フレーズの追加・並べ替え・修正・削除。録画のあるフレーズは削除できない（追加のあとは、録って、学習し直すと、認識に出る）。 */
const norm = (t: string) => t.normalize("NFC").trim();

export function Phrases() {
  const [rows, setRows] = useState<PhraseInfo[]>([]);
  const [orig, setOrig] = useState<PhraseInfo[]>([]);
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(() => api.phraseInfo().then((r) => { setRows(r.phrases); setOrig(r.phrases); }).catch((e) => setError(String(e.message ?? e))), []);
  useEffect(() => { load(); }, [load]);

  const dirty = JSON.stringify(rows.map((r) => [r.id, r.text])) !== JSON.stringify(orig.map((r) => [r.id, r.text]));
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e));
  const edit = (i: number, v: string) => setRows(rows.map((r, k) => (k === i ? { ...r, text: v } : r)));
  const move = (i: number, d: number) => {
    const j = i + d;
    if (j < 0 || j >= rows.length) return;
    const next = [...rows];
    [next[i], next[j]] = [next[j], next[i]];
    setRows(next);
  };
  const remove = (i: number) => setRows(rows.filter((_, k) => k !== i));

  const save = () => {
    const renamed = rows.filter((r) => r.clips > 0 && orig.find((o) => o.id === r.id)?.text !== r.text);
    if (renamed.length && !window.confirm(
      `録画のあるフレーズの言葉を変えます（${renamed.map((r) => `「${r.text}」`).join("、")}）。\n過去の録画は、前の言葉で録ったものです。誤字の修正だけにして、別の言葉にしたい時は「追加」してください。`)) return;
    setError(""); setMsg("");
    api.putPhrases(rows.map(({ id, text: t }) => ({ id, text: t.trim() }))).then(() => { setMsg("保存しました"); return load(); }).catch(fail);
  };
  const act = (fn: () => Promise<unknown>, done = "") => { setError(""); setMsg(""); fn().then(() => { if (done) setMsg(done); return load(); }).catch(fail); };
  const pick = (id: string) => {
    const input = document.createElement("input");
    input.type = "file"; input.accept = ".wav,audio/wav";
    input.onchange = () => { const f = input.files?.[0]; if (f) act(() => api.putVoice(id, f), "声を登録しました"); };
    input.click();
  };
  /** まとめて取り込み: ファイル名（拡張子を除く）が、フレーズの言葉か id と一致するものを登録する */
  const bulk = (files: FileList | null) => {
    if (!files || !files.length) return;
    const by = new Map<string, PhraseInfo>();
    rows.forEach((r) => { by.set(norm(r.text), r); by.set(r.id.toLowerCase(), r); });
    const ok: string[] = [], skipped: string[] = [];
    const jobs = Array.from(files).map((f) => {
      const name = norm(f.name.replace(/\.[^.]+$/, ""));
      const r = by.get(name) ?? by.get(name.toLowerCase());
      if (!r) { skipped.push(f.name); return Promise.resolve(); }
      return api.putVoice(r.id, f).then(() => { ok.push(r.text); }).catch((e) => { skipped.push(`${f.name}（${e.message ?? e}）`); });
    });
    setError(""); setMsg("");
    Promise.all(jobs).then(() => {
      setMsg(`${ok.length} 件を登録しました${skipped.length ? `。登録できなかったもの: ${skipped.join("、")}` : ""}`);
      return load();
    });
  };
  const add = () => {
    setError(""); setMsg("");
    api.addPhrase(text).then(() => { setText(""); setMsg("追加しました。録画して、学習し直すと、認識に出ます"); return load(); }).catch(fail);
  };

  return (
    <main style={{ padding: 24, maxWidth: 900, margin: "0 auto" }}>
      <NavBar />
      <h1>フレーズ</h1>
      <p style={{ fontSize: 15 }}>
        新しく足すフレーズは、既存のものと<strong>口の形がはっきり違う</strong>言い回し（やや長めのもの）が向いています。
        3 音以下の短い言葉どうしは取り違えやすいので、足したあとは「評価」の取り違え表を確認してください。
        別の日が 2 日以上たまるまで、そのフレーズの評価は出ません。
      </p>
      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <thead><tr><th align="left">フレーズ</th><th align="right">録画</th><th align="right">日数</th><th>モデル</th><th align="left">声</th><th /></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.id}>
              <td><input value={r.text} onChange={(e) => edit(i, e.target.value)} style={{ width: "100%", fontSize: 18 }} /></td>
              <td align="right">{r.clips} 本</td>
              <td align="right">{r.days}</td>
              <td align="center">{r.in_model ? "✓" : "—"}</td>
              <td style={{ whiteSpace: "nowrap" }}>
                {r.voice ? <span title={r.voice.text_matches ? "" : `登録した時の言葉: ${r.voice.text}`}>
                  {r.voice.text_matches ? "✓" : "⚠ 言葉が変わっています"} {(r.voice.duration_ms / 1000).toFixed(1)} 秒{" "}
                  <button onClick={() => act(() => api.playVoice(r.id))}>▶ 試聴</button>{" "}
                </span> : <span style={{ color: "#777" }}>なし（標準の読み上げ）{" "}</span>}
                <button onClick={() => pick(r.id)} disabled={dirty}>{r.voice ? "差し替え" : "WAV を選ぶ"}</button>
                {r.voice && <>{" "}<button onClick={() => window.confirm(`「${r.text}」の声を削除します。`) && act(() => api.deleteVoice(r.id), "声を削除しました")}>削除</button></>}
              </td>
              <td style={{ whiteSpace: "nowrap" }}>
                <button onClick={() => move(i, -1)} disabled={i === 0}>▲</button>{" "}
                <button onClick={() => move(i, 1)} disabled={i === rows.length - 1}>▼</button>{" "}
                <button onClick={() => remove(i)} disabled={r.clips > 0 || rows.length <= 1}
                        title={r.clips > 0 ? "録画のあるフレーズは削除できません" : ""}>削除</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        <BigButton tone="primary" onClick={save} disabled={!dirty}>変更を保存</BigButton>
        {dirty && <BigButton onClick={() => setRows(orig)}>変更を取り消す</BigButton>}
        {msg && <span style={{ color: "#161", fontSize: 18 }}> {msg}</span>}
      </p>
      <h2>声（WAV）</h2>
      <p style={{ fontSize: 15 }}>
        フレーズごとの声（WAV、16bit の PCM）を登録すると、認識で選ばれたときに、アプリがその声を鳴らします（なければ標準の読み上げ）。
        ファイル名は、フレーズの言葉そのまま（例: <code>痛い.wav</code>）にすると、まとめて取り込めます。本人の声のデータなので、フレーズを消すと一緒に消えます。
      </p>
      <p>
        まとめて取り込み: <input type="file" accept=".wav,audio/wav" multiple disabled={dirty} onChange={(e) => { bulk(e.target.files); e.target.value = ""; }} />
      </p>
      <h2>フレーズを追加</h2>
      <p>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="例: 水がほしい" disabled={dirty}
               style={{ fontSize: 22, width: "60%", padding: 8 }} />{" "}
        <BigButton onClick={add} disabled={!text.trim() || dirty}>追加</BigButton>
      </p>
      {dirty && <p style={{ color: "#a60" }}>未保存の変更があります。先に保存（または取り消し）してください。</p>}
      {error && <p role="alert" style={{ color: "crimson", fontSize: 18 }}>{error}</p>}
    </main>
  );
}
