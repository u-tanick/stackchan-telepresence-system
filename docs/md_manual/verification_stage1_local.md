# Stage 1 検証手順書（ローカル検証：PC ＋ USB接続ｽﾀｯｸﾁｬﾝ）

本ドキュメントは、協力者や Web会議（Discord）を使用せず、**手元のローカル PC と USB-C 接続したｽﾀｯｸﾁｬﾝ（M5Stack CoreS3）単体** で全コア機能の動作を検証するための手順書です。

---

## 1. 事前確認

1. CoreS3 本体の USB-C ポートがローカル PC に接続されていること（例: `COM3`）。
2. CoreS3 に `firmware/` が書き込まれ、画面に横向き（320×240）でｽﾀｯｸﾁｬﾝの顔が表示されていること。
3. PC 側仮想環境（`pc\.venv`）のセットアップが完了していること（[setup_guide.md](setup_guide.md) 参照）。

---

## 2. 自動ユニットテスト（PC 側プロトコル・制御ロジック）

```powershell
cd stackchan-telepresence-system\pc
.\.venv\Scripts\python.exe -m pytest -v
```

- `test_protocol.py`: `STP v1` フレーミング、CRC16-CCITT、ブートログ混入からの自動再同期、破損パケット破棄、3 モード（`FACE` / `VIDEO` / `VIDEO_PRIVACY`）切替
- `test_controller.py`: リップシンクエンベロープ、320×240 レターボックス JPEG エンコード、10×10 ブロック平均モザイク精度、3 モード間の帯域切替
- `test_discord_bot.py`: Discord 操作パネル Embed の 3 モード表示・循環切替

---

## 3. 自動ハードウェア検証（コマンド一発チェック）

### 3.1 疎通プローブ
```powershell
.\.venv\Scripts\python.exe -m telepresence probe
```
以下を確認します：
- `OK: Handshake succeeded!`
- `Board Kind`: `M5_BASE`（または `TAKAO_BASE`）
- `Camera OK`: `True`
- `Servo OK`: `True`
- `CRC Errors`: `0`

### 3.2 一括動作検証スクリプト
安全な小角度（Yaw ±10°、Pitch +8°/-5° → 正面復帰）での首振り、GC0308 カメラ JPEG 受信、顔モードでのリップシンク送信、通常映像モードおよびプライバシー保護（10×10 モザイク）映像モードへのテストカード JPEG 送信を自動で連続実行します：

```powershell
.\.venv\Scripts\python.exe -m telepresence verify-stage1 --save-snapshot captures\stage1_cam.jpg --save-privacy-snapshot captures\stage1_privacy.jpg
```

---

## 4. 対話型ローカル検証（目視・タッチ操作チェック）

ローカル検証コンソールを起動し、キーボード操作および CoreS3 本体の画面タップ切替メニューを確認します：

```powershell
.\.venv\Scripts\python.exe -m telepresence local --synthetic-audio --no-virtual-cam
```

### キーボード操作一覧
| キー | 動作 |
| --- | --- |
| `↑` `↓` `←` `→` | 首振り（相対移動：Yaw 15° / Pitch 10°） |
| `H` | 正面（ホームポジション `0°, 0°`）へ復帰 |
| `M` | 表示モード切替（`FACE` → `VIDEO` → `VIDEO_PRIVACY` を循環） |
| `V` | 映像ソース切替（`testcard` → `screen` → `webcam`） |
| `R` | 画面キャプチャ領域（ROI）をドラッグ選択して保存 |
| `T` | 擬似音声リップシンクテスト ON/OFF（OFF 時は PC 再生音量 WASAPI 連動） |
| `E` | 顔モード表情切替（`NEUTRAL` → `HAPPY` → `SURPRISED` → `ANGRY` → `SAD` → `DOUBT` を循環） |
| `L` | `M5_BASE` 背面 RGB LED バーのレインボー点灯 ON/OFF トグル |
| `D` | `🕺 ドパガキダンス`（138 BPM 同期首振り・ディスコ演出・LED・8bit メロディ）ON/OFF トグル |
| `P` | CoreS3 内蔵カメラのスナップショットを `captures/` に保存 |
| `Q` / `Esc` | 終了 |

### 目視・操作チェックリスト

| # | 確認項目 | 確認方法 | 合格基準 |
| --- | --- | --- | --- |
| 1 | 画面の向きと表示品質 | CoreS3 ディスプレイを目視 | 横向き（320×240）で正立し、ちらつきなくまばたき・呼吸アニメーションが動くこと |
| 2 | 首振り＆可動域保護 | 矢印キーを連打 → `H` で正面復帰 | Yaw `-75..+75°`、Pitch `-10..+90°` で安全にクランプされ、移動完了後にサーボが脱力して静かになること |
| 3 | 内蔵カメラ視点映像 | PC 側ウィンドウのライブ映像を確認 | 首を振るとカメラ映像の視界が連動して動き、ブロックノイズや帯状崩れがないこと |
| 4 | 顔モード＋リップシンク（擬似） | `T` で `Audio:SYNTH` にして確認 | 擬似音声リズムに合わせて口が開閉すること |
| 5 | 顔モード＋リップシンク（PC実音） | `T` で `Audio:WASAPI` にし、PC で動画や音声を再生 | PC スピーカー出力音量に連動して口が開閉し、再生停止で口が閉じること |
| 6 | 仮想カメラ映像モード（通常／プライバシー保護） | `M` で `VIDEO` / `VIDEO_PRIVACY` へ切替、`V` で `testcard`/`webcam`/`screen` を確認 | `VIDEO` では通常映像、`VIDEO_PRIVACY` では 10×10 ブロック平均のモザイク映像が滑らかに表示されること |
| 7 | 画面タップ 2 ボタン切替メニュー＆双方向同期 | CoreS3 のタッチパネルをタップしてメニュー表示 → 切替ボタンまたは枠外をタップ | ① 現在のモード以外の 2 ボタンが日本語ラベル＋アイコンで表示され、開いたタップで誤爆しないこと ② ボタンタップで即切替＋確認音＋トースト表示＋PC 側 HUD 自動同期 ③ 枠外タップで変更せず元の画面へ戻ること |
| 8 | PC 再起動時の状態同期 | CoreS3 を `VIDEO` または `VIDEO_PRIVACY` モードにしたまま PC 側アプリを再起動 | 再起動直後の `HELLO` により PC 側が現在モードとして自動同期すること |

---

## 5. 実機検証記録（2026-12-19 JST 更新）

実機（M5Stack CoreS3 + M5 Base + SCS0009 × 2、接続ポート `COM3`）にて実施した結果：

- **ファームウェアビルド・書き込み**: ESP-IDF v5.5.4（`m5unified 0.2.29` / `m5gfx 0.3.1` / `esp32-camera 2.2.0`）、日本語フォント（`lgfxJapanGothicP_16` / `lgfxJapanGothicP_12`）組み込み、ビルド警告 0・エラー 0、バイナリサイズ 884,144 B（パーティション空き 42%）。
- **ディスプレイ向き**: M5GFX 0.3.1 の CoreS3 横向き正立（`M5.Display.setRotation(0)`、320×240）で描画・タッチ座標一致。
- **自動ハードウェア検証 (`verify-stage1`)**:
  - ボード自動判別: `M5_BASE`（PY32 @ `0x6F` 検出・サーボ電源 ON）
  - USB バイナリ通信 (`STP v1`): Ping 応答 `OK`、`CRC Errors = 0`
  - サーボ動作: SCS0009 Yaw(ID=1) / Pitch(ID=2) 応答 `OK`、小角度テスト（Yaw ±10°、Pitch +8°/-5° → Home）正常
  - 内蔵カメラ (GC0308): QVGA (320×240) RGB565 → JPEG 配信 `OK`（~6.7 fps）
  - PC 音声取得: Windows WASAPI (`pycaw`) 初期化 `OK`
  - 3 モード配信: `FACE`（リップシンク）、`VIDEO`（通常 TestCard JPEG ~8 fps）、`VIDEO_PRIVACY`（10×10 ブロック平均モザイク JPEG ~8 fps、サンプル 5,489 B）、`MODE_CHANGED` 双方向通知（3 イベント）すべて `OK`
- **ユニットテスト (`pytest`)**: 16/16 件パス。
