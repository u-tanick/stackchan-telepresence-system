# stackchan-telepresence-system

**ｽﾀｯｸﾁｬﾝ（M5Stack CoreS3）× Web会議 テレプレゼンスシステム**

物理的に現地へ参加できない遠隔参加者が、テーブル上に置かれたｽﾀｯｸﾁｬﾝを自身の分身（アバター）として操作し、**視線（首振り）の制御・視点カメラ映像の共有・顔アバター（リップシンク）と参加者映像の 2 モード切替** を実現するテレプレゼンスシステムです。

MVP では **Discord ＋ BotボタンUI**（スマホ・タブレット・PC からタップ操作可能）および **USB-C 有線 1 本（給電＋バイナリ通信）** を採用しています。

---

## システム構成

```
[遠隔参加者 (PC / スマホ / タブレット)]
   │  Discord 通話（音声・ビデオ）＋ BotボタンUI (/stackchan)
   ▼
[現地 PC (Windows / Python)]
   ├── Discord Bot (discord.py) ─────────► 首振り・モード・表情コマンド
   ├── 音声レベル抽出 (WASAPI / pycaw) ──► 顔モード時リップシンク送信
   ├── 画面キャプチャ (mss / OpenCV) ────► 映像モード時 320x240 JPEG送信
   └── 仮想Webカメラ (OBS Virtual Cam) ◄── CoreS3 内蔵カメラ映像配信
   │
   │  USB-C 1本 (STP v1 バイナリプロトコル + CRC16)
   ▼
[ｽﾀｯｸﾁｬﾝ (M5Stack CoreS3 + M5/Takao Base + SCS0009 x2)]
   ├── GC0308 内蔵カメラ ──► QVGA JPEG ストリーミング
   ├── ディスプレイ 2モード ──► ｽﾀｯｸﾁｬﾝ顔モード / Web参加者表示モード
   ├── 画面長押し (1.2秒) ──► プログレスバー＋確認音＋双方向モード同期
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
│       ├── display_task.*       # 2モード表示・1.2秒タッチ長押し切替UI・確認音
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
│   └── tests/                   # pytest ユニットテスト
└── docs/
    ├── protocol.md                  # USB バイナリプロトコル仕様 (STP v1)
    ├── setup_guide.md               # セットアップ手順書（FW書き込み・PC環境・OBS・Discord Bot）
    ├── verification_stage1_local.md # Stage 1 ローカル検証手順書（PC＋USB接続のみ）
    └── verification_stage2_discord.md # Stage 2 Web会議検証手順書（Discord連携）
```

---

## クイックスタート

### 1. セットアップ
詳細な手順は [docs/setup_guide.md](docs/setup_guide.md) を参照してください。

### 2. Stage 1：ローカル検証（PC ＋ USB接続ｽﾀｯｸﾁｬﾝのみ）
```powershell
cd pc
# 疎通・ハードウェア確認
.\.venv\Scripts\python.exe -m telepresence probe

# 自動ハードウェア検証（首振り・カメラ・顔モード・映像モード）
.\.venv\Scripts\python.exe -m telepresence verify-stage1

# 対話型ローカル検証コンソール（キーボードで首振り・モード切替・映像確認）
.\.venv\Scripts\python.exe -m telepresence local --synthetic-audio
```
詳細は [docs/verification_stage1_local.md](docs/verification_stage1_local.md) を参照してください。

### 3. Stage 2：Discord Web会議連携（MVP）
```powershell
cd pc
# Discord 通話画面の遠隔参加者枠を選択
.\.venv\Scripts\python.exe -m telepresence select-region --output capture_region.json

# Discord Bot + テレプレゼンス中継を起動（事前に pc/.env へ DISCORD_BOT_TOKEN を設定）
.\.venv\Scripts\python.exe -m telepresence discord
```
Discord チャンネルで `/stackchan` を実行すると、上下左右・正面復帰・移動幅切替・表示モード切替・表情切替のボタン操作パネルが表示されます。詳細は [docs/verification_stage2_discord.md](docs/verification_stage2_discord.md) を参照してください。

---

## テスト実行（PC 側ユニットテスト）

```powershell
cd pc
.\.venv\Scripts\python.exe -m pytest -v
```
