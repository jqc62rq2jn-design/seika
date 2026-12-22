# Discord Bot を接続せずに移管準備する

対象は **年経過率を指定チャンネルに通知する構成**。対象サーバーを無効（`JOIN_TARGET_GUILD_ID=0`）に保つため、通常の投稿には反応せず、Xや音楽のリンク変換も行わない。会話参加と話題開始は一時停止、フィード全種、Apple Music の再生状況、Codex 実行、勤怠、メール、自動交換は無効にする。Bot本体の既定値や既存環境は変えない。

## 新しいホストで準備する

1. macOS または Linux で、一般ユーザーが所有し再起動後も残るディレクトリを使う。Python 3.10 以上と venv、Asia/Tokyo の時刻データ、ディスクの空き容量を確認する。既存プロセス・自動起動・他の作業を変更しない。
2. GitHub の検証済み master のコミットを専用の新しい場所に取得し、対象の SHA と照合する。リポジトリのルートから次を実行する。既存の仮想環境を使い回さない。通信はソースと依存の取得に限る。

```sh
set -eu
umask 077
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -c 'from zoneinfo import ZoneInfo; ZoneInfo("Asia/Tokyo")'
.venv/bin/python ops/discord-transfer/prepare.py
.venv/bin/python ops/discord-transfer/prepare.py --check
.venv/bin/python -m unittest tests.test_discord_transfer tests.test_kintai_enabled_gate \
  tests.test_year_progress_service tests.test_link_translation_feature \
  tests.test_x_link_translation_feature tests.test_message_pipeline
```

`prepare.py` は非公開の `.env` と `data/seika_runtime_state.json` を作る。ファイルは 600、ディレクトリは 700。どちらかの作成先（`.env` または `data`）が既にあれば何も上書きしない。作成後の再確認には `--check` だけを使う。値の投入後や既存の本番環境には使わない。

テストでは一時ディレクトリでダミーのIDとトークンを使い、実際の設定読み込み、通常投稿を無視すること、送信済みの年経過率を重複通知しないことを確認する。実ログインや投稿は行わない。Codex CLI・Chromium・音声機能はこの構成の準備には不要。

3. 常駐の可否とログの保存先を確認する。Linux のユーザー単位の systemd を利用できる場合は [運用手順](../oracle-always-free/RUNBOOK.md) を参照し、定義の確認は `SEIKA_UNIT_DRY_RUN=1 bash ops/oracle-always-free/install_systemd.sh` まで。macOS の LaunchAgent はログイン時の起動・再起動・スリープの影響を確認し、登録せず案だけを用意する。どちらも作業場所はプロジェクトルート、実行環境はその直下の `.venv`。セッション終了後の継続や永続保存を保証できなければ、その制約を記録する。

**ここで準備終了。** `seika.py` の実行、Discord 接続・コマンド同期・投稿、サービスの登録・有効化、旧環境の停止は含まない。既存のVM用セットアップは別の機能を有効にするため、この手順と併用しない。

## 切り替えの前に揃えるもの

以下は別途承認された切り替え時の事項。秘密、設定値、履歴を Git・チャット・ログに出さない。

- **認証と送信先** — Discord の同じアプリのトークンを秘密管理経由で `JOIN_TOKEN` に設定する（旧設定の `TOKEN` も同じ用途）。年経過率の送信先を `JOIN_TARGET_CHANNEL_ID` に設定し、`JOIN_TARGET_GUILD_ID=0` を維持する。サーバーIDを補うと通常投稿の処理とコマンドの同期範囲が変わる。Message Content と Server Members の両インテント、チャンネルの閲覧・送信権限を確認する。運用者IDや MusicLink キーは自動追加しない。
- **設定の優先順位** — プロセスの環境は `.env` より優先される。起動定義、シェル、ホストの環境変数にある `TOKEN`、`JOIN_*`、`SEIKA_*`、各機能のフラグも照合する。旧ホストの `.env` やサービス定義を丸ごとコピーしない。停止中の機能に使う認証情報は不要。
- **状態の確定** — 旧環境の自動復帰を止め、プロセス終了と書き込み停止を確認した後、最新の `data/year_progress_state.json` を非公開で移す。年・到達率・送信済みチャンネルを照合し、欠損や不一致があれば起動を保留する。履歴がないと同じ節目を再送し得る。`data/seika_runtime_state.json` の `manual_paused_features` と `channel_policies` を照合する。雛形は一時停止の初期状態だけを用意し、監査履歴は含まない。
- **他の記録** — 未処理ジョブと再起動通知の有無を確認する。会話記録、利用量、休止中の通知履歴などは旧環境で保全し、必要な範囲だけ別途合意して引き継ぐ。勤怠データ、端末認証、ブラウザーのプロファイル、ロック、仮想環境を一括転送しない。
- **単一起動と復旧** — ローカルロックでは別のホストを排除できない。全ホストの停止を確認し、初回起動の許可を得て新環境だけで起動する。単一プロセス、Gateway、コマンド同期、通知先と停止機能、ログアウト後の継続を個別に確認する。不具合時は新環境を停止し最新状態を保全する。送信履歴・ジョブを照合してから承認済みの旧環境だけを戻す。コードの切り戻しで送信済みの記録を巻き戻さない。
