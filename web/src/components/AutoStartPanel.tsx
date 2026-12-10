import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { CollectState, LiveInfo, SettingsPayload } from "../types/live";
import { BigButton } from "./BigButton";

/**
 * 自動開始（口の動きで録画が始まる）の、大きなボタンと表示。作動させるのは、このボタンを押した時だけ（既定は OFF、起動のたびに解除）。
 * 画面が見えている間だけ、1 秒ごとに許可を更新する。画面を閉じる・隠す・固まると、3 秒で止まる。
 */
export function AutoStartPanel({ live, c, onError }: { live: LiveInfo; c: CollectState; onError: (m: string) => void }) {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    const load = () => api.settings<SettingsPayload>().then((r) => setEnabled(r.settings.auto_start_enabled)).catch(() => undefined);
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (!live.auto_armed) return;
    const t = setInterval(() => { if (document.visibilityState === "visible") api.autoRenew().catch(() => undefined); }, 1000);
    return () => clearInterval(t);
  }, [live.auto_armed]);
  if (!enabled) return null;

  const toggle = () => { onError(""); (live.auto_armed ? api.autoDisarm() : api.autoArm()).catch((e) => onError(String(e.message ?? e))); };
  const next = c.mode === "phrase" ? c.phrase.text : c.negative_label ?? "";
  return (
    <section style={{ border: "2px solid #1a6", borderRadius: 12, padding: "8px 16px", margin: "8px 0" }}>
      <BigButton tone={live.auto_armed ? "danger" : "primary"} onClick={toggle} disabled={!live.auto_armed && c.phase !== "idle"}
                 style={{ minHeight: 80, fontSize: 28 }}>
        {live.auto_armed ? "自動で録るのを止める" : "自動で録る（口を動かすと始まります）"}
      </BigButton>
      {live.auto_armed && (
        <div style={{ fontSize: 30, margin: "8px 0" }}>
          {c.phase === "recording" ? "録っています…口を閉じると終わります" : <>次は「<strong>{next}</strong>」</>}
          {c.last_saved && c.phase !== "recording" && <div style={{ fontSize: 22, color: "#161" }}>撮れました ✓ 「{c.last_saved.label}」（自動で {live.auto_saved} 本）</div>}
        </div>
      )}
      {!live.auto_armed && live.auto_message && <p style={{ color: "#a60", fontSize: 18 }}>{live.auto_message}</p>}
      <p style={{ fontSize: 13, margin: "4px 0" }}>
        自動で撮ったものは「未確認」として保存され、<strong>データ画面で確認するまで、学習に使われません</strong>。
        画面を閉じたり、隠したりすると、自動で止まります。
      </p>
    </section>
  );
}
