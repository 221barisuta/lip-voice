# lip-voice

口パク（声を出さない口の動き）をカメラで読み取り、登録した定型フレーズを判定して音声で再生するアプリ。
声を失ったが口は動かせる人（気管切開後の ALS 患者など）が、自分のフレーズを自分専用のモデルで認識させることを目指す。

## 特徴
- **利用者の PC の中だけで動く。ネットがなくても動く**（初回に顔検出のモデルを取得するときだけネットが必要）
- 顔全体の映像は PC の外に出さない。保存するのは口元の切り出しと特徴点だけ
- 利用者のデータで学習し、口の動きの変化に合わせて再学習できる
- データはプロフィールごとのフォルダに保存。バックアップは Google ドライブの同期フォルダへ（予定）

## 状態
ステップ2a（収集基盤）と 2b（学習・評価・テスト用の認識画面・評価画面）まで実装済み（合成データと、動画ファイルをカメラにした環境で確認。実機は未確認）。バックアップ（2c）、常時監視と夜間アラート（ステップ3）はこれから。
詳細は [docs/spec.md](docs/spec.md)。以前の Google ログイン + Cloud Run 版は、コミット `e83e7e7` までの履歴に残っている。

## セットアップ（開発: Mac / Linux）
Python 3.12 以上（3.13 を推奨）、Node 22 以上が必要。
Mac で `node -v` が 22 未満のときは、そのターミナルで `export PATH="/opt/homebrew/opt/node@22/bin:$PATH"; hash -r` を実行してから `setup-dev.sh` を実行する（`~/.zshrc` に node@20 が書いてあると、新しいターミナルでは元に戻る）。
```
scripts/setup-dev.sh          # Python の環境、画面のビルド、顔検出モデルの取得
app/.venv/bin/lipvoice run --open
```
- カメラの番号を調べる: `lipvoice cameras`。指定して起動: `lipvoice run --source 1`
- 動画ファイルをカメラの代わりに使う（試験用）: `lipvoice run --source 動画.mp4`
- 実機の確認（Day 0）: `lipvoice bench`（1 段目: 静止 20 秒で顔の検出率・fps・処理時間・傾き・ノイズ、2 段目: 口パク 10 秒で SNR と閾値の候補。結果は `logs/bench-*.json`）。手順は [docs/day0-checklist.md](docs/day0-checklist.md)
- データの整合性を検査する: `lipvoice check`（`--repair` で孤児ファイルを退避）
- Mac では初回に、ターミナル（または使っているアプリ）にカメラの許可を出す

## 試験の手順（開発者の顔で、3 日分をまとめて集めて、学習 → 評価 → 認識まで確かめる）
```
scripts/setup-dev.sh --train                              # 初回のみ（学習用の torch も入れる）
app/.venv/bin/lipvoice --profile test run --open         # 収集・認識・評価の画面
```
1. 収集画面の「設定 → 試験用」で、**撮影日の上書き**を `day1` にし、**自動保存**をオンにする。「1 セッションの長さ」を 60 分にする
2. スペースを離して口パクする（口が止まると自動で終わり、保存して次のフレーズへ）。10 フレーズ × 10 回 = 100 本
3. 撮影日を `day2`（100 本。照明や姿勢を変える）、`day3`（10 フレーズ × 5 回 = 50 本）に変えて続ける。「フレーズではない動き」（あくび、咳、口を湿らせる、飲み込み、自由な口パク）も、各日に数本ずつ録る
4. アプリを止めて（Ctrl+C）、学習と評価: `app/.venv/bin/lipvoice --profile test train`（数分）
5. もう一度起動して、「認識（テスト）」で試し、「評価」で正解率・取り違え表・自動発話の判断材料を見る
6. 試験が終わったら、撮影日の上書きと自動保存を**オフ（空）に戻す**。実際の収集は別のプロフィール（`--profile patient` など）で行う

合成データで流れだけ確かめる（収集不要）: `lipvoice --profile synth synth` → `lipvoice --profile synth train`

## 患者さんの PC（Windows 11）への導入
```
scripts/make-release.sh            # Mac で。release/lipvoice-win-<版>.zip（約 140MB）ができる
```
zip を USB で PC に持っていき、展開して `install.cmd` を実行する（管理者権限は不要。VC++ ランタイムが無い PC だけ許可を求める）。
専用の Python・依存・顔検出モデルを `C:\LipVoice` に入れ、デスクトップに `LipVoice` と `LipVoice check (bench)` ができる。導入時にネットは要らない。
消すときは `C:\LipVoice` とショートカットを削除するだけ。確認の手順は [docs/day0-checklist.md](docs/day0-checklist.md)。
導入済みの PC のコードだけを更新するときは `scripts/make-update.sh`（約 150KB の zip、`update.cmd` を実行）。
Windows 実機での導入と bench は動いた（カメラ・顔検出の確認は進行中）。
カメラ・顔検出・視線入力ソフトとの同居は、実機での確認が必要（CI の windows-latest で、テストと、wheel だけでのオフライン導入は確認している）。

## 実際の収集（患者さん本人の PC。特徴点だけを保存）
- スペースキーを押して離すと録画が始まり、口が止まって 1 秒（または 10 秒）で自動で終わる。Enter＝保存、Backspace＝撮り直し、Esc＝中止。大きなボタンも使える
- 導入時に、実際の姿勢・カメラの角度で `lipvoice bench`（Day 0 の確認）を実行する。顔の検出率、fps、処理時間、顔の傾き、静止時のノイズが出る
- 患者さん本人のデータは、本人の PC（プロフィールを分ける）で、特徴点だけを保存する。動画をそのまま PC の外に出さない

## 自動開始（患者さん本人が、自分で収集する）
設定で「自動で録る」ボタンを出し（既定は OFF）、画面のボタンを押している間だけ、口を動かすと録画が自動で始まる（スペースキー不要）。自動で撮ったものは「未確認」で、**データ画面で確認するまで、学習に使わない**。画面を閉じる・隠すと自動で止まる。視線入力ソフトを優先するため、処理が重い時は、検出の頻度を自動で下げる。詳細は [docs/spec.md](docs/spec.md) 7.1。

## 本人の声（WAV）の登録
「フレーズ」タブで、フレーズごとの声（**16bit PCM の WAV**）を登録できる。ファイル名をフレーズの言葉そのまま（例: `痛い.wav`）にすると、まとめて取り込める。認識で選ばれると、**アプリ本体が**その声を鳴らす（Windows は標準機能。ブラウザの自動再生の制限を受けない）。なければ標準の読み上げ。声は本人のデータなので、フレーズを消すと一緒に消え、`export` には `--with-voices` を付けた時だけ含まれる。声の作成は、このリポジトリの外で行う。

## 自動学習（運用）
既定は「毎晩」（日付の切り替えの 1 時間後、新しいデータがある時だけ、DTW のみ、別プロセス・低い優先度）。評価の基準（既定は上位 3 が 70% 以上）を満たす時だけ、新しいモデルを自動で使い始める。満たさない時は、評価画面に理由と「この版を使う」が出る。評価画面の「今すぐ学習し直す」で手動の実行もできる。設定は収集画面の「設定 → 自動学習」。詳細は [docs/spec.md](docs/spec.md) 8.6。

## 学習・評価・モデル
- `lipvoice train`: 日ごとの交差検証（その日を評価、残りの日で学習）で A（DTW）と B（1D-CNN）を評価し、全日で学習し直したモデルを `models/<日時>/` に保存して使う（`--no-cnn` で A のみ、`--epochs`、`--use-duration`）
- `lipvoice models`: 版の一覧。`lipvoice models --activate <版>` でロールバック
- 評価は撮影日で分ける（ランダムに分けない）。日付が 1 日分しかないと評価できない

## データの持ち出し・取り込み（患者さんの PC ⇄ Mac）
```
lipvoice --home C:\LipVoice\data --profile patient export E:\                 # 患者さんの PC → USB（特徴点のみ。--with-video で口元動画も）
lipvoice --home ~/LipVoice-patient import /Volumes/USB/lipvoice-export-patient-...    # Mac で、空のプロフィールに取り込む（--as-profile で名前を変える）
lipvoice --profile patient export /Volumes/USB --models-only --force                  # Mac で学習したモデルだけを書き出す
lipvoice --home C:\LipVoice\data --profile patient import-models E:\lipvoice-export-... --activate   # PC にモデルを追加して使う
```
- 書き出しは、起動中でもよい（SQLite の backup で整合したスナップショット）。`manifest.json`（各ファイルの SHA-256）を最後に書き、取り込み時に全ファイルを検証する。壊れた・余分な・不正なパスのファイルがあれば、取り込まない
- 取り込みは、空のプロフィールにだけ。すでにデータがあるプロフィールには入れない（上書きしない）。モデルの追加（`import-models`）も、同じ名前の別内容の版は拒否する
- 試験用の撮影日の上書きが設定されたままだと、書き出さない（`--force` で許可）。取り込む設定からは、試験用・この PC 固有の値（撮影日の上書き、自動保存、カメラ）を除く
- 口元の動画は、既定では含めない（学習は特徴点だけを使う）。顔由来のデータなので、USB は BitLocker To Go などで暗号化することを勧める

## データの置き場所
`~/LipVoice/<プロフィール>/`（`LIPVOICE_HOME` と `--profile` で変更）。中身は `config.json`、`lipvoice.db`、`clips/`、`models/`。
1 クリップは約 200KB（250 本で約 50MB）。開発者のテストデータと本人のデータは、別のプロフィールにする。

## 開発
```
cd app && .venv/bin/python -m pytest        # テスト
cd web && npm run dev                       # 画面の開発（別端末で LIPVOICE_TOKEN=dev lipvoice run --dev、VITE_LIPVOICE_TOKEN=dev）
```

## 安全上の前提
- 緊急の呼び出しはこの仕組みに頼らない。既存の手段を併用する
- 自動発話は、取り違えが少ないと確認できるまで OFF
- 顔由来のデータは、OS のディスク暗号化で守る（Mac は FileVault、Windows はデバイスの暗号化）

## ライセンス
MIT
