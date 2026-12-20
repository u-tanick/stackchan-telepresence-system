# stackchan-telepresence-system

**ｽﾀｯｸﾁｬﾝ（M5Stack CoreS3）× Web会議 テレプレゼンスシステム**

物理的に現地へ参加できない遠隔参加者が、テーブル上に置かれたｽﾀｯｸﾁｬﾝを自身の分身（アバター）として操作し、**視線（首振り）の制御・視点カメラ映像の共有・3つの表示モード切替（顔アバター＋リップシンク／通常映像／プライバシー保護モザイク映像）** を実現するテレプレゼンスシステムです。

MVP では **Discord Bot ボタン UI（`/stackchan`）**（スマホ・タブレット・PC からタップ操作可能）および **USB-C 有線 1 本（給電＋バイナリ通信）** を採用しています。通話は Discord のほか、**Google Meet / Jitsi Meet 等の別 Web会議ツール＋Discord Bot ボタン専用** の構成にも対応しています。

---

## システム構成

```
[遠隔参加者 (PC / スマホ / タブレット)]
   │  Web会議通話 (Discord / Google Meet / Jitsi) ＋ Discord BotボタンUI (/stackchan)
   ▼
[現地 PC (Windows / Python)]
   ├── Discord Bot (discord.py) ─────────► 首振り・3モード切替・表情コマンド
   ├── 音声レベル抽出 (WASAPI / pycaw) ──► 顔モード時リップシンク送信
   ├── 画面キャプチャ (mss / OpenCV) ────► 映像／プライバシー保護(10x10モザイク) JPEG送信
   └── 仮想Webカメラ (OBS Virtual Cam) ◄── CoreS3 内蔵カメラ映像配信
   │
   │  USB-C 1本 (STP v1 バイナリプロトコル + CRC16)
   ▼
[ｽﾀｯｸﾁｬﾝ (M5Stack CoreS3 + M5/Takao Base + SCS0009 x2)]
   ├── GC0308 内蔵カメラ ──► QVGA JPEG ストリーミング
   ├── ディスプレイ 3モード ──► 顔モード / 映像モード / プライバシー保護モード
   ├── 画面タップメニュー ──► 現在のモード以外の2ボタン表示・枠外タップで閉じる
   └── SCS0009 サーボ制御 ──► 可動域リミット保護＋静止時トルク自動解除
```

---

## リポジトリ構成

```
stackchan-telepresence-system/
├── firmware/                    # M5Stack CoreS3 用 ESP-IDF v5.5 ファームウェア (C++20)
│   ├── CMakeLists.txt
│   ├── sdkconfig.defaults       # CoreS3 16MB Flash / Quad PSRAM / GC0308 設定
│   └── main/
│       ├── app_main.cpp         # 起動シーケンス
│       ├── board_hal.*          # M5Unified 初期化・M5Base(PY32)/TakaoBase 自動判別
│       ├── scs_servo.*          # Feetech SCS0009 サーボ制御・可動域保護・トルク自動解除
│       ├── camera_capture.*     # GC0308 DVP カメラ取得・JPEG変換・配信タスク
│       ├── avatar_renderer.*    # ｽﾀｯｸﾁｬﾝ顔描画（まばたき・視線・リップシンク・表情）
│       ├── display_task.*       # 3モード表示・画面タップ2ボタン切替メニュー・確認音
│       ├── protocol.*           # USB-Serial/JTAG STP v1 フレーミング・ログ転送
│       └── shared_state.hpp     # スレッドセーフ共有状態
├── pc/                          # 現地 PC 側ブリッジ・検証ツール・Discord Bot (Python)
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── .env.example
│   ├── telepresence/
│   │   ├── protocol.py          # STP v1 バイナリエンコーダ／パーサ
│   │   ├── device.py            # USB シリアルクライアント（自動検出・再接続・状態同期）
│   │   ├── audio_meter.py       # Windows WASAPI 出力音量ピーク取得（リップシンク用）
│   │   ├── video_source.py      # 画面範囲 / Webカメラ / テストカード映像ソース
│   │   ├── virtual_cam.py       # OBS Virtual Camera 出力（未導入時は自動フォールバック）
│   │   ├── controller.py        # モード連動帯域最適化ブリッジ
│   │   ├── local_gui.py         # Stage 1 ローカル検証コンソール（OpenCV GUI）
│   │   ├── discord_bot.py       # Stage 2 Discord Bot ボタン操作パネル
│   │   ├── select_region.py     # 遠隔参加者映像の画面キャプチャ範囲選択ツール
│   │   └── cli.py               # 統合 CLI (`probe`, `verify-stage1`, `local`, `discord`, `select-region`)
│   ├── scripts/                 # 用途別 PowerShell 起動スクリプト (`start-discord.ps1` 等)
│   └── tests/                   # pytest ユニットテスト
└── docs/
    ├── html_user_guide/             # 図解入り HTML ユーザーマニュアル（ブラウザで開いて閲覧）
    │   ├── stackchan_onsite_guide.html # 現地ホスト（設営・配信側）向けガイド
    │   ├── stackchan_remote_guide.html # 遠隔参加者向けガイド
    │   └── usage_illustration.png      # 利用イメージ図解
    └── md_manual/                   # Markdown 技術・手順ドキュメント
        ├── protocol.md                  # USB バイナリプロトコル仕様 (STP v1)
        ├── setup_guide.md               # セットアップ手順書（新規PC・OBS・Discord Bot作成/招待・FW書き込み）
        ├── verification_stage1_local.md # Stage 1 ローカル検証手順書（PC＋USB接続のみ）
        └── verification_stage2_discord.md # Stage 2 Web会議検証手順書（Discord / Google Meet・Jitsi連携）
```

---

## クイックスタート（新規 Windows PC 向け）

> **Note:** 手元の CoreS3 にファームウェアが書き込み済みの場合、ESP-IDF は不要で以下の PC 側手順だけで動作します。ファームウェアのビルド・書き込みが必要な場合は [docs/md_manual/setup_guide.md §8](docs/md_manual/setup_guide.md#8-初回fw変更時のみcores3-ファームウェアのビルドと書き込み) を参照してください。
> また、図解入りのユーザーマニュアルは [docs/html_user_guide/stackchan_onsite_guide.html](docs/html_user_guide/stackchan_onsite_guide.html)（現地ホスト向け）および [docs/html_user_guide/stackchan_remote_guide.html](docs/html_user_guide/stackchan_remote_guide.html)（遠隔参加者向け）をブラウザで開いて閲覧できます。

### 1. クローンと Python 環境構築
```powershell
git clone https://github.com/u-tanick/stackchan-telepresence-system.git
cd stackchan-telepresence-system\pc

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
.\.venv\Scripts\python.exe -m pip install pyvirtualcam
```

OBS Studio の導入・仮想カメラ登録・Discord Bot の作成／既存サーバーへの招待・`DISCORD_BOT_TOKEN` の Windows ユーザー環境変数設定（推奨ハイブリッド構成）の詳細は **[docs/md_manual/setup_guide.md](docs/md_manual/setup_guide.md)** を参照してください。

### 2. Stage 1：ローカル検証（PC ＋ USB接続ｽﾀｯｸﾁｬﾝのみ）
```powershell
cd stackchan-telepresence-system\pc

# 疎通・ハードウェア確認
.\.venv\Scripts\python.exe -m telepresence probe

# 自動ハードウェア検証（首振り・カメラ・顔モード・映像モード）
.\.venv\Scripts\python.exe -m telepresence verify-stage1

# 対話型ローカル検証コンソール（キーボードで首振り・モード切替・映像確認）
.\.venv\Scripts\python.exe -m telepresence local --synthetic-audio
```
詳細は [docs/md_manual/verification_stage1_local.md](docs/md_manual/verification_stage1_local.md) を参照してください。

### 3. Stage 2：Web会議連携（Discord BotボタンUI ＋ OBS Virtual Camera）
```powershell
cd stackchan-telepresence-system\pc

# （初回のみ）Web会議画面の遠隔参加者枠を選択
.\.venv\Scripts\python.exe -m telepresence select-region --output capture_region.json

# Discord Bot + テレプレゼンス中継を起動（DISCORD_BOT_TOKEN は Windows ユーザー環境変数に設定推奨）
.\.venv\Scripts\python.exe -m telepresence discord

# Bot 操作だけ先にテストカードで確認したい場合
.\.venv\Scripts\python.exe -m telepresence discord --video-source testcard
```
Discord チャンネルで `/stackchan` を実行すると、上下左右（固定 15°/10°）・`正面` 復帰・3 つの専用表示モードボタン（`表示モード：ｽﾀｯｸﾁｬﾝの顔`／`表示モード：カメラ映像（そのまま）`／`表示モード：カメラ映像（プライバシー保護）`、選択中は緑ハイライト＆CoreS3 タッチ切替時も自動同期）・6 表情切替（通常／うれしい／おどろき／怒った／かなしい／ぎもん）の 18 ボタン操作パネル（バッテリー残量表示付き）と、直下にサブパネル（`✨ キラキラ` LED バー点灯トグル、`🕺 ドパガキダンス` 138 BPM パーティーダンストグル、4 段階音量ボタン `🔇 ミュート`／`🔉 小`／`🔊 中`／`📢 大`）が表示されます。複数人会議での運用パターン（オープン操作／ロール制限／スピーカービュー連携）、スマホ（Android / iPhone）参加時のコツ、Google Meet / Jitsi 併用手順は [docs/md_manual/verification_stage2_discord.md](docs/md_manual/verification_stage2_discord.md) を、既存サーバーへの Bot 招待 3 パターンは [docs/md_manual/setup_guide.md §4.3](docs/md_manual/setup_guide.md#43-既存共有サーバーへ-bot-を招待する手順権限に応じた-3-パターン) を参照してください。

---

## テスト実行（PC 側ユニットテスト）

```powershell
cd stackchan-telepresence-system\pc
.\.venv\Scripts\python.exe -m pytest -v
```

---

## ロードマップ（Roadmap）

### MVP（現在：Windows ホスト PC 対象）
- **現地ホスト PC**: Windows ＋ USB-C 接続の CoreS3（`M5_BASE` / `TakaoBase` 自動判別）、OBS Virtual Camera（`pyvirtualcam`）、顔モード時の Windows WASAPI（`pycaw`）リップシンク、映像モード時の画面領域キャプチャ（`select-region`）
- **遠隔操作**: Discord Bot ボタン UI（`/stackchan`）。Discord 通話内での利用に加え、別 Web会議ツール（Google Meet / Zoom / Jitsi Meet 等）と併用する単一アカウント運用にも対応
- **遠隔参加者の端末**: PC・Android・iPhone からコード変更なしでそのまま利用可能
  - ※iPhone で別会議ツールを併用する場合は、バックグラウンド移行時もカメラを維持できるようモバイル Web ブラウザではなく **Discord / Google Meet / Zoom 等のネイティブアプリ** の利用を推奨（iPhone は PiP、Android は画面分割または PiP を併用）
- **現在ステータス**: Stage 1（ローカル実機検証）完了、Stage 2 事前準備完了（対象サーバーへの Bot 招待および実通話検証待ち）

### Post-MVP（今後の拡張予定）
- **macOS ホスト PC 対応（顔モードの音声リップシンク含む）**
  - USB シリアル自動検出、Discord Bot、`mss` 画面キャプチャ（macOS の画面収録権限付与）、`pyvirtualcam` / OBS Virtual Camera は概ねそのまま再利用可能
  - Windows 専用の WASAPI（`pycaw`）に代わる macOS システム音声ピーク取得バックエンドを追加し、Mac ホストでも顔モードのリップシンクに対応予定。評価候補：
    - **案 A**: BlackHole 仮想オーディオドライバ ＋ macOS「複数出力装置」＋ Python `sounddevice`（最小実装で既存の `LipSyncEnvelope` を再利用可能）
    - **案 B**: macOS 13 以降の `ScreenCaptureKit` 音声キャプチャ（軽量 Swift ヘルパー経由。協力者側の仮想ドライバ導入が不要）
- **スマートフォン（Android / iPhone）遠隔参加者の UX 改善**
  - 映像モードのアスペクト比維持リサイズ拡充（現行のレターボックス表示に加えてセンタークロップ切替等を検討し、縦向き 9:16 のスマホ映像を 320×240 (4:3) の CoreS3 画面で横伸びさせず見やすく表示）
  - 画面幅の狭いスマートフォン（小型 iPhone 等）で 4 ボタン横並びが折り返す場合の、コンパクトな Discord ボタンラベル／レイアウト調整
