export interface Phrase {
  id: string;
  text: string;
}

/** フレーズ編集画面の 1 行（本数・日数・モデルに入っているか） */
export interface PhraseInfo extends Phrase {
  clips: number;
  days: number;
  in_model: boolean;
  /** 登録した声（WAV）。言葉が登録時と違うと text_matches が false */
  voice: { size: number; duration_ms: number; text: string; text_matches: boolean } | null;
}
