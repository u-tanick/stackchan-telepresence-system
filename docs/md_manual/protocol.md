# USB Serial Binary Protocol Specification (`STP v1`)

現地PC ⇔ M5Stack CoreS3 間の USB-Serial/JTAG（CDC-ACM）上で、制御コマンド・状態同期・カメラ映像・参加者映像・リップシンク音量を多重化するためのバイナリフレーミングプロトコルです。

## 1. フレーム構造

全マルチバイト数値は **Little-Endian** です。

| Offset | Size | Field | Description |
| --- | --- | --- | --- |
| 0 | 4 | `magic` | 固定値 `0x53 0x54 0x50 0x01` (`"STP\x01"`) |
| 4 | 1 | `type` | メッセージ種別 (`uint8`) |
| 5 | 1 | `flags` | フラグ (`uint8`, 予約 = `0`) |
| 6 | 2 | `seq` | シーケンス番号 (`uint16`) |
| 8 | 4 | `length` | ペイロード長 (`uint32`, 最大 `49152` バイト) |
| 12 | `length` | `payload` | ペイロード本体 |
| `12 + length` | 2 | `crc16` | CRC-16/CCITT-FALSE（poly `0x1021`, init `0xFFFF`, offset `4` 〜 `12 + length - 1` を対象） |

### 再同期（Resynchronization）
起動時の ROM ブートログなどフレーム外のテキストが混入した場合でも、パーサは常に `0x53 0x54 0x50 0x01` を探索し、CRC16 が一致したフレームのみ受理します。ファームウェア側も初期化完了後に `esp_log_set_vprintf` をフックしてログを `MSG_LOG` フレームへカプセル化するため、バイナリストリームを破壊しません。

## 2. メッセージ種別

### 2.1 PC → CoreS3

| Type | Name | Payload | Description |
| --- | --- | --- | --- |
| `0x01` | `PING` | `ts_ms:u32` | 疎通確認。CoreS3 は `PONG` を返す。 |
| `0x02` | `HELLO` | `proto_ver:u8, reserved:u8` | 接続・再接続ハンドシェイク。CoreS3 は現在状態を `STATE` で返送する。 |
| `0x10` | `SERVO_MOVE` | `mode:u8, yaw_x10:i16, pitch_x10:i16, speed:u16` | 首振り制御。`mode`: `0`=相対移動, `1`=絶対角度, `2`=正面(Home)。角度は `0.1°` 単位。`speed=0` で既定速度。 |
| `0x11` | `SERVO_CONFIG` | `yaw_min:i16, yaw_max:i16, pitch_min:i16, pitch_max:i16, yaw_zero:u16, pitch_zero:u16, auto_home_sec:u16` | 可動域リミット・ゼロ点・自動正面復帰秒数（`0` で無効）を設定。 |
| `0x20` | `SET_MODE` | `display_mode:u8` | 表示モード切替。`0`=ｽﾀｯｸﾁｬﾝ顔モード, `1`=仮想カメラ映像モード（そのまま描画）, `2`=仮想カメラ映像モード（プライバシー保護 / モザイク）。 |
| `0x21` | `LIP_SYNC` | `mouth_u8:u8, expression:u8` | 顔モード時の口開き度（`0..255`）および表情（`0`=Neutral, `1`=Happy, `2`=Sleepy, `3`=Surprised, `4`=Sad, `5`=Angry, `6`=Doubt）。 |
| `0x22` | `VIDEO_FRAME` | `jpeg_bytes...` | 参加者映像（320×240 以下の Baseline JPEG。プライバシー保護モード時は PC 側でブロック平均モザイク適用済みかつ `flags = 0x01` を付与）。 |
| `0x23` | `EXPRESSION_POPUP` | `expression:u8, duration_ms:u16` | 表情の即時通知＆カメラ映像／プライバシーモード時の画面中央アイコンポップアップ表示（既定 `2600ms`, `500..10000ms`）。`Neutral(0)` は表示せず進行中ポップアップを消去。プライバシー保護時はモザイクの上に重ねて描画。 |
| `0x30` | `CAMERA_CTRL` | `enable:u8, fps_max:u8, quality:u8` | CoreS3 内蔵カメラ配信の有効/無効・上限FPS・JPEG品質（`10..95`, 大きいほど高画質）を制御。 |
| `0x31` | `BEEP` | `freq_hz:u16, duration_ms:u16` | 確認音を鳴動。 |
| `0x32` | `LED_CTRL` | `mode:u8, brightness:u8` | `M5_BASE` 背面 12-LED RGB バー（PY32 @ I2C `0x6F`）を制御。`mode`: `0`=消灯(`OFF`), `1`=レインボーアニメーション(`RAINBOW`)、`brightness`: `0..255`（既定 `100`）。`TakaoBase` では安全に無視。 |
| `0x33` | `DANCE_CTRL` | `enabled:u8, flags:u8` | ドパガキダンスモード（138 BPM 同期：首振り振付・ネオンディスコ画面・ビート連動高速 LED ストロボ・8bit チップチューン）を制御。`enabled`: `0`=OFF（正面復帰＆消音＆LED復元）, `1`=ON、`flags`: `bit0`=スピーカー再生 ON/OFF（既定 `1`）。CoreS3 画面タップ・5秒USB断でも自動停止。 |
| `0x34` | `VOLUME_CTRL` | `volume:u8, flags:u8` | SE／ドパガキダンス共通スピーカー音量を設定（`0`=ミュート, `80`=小, `140`=中[既定], `215`=大、`0..255`）。`flags`: `bit0`=変更時に確認サンプル音を再生（ミュート時は無音）。 |

### 2.2 CoreS3 → PC

| Type | Name | Payload | Description |
| --- | --- | --- | --- |
| `0x81` | `PONG` | `ts_ms:u32` | `PING` への応答。 |
| `0x82` | `STATE` | `display_mode:u8, camera_enabled:u8, camera_ok:u8, servo_ok:u8, board_kind:u8, yaw_x10:i16, pitch_x10:i16, yaw_min:i16, yaw_max:i16, pitch_min:i16, pitch_max:i16, battery_pct:i8 [, extra_flags:u8]` | CoreS3 の現在状態スナップショット（19バイト、18バイト後方互換）。`board_kind`: `0`=Unknown, `1`=M5Base, `2`=TakaoBase。`battery_pct`: `0..100` または `-1`(未取得)。`extra_flags`: `bit0`=dance_active, `bit1`=led_rainbow。 |
| `0x90` | `CAMERA_FRAME` | `width:u16, height:u16, jpeg_bytes...` | CoreS3 内蔵カメラ映像（JPEG）。 |
| `0x91` | `MODE_CHANGED` | `display_mode:u8, source:u8` | 表示モード変更通知。`display_mode`: `0`/`1`/`2`、`source`: `0`=画面タッチメニュー, `1`=PCコマンド。 |
| `0x92` | `LOG` | `utf8_text...` | ファームウェアからのデバッグログ文字列。 |

## 3. 状態同期と帯域最適化

1. PC 側アプリは接続直後に `HELLO` を送信し、CoreS3 から返る `STATE` で表示モードおよび現在角度を同期する（PC 再起動時の状態ズレを防止）。
2. CoreS3 で画面タップ（2ボタン切替メニュー）によりモード切替が発生すると、`MODE_CHANGED` と `STATE` を即座に PC へ通知する。
3. PC 側は現在の表示モードに応じて上りデータ送信を切り替える：
   - **ｽﾀｯｸﾁｬﾝ顔モード (`0`: `FACE`)**: `LIP_SYNC` のみ送信（20Hz、16B/回）。`VIDEO_FRAME` は送信停止。
   - **仮想カメラ映像モード・そのまま描画 (`1`: `VIDEO`)**: 通常の 320×240 JPEG を `VIDEO_FRAME` で送信（最大 8fps）。
   - **仮想カメラ映像モード・プライバシー保護 (`2`: `VIDEO_PRIVACY`)**: PC 側で 320×240 画像を `10×10` ピクセル等のブロック平均モザイク化（既定 `32×24` ブロック）してから JPEG 圧縮し `VIDEO_FRAME` で送信（モザイク前の生画像は CoreS3 へ送信しない）。
