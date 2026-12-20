# セットアップ手順書（Setup Guide）

本ドキュメントでは、新規の Windows PC で本リポジトリをクローンしてから、PC 側環境構築・OBS 仮想カメラ登録・Discord Bot 作成および既存サーバーへの招待・トークン設定・動作確認までを完了する手順を説明します。

> **重要:** 手元のｽﾀｯｸﾁｬﾝ（M5Stack CoreS3）に**ファームウェアが書き込み済みの場合、ESP-IDF のインストールは不要**です。ファームウェアを最初からビルド・書き込みする場合のみ、[§8 CoreS3 ファームウェアのビルドと書き込み](#8-初回fw変更時のみcores3-ファームウェアのビルドと書き込み) を実施してください。

---

## 1. 必要なハードウェア・ソフトウェア

### ハードウェア
- **M5Stack CoreS3**（内蔵 GC0308 カメラ搭載モデル）＋ ｽﾀｯｸﾁｬﾝベース（M5 Base または Takao Base）
- **Feetech SCS0009 サーボ** × 2（Yaw: ID=1, Pitch: ID=2）
- **USB-C データ通信対応ケーブル**（首振り動作の邪魔にならない柔らかいケーブル・L字コネクタ推奨。CoreS3 本体の USB-C ポートに直結してください）
- **現地 PC（Windows 10 / 11）**（※MVP は Windows ホスト PC 対象です。macOS ホスト PC 対応は [README のロードマップ](../README.md#ロードマップroadmap) を参照してください）
- マイク・スピーカー（Web会議の音声はすべて現地 PC 側で処理します。複数人会議ではテーブル中央に置ける会議用マイクスピーカーを推奨）

### ソフトウェア（新規 PC セットアップ用）
- **Git**（リポジトリのクローン用）
- **Python 3.10 以上**（Python 3.12 で動作確認済み）
- **OBS Studio**（Stage 2 で CoreS3 カメラ映像を Web会議へ配信する OBS Virtual Camera 用）
- **Discord アカウント** ＋ Bot 作成権限（Stage 2 の Bot ボタン UI 用）
- **ESP-IDF v5.5.x**（**※ファームウェアを自分でビルド／書き込む場合のみ必要**）

---

## 2. 新規 Windows PC でのセットアップ（`git clone` 〜 Python 環境）

PowerShell を開き、以下の手順でリポジトリの取得と Python 仮想環境（`pc\.venv`）を構築します。

```powershell
# 1. リポジトリをクローン
git clone https://github.com/u-tanick/stackchan-telepresence-system.git
cd stackchan-telepresence-system\pc

# 2. Python 仮想環境を作成して依存パッケージを導入
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps

# 3. OBS Virtual Camera 連携用パッケージ（Stage 2 で使用）を導入
.\.venv\Scripts\python.exe -m pip install pyvirtualcam
```

---

## 3. OBS Studio / OBS Virtual Camera の準備（Stage 2 用）

CoreS3 の内蔵カメラ映像を Google Meet / Jitsi / Discord / Zoom 等のカメラ入力として使うには、**OBS Virtual Camera** を利用します。

### 3.1 OBS Studio のインストール
OBS Studio のインストーラーは管理者権限（UAC）を要求します。**管理者として実行した PowerShell** で以下を実行するか、[OBS Studio 公式サイト](https://obsproject.com/) からインストーラーをダウンロードしてインストールしてください。

```powershell
# 管理者 PowerShell で実行（通常権限の PowerShell では UAC 待ちで進みません）
winget install --id OBSProject.OBSStudio --accept-package-agreements --accept-source-agreements --silent
```

### 3.2 仮想カメラの初回登録（1 回のみ）
1. OBS Studio を起動します（初回ウィザードが出た場合はキャンセルして構いません）。
2. 右下のコントロール欄で **「仮想カメラ開始（Start Virtual Camera）」** をクリックします。
3. 続けて **「仮想カメラ停止（Stop Virtual Camera）」** をクリックします。
4. **OBS Studio を終了（完全に閉じる）**します。

> **重要:** 普段の利用時は **OBS Studio 本体を閉じた状態** にしてください。OBS 本体が仮想カメラを起動したままだと、Python 側（`pyvirtualcam`）と競合して映像が出力できません。

### 3.3 `pyvirtualcam` の 1 行動作確認
OBS Studio を閉じた状態で、通常の PowerShell から以下を実行します：

```powershell
cd stackchan-telepresence-system\pc
.\.venv\Scripts\python.exe -c "import pyvirtualcam; c=pyvirtualcam.Camera(640,480,15); print('OK:', c.device); c.close()"
```

`OK: OBS Virtual Camera` と表示されれば準備完了です。Web会議ツール（Google Meet / Jitsi / Discord 等）のカメラ設定で **`OBS Virtual Camera`** を選択できるようになります。

> **Note:** Stage 1（ローカル検証）のみ行う場合は OBS 未導入でも自動的にフォールバックし、ローカルプレビューウィンドウで映像を確認できます。

---

## 4. Discord Bot の作成とサーバーへの招待手順

MVP では **Discord Bot ボタン UI（`/stackchan`）** でｽﾀｯｸﾁｬﾝを遠隔操作します。Discord Developer Portal には設定順序のハマりどころがあるため、以下の順番どおりに進めてください。

### 4.1 アプリ作成と Bot の初期設定（バリデーションエラー回避）
1. [Discord Developer Portal](https://discord.com/developers/applications) にログインし、右上の **New Application** をクリックしてアプリを作成します（名前は任意。例：`stackchan-telepresence`）。
2. **先に**左メニューの **Installation（インストール）** を開き、**Install Link（インストールリンク）** を **`None（なし）`** に変更して **Save Changes（変更を保存）** をクリックします。
   - ※これを先に `None` にしておかないと、次の手順で `Public Bot` を OFF にしようとした際に Developer Portal 側でバリデーションエラーが発生します。
3. 左メニューの **Bot** を開き、以下を設定して **Save Changes（変更を保存）** をクリックします：
   - **Public Bot（公開Bot）**: **OFF**（プライベート運用を基本とします。他人の既存サーバーへ招待する瞬間だけ一時的に ON にします）
   - **Message Content Intent**: **ON**（`!stackchan` コマンドを使う場合。スラッシュコマンド `/stackchan` のみなら必須ではありません）
   - ※Bot ページ下部にある「Bot Permissions」のチェックボックスは権限整数を計算するためのツールに過ぎず、設定には保存されないため触らなくて構いません。

### 4.2 Bot トークンの取得
1. 左メニューの **Bot** 画面で **Reset Token** をクリックし、表示された **Bot トークン** をコピーして控えます。
2. **注意:**
   - 必要なのは **Bot Token** です（General Information にある `Application ID` や `Public Key` ではありません）。
   - Bot トークンはパスワードと同等です。**他人への共有や Git リポジトリへのコミットは絶対にしないでください**。

### 4.3 既存・共有サーバーへ Bot を招待する手順（権限に応じた 3 パターン）
既存の共有サーバーへ Bot を追加する場合、サーバー内の権限状況に応じて以下の 3 パターンから選択してください。

| パターン | 向いている状況 | Public Bot 設定 | 特徴 |
| --- | --- | --- | --- |
| **パターン A（推奨）** | 管理者が一時的にロール付与できる | 終始 **OFF** のまま | **`サーバー管理` 権限のみ**で自分で招待でき最も安全 |
| **パターン B** | 招待 URL だけ管理者へ渡したい | 招待時のみ **ON → OFF** | ロール付与不要。URL と Bot 名だけ共有して認証してもらう |
| **パターン C** | チーム公式 Bot として管理者が管理 | 任意（通常 OFF） | 管理者が作成・招待し、トークンを安全な経路で共有する |

#### パターン A（推奨）：管理者に「サーバー管理」権限だけ一時付与してもらう
フルの `管理者（Administrator）` 権限は不要です。**`サーバー管理（Manage Server）`** 権限があれば自分の Bot を自分で招待できます：
1. [ ] サーバー管理者に、自分のアカウントへ **`サーバー管理（Manage Server）`** 権限のみのロールを一時付与してもらう。
2. [ ] Developer Portal の **Bot** タブで **Public Bot は OFF のまま**、左メニュー **OAuth2 → URL Generator** を開いて以下をチェックする：
   - **Scopes**: `bot`、`applications.commands`
   - **連携タイプ（Integration Type）**: **`ギルドのインストール（Guild Install）`** を選択
   - **Bot Permissions**: `Send Messages（メッセージを送る）`、`Read Message History（メッセージ履歴を読む）`、`Embed Links（リンクを埋め込み）`
3. [ ] 生成された **Generated URL** を自分で開き、対象サーバーを選択して認証する。
4. [ ] サーバーのメンバー一覧に Bot が入ったことを確認したら、管理者に一時ロール（`サーバー管理`）を外してもらう（※外した後も Bot はそのまま正常動作します）。
5. [ ] （任意）誤操作防止のため `pc\.env` に `DISCORD_CHANNEL_ID`（および必要に応じて `DISCORD_ALLOWED_ROLE_ID`）を設定する。

#### パターン B：招待 URL だけを管理者へ渡して認証してもらう（Public Bot ON → OFF）
ロール付与が難しい場合は、招待時だけ一時的に `Public Bot` を ON にします（OFF のままだと管理者が URL を開いた際にエラーになります）：
1. [ ] Developer Portal の **Bot** タブで **Public Bot（公開Bot）** を **一時的に ON** にして **Save Changes** を押す。
2. [ ] 左メニュー **OAuth2 → URL Generator** で、パターン A と同じ Scopes（`bot`、`applications.commands`）、**連携タイプ: `ギルドのインストール（Guild Install）`**、Bot Permissions（`Send Messages`、`Read Message History`、`Embed Links`）をチェックする。
3. [ ] 画面下部の **Generated URL** をコピーし、サーバー管理者へ **「Bot 名」と「Generated URL」のみ** を共有する（※トークンは絶対に送らないこと）。
4. [ ] サーバー管理者に URL を開いてもらい、対象サーバーを選択して認証してもらう。
5. [ ] 対象サーバーのメンバー一覧に Bot が追加されたことを確認したら、すぐに Developer Portal の **Bot** タブへ戻り、**Public Bot（公開Bot）を OFF に戻して Save Changes** を押す。
6. [ ] （任意）特定チャンネル・ロールに操作を限定したい場合は `pc\.env` の `DISCORD_CHANNEL_ID` / `DISCORD_ALLOWED_ROLE_ID` を設定する。

#### パターン C：サーバー管理者がチーム所有の Bot として作成・管理する
常設のチーム共有 Bot として運用したい場合の方式です：
1. [ ] サーバー管理者が自身のアカウントで §4.1〜4.2 の手順で Bot を作成し、対象サーバーへ招待する。
2. [ ] 管理者が取得した Bot トークンを安全な経路（DM 等、公開チャンネルや Git 以外）で現地ホスト PC 担当者へ共有する。
3. [ ] ホスト PC 担当者は受け取ったトークンを §5.1 の手順で Windows ユーザー環境変数 `DISCORD_BOT_TOKEN` に設定する（※トークン再発行や Bot 設定変更は管理者経由になります）。

### 4.4 （補足）一人検証向けの最速オプション：自分の無料テストサーバーを作る
Discord アプリ上で自分の無料サーバーを新規作成した場合、自分自身がオーナーのため **Public Bot は終始 OFF のまま** パターン A の手順 2〜3（自分で URL を開いて追加）だけで即座に招待・検証できます。

---

## 5. トークンと設定ファイルの安全な管理（推奨ハイブリッド構成）

シークレット（Bot トークン）の誤コミットや流出を防ぐため、本プロジェクトでは以下の **ハイブリッド構成** を推奨しています：

- **秘密情報（`DISCORD_BOT_TOKEN`）**: **Windows ユーザー環境変数** に保存
- **非シークレット設定（COMポート・チャンネルID・FPS・品質など）**: `pc\.env` に保存

`pc\telepresence\cli.py` は `python-dotenv` の `load_dotenv(..., override=False)`（既定動作）で読み込むため、**OS 環境変数が `pc\.env` より常に優先**されます。また `pc\.env` 自体も `.gitignore` により Git 管理対象外になっています。

### 5.1 Windows ユーザー環境変数に `DISCORD_BOT_TOKEN` を設定する
以下のいずれかで設定します。

**方法 A：PowerShell コマンドで設定（手早い方法）**
```powershell
[Environment]::SetEnvironmentVariable("DISCORD_BOT_TOKEN", "ここにBotトークンを貼り付け", "User")
```
設定後、**PowerShell ウィンドウを一度閉じて開き直し**、値が読み込まれていることを確認します：
```powershell
[bool]$env:DISCORD_BOT_TOKEN
# True と表示されれば OK（トークン文字列そのものは画面に出さずに確認できます）
```

**方法 B：Windows の GUI で設定**
1. スタートメニューで「環境変数」と検索し、**「環境変数を編集（アカウントの環境変数）」** を開く。
2. 「ユーザー環境変数」の **新規** をクリックし、変数名 `DISCORD_BOT_TOKEN`・変数値に Bot トークンを入力して OK を押す。
3. PowerShell を開き直す。

### 5.2 非シークレット設定ファイル `pc\.env` を作成する
```powershell
cd stackchan-telepresence-system\pc
Copy-Item .env.example .env
```
`pc\.env` では `# DISCORD_BOT_TOKEN=...` は**コメントアウトのまま**にし、必要に応じて以下のみ編集します：

```env
# DISCORD_BOT_TOKEN は Windows ユーザー環境変数で管理するためコメントアウトのまま
DISCORD_CHANNEL_ID=
DISCORD_ALLOWED_ROLE_ID=
SERIAL_PORT=
CAPTURE_REGION_FILE=capture_region.json
ENABLE_VIRTUAL_CAM=1
CAMERA_FPS=8
CAMERA_QUALITY=70
PRIVACY_BLOCK_SIZE=10
```

> **確認:** `git status` を実行しても `pc\.env` が表示されない（`.gitignore` で無視されている）ことを確認してください。

---

## 6. 疎通・動作確認（クイックチェック）

ｽﾀｯｸﾁｬﾝ（CoreS3 本体の USB-C ポート）を PC に接続し、`pc` ディレクトリで以下を順に確認します。

```powershell
cd stackchan-telepresence-system\pc

# 1. USB 疎通・ハードウェア状態の確認（バッテリー残量・サーボ・カメラ）
.\scripts\probe.ps1

# 2. ローカル検証 GUI（矢印キーで首振り、M で顔/映像切替、T で擬似リップシンク、Q で終了）
.\scripts\start-local-gui.ps1 -SyntheticAudio

# 3. Discord Bot 起動確認（テストカード映像で単体テスト）
.\scripts\start-discord.ps1 -VideoSource testcard
```

`probe.ps1` で `OK: Handshake succeeded!` かつ `Camera OK: True` / `Servo OK: True` が表示され、`start-discord.ps1` 起動後に Discord チャンネルで `/stackchan` を実行して操作パネルが表示されればセットアップ完了です。用途別スクリプト一覧・オプションは [pc/scripts/README.md](../../pc/scripts/README.md) を参照してください。

---

## 7. 遠隔参加者映像キャプチャ範囲の設定（Stage 2 用）

Web参加者表示モード時に CoreS3 の画面へ映したい遠隔参加者の映像枠（Google Meet / Jitsi / Discord 等のウィンドウ領域）を指定します。

1. Web会議ツール（Google Meet / Jitsi / Discord 等）で遠隔参加者のビデオ映像を表示します。
2. 以下を実行してマウスドラッグで遠隔参加者の映像枠を選択し、`Enter` または `Space` で確定します（サブモニターの場合は `-Monitor 2` を指定）：
   ```powershell
   cd stackchan-telepresence-system\pc
   .\scripts\select-region.ps1
   ```
3. 選択範囲は `capture_region.json` に保存され、次回以降の `.\scripts\start-discord.ps1` 起動時に自動適用されます。

---

## 8. 【初回・FW変更時のみ】CoreS3 ファームウェアのビルドと書き込み

> **Note:** ファームウェアが既に書き込まれているｽﾀｯｸﾁｬﾝを使う場合は、このセクションは不要です。

1. CoreS3 本体の USB-C ポートを現地 PC に接続します（Windows では `USB シリアル デバイス (COMx)` として認識されます）。
2. ESP-IDF v5.5 環境を有効化してビルド・書き込みを実行します。

```powershell
# Git Bash 等から引き継いだ環境変数がある場合はクリア
Remove-Item Env:MSYSTEM -ErrorAction SilentlyContinue
$env:IDF_TOOLS_PATH = "C:\Espressif"
. "C:\esp\v5.5.4\esp-idf\export.ps1"

cd stackchan-telepresence-system\firmware
idf.py set-target esp32s3
idf.py build
idf.py -p COM3 flash
```

> **Note:** `COM3` の番号は環境により異なります。デバイスマネージャーまたは `Get-CimInstance Win32_SerialPort` で確認してください。

書き込み完了後、CoreS3 から短い起動音（ド→ソ）が鳴り、横向き（320×240）でｽﾀｯｸﾁｬﾝの顔（FACE MODE）が表示されれば成功です。
