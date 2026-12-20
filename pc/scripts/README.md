# PowerShell 起動スクリプト (`pc/scripts/`)

`pc/` 配下の `.venv` を自動解決して、用途別に `telepresence` をワンコマンド起動するための PowerShell スクリプト集です。  
どのディレクトリから実行しても自動的に `pc/` をカレントディレクトリとして動作します。

## スクリプト一覧

| スクリプト | 用途 | よく使う実行例 |
|---|---|---|
| `start-discord.ps1` | **本番用 Discord Bot ＋ 画面キャプチャ映像転送** | `.\scripts\start-discord.ps1` |
| `select-region.ps1` | ビデオモードで転送する画面キャプチャ範囲の選択（`capture_region.json` 保存） | `.\scripts\select-region.ps1` / `.\scripts\select-region.ps1 -Monitor 2` |
| `start-local-gui.ps1` | ローカル動作確認 GUI（Discord なしで操作・カメラ・LED・ダンス確認） | `.\scripts\start-local-gui.ps1` / `.\scripts\start-local-gui.ps1 -VideoSource screen` |
| `probe.ps1` | CoreS3 接続確認（基盤種別・サーボ・カメラ・バッテリー残量チェック） | `.\scripts\probe.ps1` / `.\scripts\probe.ps1 -Port COM3` |
| `verify-stage1.ps1` | Stage 1 自動ハードウェア検証（サーボ・カメラ・表情・LED・映像・ダンス） | `.\scripts\verify-stage1.ps1` |
| `run-tests.ps1` | PC 側ユニットテスト実行（`pytest -v`） | `.\scripts\run-tests.ps1` |
| `_common.ps1` | 共通ヘルパー（直接実行不要） | — |

## よく使うオプション例

```powershell
# pc フォルダ内で実行する場合
.\scripts\start-discord.ps1                            # 通常起動（自動ポート検出・画面キャプチャ）
.\scripts\start-discord.ps1 -Port COM3                 # COM ポート固定で起動
.\scripts\start-discord.ps1 -VideoSource testcard      # テストカード映像で起動
.\scripts\start-discord.ps1 -NoVirtualCam -DebugLog    # 仮想カメラ無効・詳細ログ付き

.\scripts\select-region.ps1 -Monitor 2                 # サブモニター上でキャプチャ範囲を選択
.\scripts\probe.ps1                                    # バッテリー残量・サーボ状態を手早く確認
```

> **Note**: PowerShell の実行ポリシーでブロックされる場合は、PowerShell から `powershell -ExecutionPolicy Bypass -File .\scripts\start-discord.ps1` で起動できます。
