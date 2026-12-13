# セットアップ手順書（Setup Guide）

本ドキュメントでは、**ｽﾀｯｸﾁｬﾝ × Web会議 テレプレゼンスシステム** のハードウェア準備・CoreS3ファームウェア書き込み・PC側環境構築・OBS仮想カメラおよびDiscord Bot準備手順を説明します。

---

## 1. 必要なハードウェア・ソフトウェア

### ハードウェア
- **M5Stack CoreS3**（内蔵GC0308カメラ搭載モデル）＋ ｽﾀｯｸﾁｬﾝベース（M5 Base または Takao Base）
- **Feetech SCS0009 サーボ** × 2（Yaw: ID=1, Pitch: ID=2）
- **USB-C データ通信対応ケーブル**（首振り動作の邪魔にならない柔らかいケーブル・L字コネクタ推奨。CoreS3 本体の USB-C ポートに直結してください）
- **現地 PC（Windows 10/11 推奨）**
- マイク・スピーカー（Web会議の音声はすべて現地 PC 側で処理します。複数人会議ではテーブル中央に置ける会議用マイクスピーカーを推奨）

### ソフトウェア
- **ESP-IDF v5.5.x**（ファームウェアをビルド・書き込みする場合）
- **Python 3.10 以上**（3.12 推奨）
- **OBS Studio**（Stage 2 の Web会議配信で OBS Virtual Camera を使用する場合）
- **Discord アカウント** ＋ Bot 作成権限（Stage 2 の Discord Bot UI を使用する場合）

---

## 2. CoreS3 ファームウェアのビルドと書き込み

1. CoreS3 本体の USB-C ポートを現地 PC に接続します（Windows では `USB シリアル デバイス (COMx)` として認識されます）。
2. PowerShell で ESP-IDF 環境を有効化してビルド・書き込みを実行します。

```powershell
# Git Bash 等から起動した環境変数がある場合は念のためクリア
Remove-Item Env:MSYSTEM -ErrorAction SilentlyContinue
$env:IDF_TOOLS_PATH = "C:\Espressif"
. "C:\esp\v5.5.4\esp-idf\export.ps1"

cd stackchan-telepresence-system\firmware
idf.py set-target esp32s3
idf.py build
idf.py -p COM3 flash
```

> **Note:** `COM3` の番号は環境により異なります。デバイスマネージャーまたは `Get-CimInstance Win32_SerialPort` で確認してください。

書き込み完了後、CoreS3 から短い起動音（ド→ソ）が鳴り、画面にｽﾀｯｸﾁｬﾝの顔（FACE MODE）が表示されれば成功です。

---

## 3. PC 側 Python 環境のセットアップ

```powershell
cd stackchan-telepresence-system\pc
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
```

### 疎通確認（プローブ）
```powershell
.\.venv\Scripts\python.exe -m telepresence probe
```

`OK: Handshake succeeded!` とともに `Board Kind` / `Camera OK` / `Servo OK` が表示されれば、PC ⇔ CoreS3 の USB 通信は正常です。

---

## 4. OBS Virtual Camera の準備（Stage 2 Web会議配信用）

CoreS3 の内蔵カメラ映像を Discord / Zoom 等のカメラ入力として使うには、OBS Virtual Camera を利用します。

1. [OBS Studio](https://obsproject.com/) をインストールします。
2. OBS Studio を一度起動し、「仮想カメラ開始」→「仮想カメラ停止」を実行して仮想カメラドライバを Windows に登録します（配信中も OBS 本体は起動していなくて構いません）。
3. PC 側仮想環境に `pyvirtualcam` をインストールします：
   ```powershell
   .\.venv\Scripts\python.exe -m pip install pyvirtualcam
   ```
4. Discord の **ユーザー設定 → 音声・ビデオ → カメラ** で **`OBS Virtual Camera`** を選択します。

> **Note:** Stage 1（ローカル検証）では OBS が未インストールでも、自動的にフォールバックしてローカルプレビューウィンドウで映像確認できます。

---

## 5. Discord Bot の準備（Stage 2 遠隔操作用）

MVP では **B. Discord ＋ BotボタンUI** 方式を採用しています。

1. [Discord Developer Portal](https://discord.com/developers/applications) で **New Application** を作成します。
2. 左メニュー **Bot** を開き：
   - **Reset Token** から Bot トークンを取得し控えます。
   - **Privileged Gateway Intents** の **Message Content Intent** を ON にします（`!stackchan` コマンドを使う場合。スラッシュコマンド `/stackchan` のみなら必須ではありません）。
3. 左メニュー **OAuth2 → URL Generator** で：
   - Scopes: `bot`, `applications.commands`
   - Bot Permissions: `Send Messages`, `Embed Links`, `Read Message History`
   を選択し、生成された URL から利用したい Discord サーバーへ Bot を招待します。
4. `pc\.env.example` を `pc\.env` にコピーし、トークン等を設定します：
   ```env
   DISCORD_BOT_TOKEN=あなたのBotトークン
   DISCORD_CHANNEL_ID=操作を許可するチャンネルID（空欄なら全チャンネル許可）
   DISCORD_ALLOWED_ROLE_ID=操作を許可するロールID（空欄なら全員許可）
   SERIAL_PORT=COM3
   ```

---

## 6. 遠隔参加者映像キャプチャ範囲の設定（Stage 2 用）

Web参加者表示モード時に CoreS3 の画面へ映したい Discord 通話画面の領域を指定します。

1. Discord のビデオ通話画面を表示します。
2. 以下を実行してマウスドラッグで遠隔参加者の映像枠を選択し、`Enter` または `Space` で確定します：
   ```powershell
   .\.venv\Scripts\python.exe -m telepresence select-region --output capture_region.json
   ```
3. 選択範囲は `capture_region.json` に保存され、次回以降も再利用されます。
