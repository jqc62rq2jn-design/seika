# 一般ユーザー向け運用・復旧

## 導入・切り替え

- [準備手順](README.md)と[受入基準](../../docs/seika-quality-acceptance.md)を確認。既存運用があれば切り替え前に退避する。移行のための停止・初回起動はそれぞれ明示の承認が必要。機能テストだけでデプロイや再起動を行わない。
- 同じbotを二重起動しない。`seika`、`seika-active`、`seika-standby` の旧システムサービスが有効・稼働中、別の `seika.py` が動作中、状態不明の時は移行を保留。登録・起動時に確認し、同一利用者の新ランチャーは `flock` でも排他する。他のホストや隠れたプロセスは検出できないため、所有者に引退を確認する。自分で旧サービスを変更できなければ旧環境を維持し、新環境はオフライン検証にとどめる。権限を上げずに別ホストに準備することも可能。
- 対象VMで `systemctl --user show -p Version` と `loginctl show-user "$(id -un)" -p Linger` を確認。ユーザーマネージャーがあり、ログアウト後と再起動後も動作できる設定が既にあるときだけ無人常駐を見込める。`enable` だけでは足りない。セッション終了後に別経路で生存を検証できるまで常駐確認済みとしない。
- ログイン中のみの環境では、利用者の常設セッション、もしくは既に利用可能なユーザー向け監督機構を使う。マネージャーがない場合、明示承認後の単発実行は `bash ops/oracle-always-free/run_user.sh --foreground`。この場合は終了後の自動再起動・ログアウト後の継続・`/seika restart` 後の自動復帰を保証しない。常時監督可能なVMがなければ24時間稼働を要する勤怠等は移さない。
- CLIを使う場合、サービスと同じユーザーで `.codex-cli/node_modules/.bin/codex --version` と `.codex-cli/node_modules/.bin/codex login status` を確認する。所有者の許可なくログインしない。ユーザーの認証ストアを使い、会話側の制限を外さない。Nodeの場所が変わればunitも再生成する。
- 稼働前のディレクトリで `bash ops/oracle-always-free/install_systemd.sh`。`$XDG_CONFIG_HOME/systemd/user`（未設定時は `~/.config/systemd/user`）に自分のunitだけを置き、既存のunitがあれば同じ場所に退避する。既存のサービスは停止・変更しない。常駐を承認された初回だけ `systemctl --user enable seika.service` と `systemctl --user start seika.service`。設定不備・競合による終了コード78は再起動ループにしない。通常の再起動は明示依頼時のみ、Discordの運用者が `/seika restart` を使用し、最終報告を確認する。

## 監視と障害時

```bash
bash ops/oracle-always-free/acceptance_tests.sh
systemctl --user show seika.service -p ActiveState,SubState,Result,NRestarts
set -o pipefail
journalctl --user -u seika.service -o cat --no-pager -n 500 | python3 ops/oracle-always-free/log_summary.py
```

- 受入確認は読み取りのみ。MainPIDと単一プロセス、作業ディレクトリ、任意GUIの設定を確認する。旧クラッシュ試験・直接再起動フラグはエラーで止める。外部接続・通知・勤怠の成功を判定するコマンドではない。
- 件数出力は既知書式の重大度別だけ。該当ログがない場合は状態不明。本文・例外・外部ツールの出力・環境変数・認証情報を共有しない。journalを読めない場合はユーザーの管理画面・PIDと運用者の `/seika status`、`/seika doctor`（許可された場合のみ）で照合。ログに秘密値が残った疑いがあれば公開しないまま所有者に失効・再発行を相談する。
- 停止・再起動の反復時は、unitのパス、`.env` の所有者と権限、CLI・ブラウザ依存、空き容量、旧プロセスを先に確認する。未処理ジョブ・通知履歴・勤怠結果を見ずに状態消去や再送をしない。既に停止したサービスの復旧起動も承認を得る。
- ブラウザが必要な機能はOSライブラリとログインが別条件。Xの再ログインは所有者が許可し、同じプロファイルの利用がない時に限り `bash ops/oracle-always-free/prepare_x_login.sh`。外部サイトの拒否・追加認証は回避せず、対象機能を保留する。

## 退避・更新・切り戻し

1. 退避先は非公開・暗号化済みのストレージを使う。更新前と定期的に以下を手元から実行。`REMOTE_DIR` は稼働先の絶対パス。接続名もパスも固定しない。

```bash
bash ops/oracle-always-free/backup_runtime_state.sh seika-vm "$REMOTE_DIR"
```

2. 既定で `~/.local/state/seika/backups/snapshot.*` に `.env` と `data/` の通常ファイルを個別退避する（ブラウザのCrashpadとシンボリックリンクは除外）。外部指定した保存先、ホームの認証ストア、unit、コード、仮想環境は含まない。`TRANSFER_OK` は転送完了のみ。稼働中は複数ファイル・SQLiteとWALが不整合になり得る。移行用には承認済み保守時間中、書き込み停止を確認して再採取し、復元先でDB整合性、最終通知ID、未処理ジョブ、勤怠・交換の実施済み履歴を確認する。
3. [準備手順](README.md)で別の空ディレクトリに最新版を用意する。状態も移すときは**同期前**に非公開の退避一式を信頼済みSSHで移し、VM側で `bash ops/oracle-always-free/restore_runtime_state.sh "$SNAPSHOT" "$NEW_APP_DIR"` を実行する。ツールは既存ディレクトリへの復元と未完了・リンク混入のスナップショットを拒否する。その後この新ディレクトリへコードを同期する。絶対パス・プロファイル・通知状態・機能フラグを照合し、必要な旧パスは運用者が修正する。既存の `.env` や状態を消さない。
4. 準備と検証が終わるまで旧環境を残す。切り替えは旧サービスの停止・自動起動解除が別途承認され、旧稼働の終了を確認したときだけ。既存システムサービスは所有者が扱う。新ディレクトリのunitを登録して初回起動、読み取り確認を行う。データ形式変更はない。`/seika restart` は稼働中のプロセスの再起動用で、別環境への移行ではない。
5. 不具合時は新環境の拡大を止め、`origin/master` 上の問題変更をレビュー付きのrevertで戻す。緊急時は承認を得た直前の稼働ディレクトリと退避unitを使う。新環境の書き込み停止と最新状態の退避・互換性を確認してから一方だけを起動。古い履歴の無条件復元は重複送信や二重申請の原因になる。VM回収時も同じ手順で復旧し、旧環境が戻っても二重稼働しないことを確認する。

## 任意の画面デバッグ

通常は不要。既にXvfb・Openbox・x11vnc・xauth・mcookie・ssとユーザーunitの隔離機能が利用可能な環境でのみ `bash ops/oracle-always-free/install_playwright_gui_debug.sh`。認証情報は端末から非公開入力。既存セッションとは競合させない。利用できなければローカルのGUIで確認し、認証や隔離を緩めない。

許可されたセッションだけ `systemctl --user start seika-vnc.service seika-openbox.service`、SSHポート転送経由でlocalhostに接続。画面を使うプロセスには `DISPLAY=:99` と `XAUTHORITY="$XDG_RUNTIME_DIR/seika-gui-debug/Xauthority"` を設定する。VNCは認証必須・ローカル限定・一回接続で、既定1800秒、最大7200秒。終了後は `systemctl --user stop seika-vnc.service seika-openbox.service seika-xvfb.service`。外部公開・常時稼働はしない。
