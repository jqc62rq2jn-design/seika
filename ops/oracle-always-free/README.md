# Seika を一般ユーザーで運用する

対象は既存の無償枠Linux VMと自分のホーム。セットアップはサービスを起動しない。常駐の前提、旧構成からの移行、切り戻し、監視は [RUNBOOK](RUNBOOK.md)。自動復旧とログアウト後の継続は別の条件だ。

## 必要なもの

- Bash、Python 3.10以上（venv・ensurepipを含む）、sha256sum、ps、flock、SSH、rsync。ブラウザ機能を使う場合、Chromiumを実行できるOSライブラリも必要。Pythonはユーザー領域の配布版を `PYTHON_BIN` で指定できる。
- 会話とCodex連携には、利用者が管理するNode.js 22以上とnpmをPATHに置く。CLIは、公開会話の権限プロファイルに対応する0.138.0をアプリの `.codex-cli` に固定。グローバルインストールはしない。認証は対象アカウントで個別に行う。
- ブラウザ依存が足りなければ、対応済みの別環境にブラウザ機能を分けるか、その機能を使わない構成にする。OSパッケージを変更したりサンドボックスを解除したりしない。以前のNodeSource設定ファイル、クラウド割当の例、`legacy/` は旧資料であり実行手順ではない。
- 新しいVMや有料サービスを自動で作らない。無料枠、予算アラート、容量はアカウント側で事前に確認。課金設定やクラウドの管理権限を運用条件にしない。

## SSH接続（ローカルから）

接続先・鍵は私有のSSH設定で管理し、既知のホスト鍵を信頼できる経路で照合しておく。以下の `seika-vm` は設定済みの別名の例。ヘルパーを使う場合はユーザーと鍵ファイルを明示する。接続先や認証情報をチャットやGitに貼らない。

```bash
bash ops/oracle-always-free/ssh_to_vm.sh "$VM_USER@seika-vm" "$KEY_FILE" --check
```

## 最短実行順

1. 新規導入では、所有する未使用の絶対パスを `REMOTE_DIR` に指定する。空白・記号を含むパスは使わない。手元のcleanなmasterから、`origin/master` と完全一致する時だけ追跡ファイルを送る。秘密や稼働中のデータは送らない。リモートの余剰ファイルを消さないため、古いソースの上書き更新には使わない。

```bash
bash ops/oracle-always-free/sync_to_vm.sh seika-vm "$REMOTE_DIR"
```

2. VM上で同期先に移動。最初の2行は書き込み・通信なしの確認。次の準備コマンドだけが依存を取得する。

```bash
SEIKA_BOOTSTRAP_DRY_RUN=1 bash ops/oracle-always-free/bootstrap_vm.sh
SEIKA_UNIT_DRY_RUN=1 bash ops/oracle-always-free/install_systemd.sh
bash ops/oracle-always-free/bootstrap_vm.sh
```

Pythonは `requirements-vm.txt` のハッシュ必須、CLIはnpmロックのSHA-256と各パッケージのintegrityを確認し、インストール時のスクリプトを無効化する。使わない構成に限り `SEIKA_INSTALL_BROWSER=0` または `SEIKA_INSTALL_CODEX=0` で該当ツールの**導入だけ**を省略可能。機能フラグは変わらない。ブラウザ導入の失敗を正常扱いしない。

3. `.env` は新規の場合のみ作成。既存なら書き換えない。所有者限定の権限（600）、`JOIN_TOKEN`、対象サーバー・チャンネル、運用者ID（コマンド専用設定があれば優先）、CLIログイン状態、各機能の送信先を**起動前に**確認する。雛形のX・COVER系・勤怠・メール・Codex有効フラグは残している。雛形をそのまま本番で使わない。MusicLinkは `SEIKA_MUSICLINK_API_KEY` があるときのみ使う。キーを引数に渡さない。
4. [RUNBOOK](RUNBOOK.md) の単一起動と常駐条件を確認。`bash ops/oracle-always-free/install_systemd.sh` は自分用のunitを登録するだけ。明示承認なしに起動や再起動をしない。稼働中の通常再起動は運用者の `/seika restart` に限る。
