# Oracle Always Free deployment kit

`seika` を Oracle Always Free で無料最優先運用するためのスクリプト群です。
前提として Oracle 側のアカウント作成・コンパートメント作成・VM 作成は手動で行います。

## ファイル一覧

- `RUNBOOK.md`: 運用手順書（通常更新 / 障害復旧 / 回収時再作成 / x_feed再ログイン）
- `.env.oracle.example`: Oracle VM 用の環境変数テンプレート
- `quota-policy.txt`: Oracle Quota Policy の雛形
- `sync_to_vm.sh`: 検証済み `origin/master` archive から VM への同期
- `bootstrap_vm.sh`: VM 側セットアップ（Python依存 + Playwright）
- `codex-cli/package.json` / `package-lock.json`: Codex CLI のreview済み完全依存lock
- `nodesource-node22.sources` / `nodesource-nodejs.pref`: 署名検証付きNode.js 22 repository定義
- `install_systemd.sh`: `seika.service` のインストール（active/standby 構成からの単一運用移行を含む）
- `seika.service`: systemd ユニットテンプレート
- `legacy/install_systemd_active_standby.sh`: `seika-active.service` / `seika-standby.service` のインストール（互換用・非推奨）
- `legacy/seika-instance.service`: active/standby 用 systemd ユニットテンプレート
- `prepare_x_login.sh`: `x_feed.py --prepare-login` 実行ヘルパー
- `install_playwright_gui_debug.sh`: 認証付き・短時間限定のGUIデバッグ環境をインストール
- `create_xauthority.sh`: GUIデバッグ開始時に使い捨てのXauthority cookieを生成
- `seika-xvfb.service` / `seika-openbox.service` / `seika-vnc.service`: 既定無効のGUIデバッグ用unit
- `run_unit_tests.sh`: VM 上で venv 固定のユニットテスト実行
- `acceptance_tests.sh`: 受け入れ確認コマンド
- `backup_runtime_state.sh`: VM から `.env` と `data/` を退避
- `ssh_to_vm.sh`: Oracle VM へのSSH接続ヘルパー

## SSH鍵の扱い

- 秘密鍵は `chmod 600` を必須にしてください。
- `seika` 配下に鍵を置く場合、`ssh-key-*.key` / `ssh-key-*.pub` / `*.pem` / `*.ppk` は
  Git追跡と VM 同期の両方で除外されます。

## SSH接続（ローカルから）

```bash
./ops/oracle-always-free/ssh_to_vm.sh ubuntu@<PUBLIC_IP> ~/.ssh/seika-vm.key
```

- 接続先と秘密鍵pathは両方必須です。repo内の固定値や鍵の自動探索は行いません。
- 引数を省略する場合は、`SEIKA_VM_HOST` と `SEIKA_SSH_KEY_PATH` を両方明示してください。
- `ssh_seika.command` を引数なしで開いた場合も、接続先と秘密鍵pathを対話入力します。

## 最短実行順

1. ローカルで同期

```bash
./ops/oracle-always-free/sync_to_vm.sh ubuntu@<PUBLIC_IP>
```

同期は `fetch` 後のcleanなlocal `master` が `origin/master` と完全一致する場合だけ実行されます。
送信元はlive worktreeではなく、そのcommitから作成した一時archiveとGit追跡file manifestです。
未commit・untracked file、`.env`、`data/` などのruntime stateは送信元になりません。

2. VM で初期セットアップ

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/bootstrap_vm.sh
```

bootstrapはNodeSourceのprimary key fingerprint
`6F71F525282841EEDAF851B42F59B5F99B1BE0B4`と配布key全体のSHA-256を照合し、
一致したkeyringだけをNode.js 22 repositoryへ関連付けます。key rotation時はfail closedするため、
公式配布元を再確認してからscript内のfingerprint/digestを更新してください。
Python依存は `requirements-vm.txt` の固定バージョンと配布物SHA-256を
`pip --require-hashes` で検証し、CIと同じレビュー済み解決結果だけを導入します。
Codex CLIも `codex-cli/package-lock.json` のSHA-256を照合し、`npm ci --ignore-scripts`
でreview済みdependency graphだけをroot所有directoryへ導入します。version更新時は
`package.json` とlockを再生成・reviewし、script内のlock digestも同時に更新してください。

root変更やdownloadなしで構成だけを検証する場合:

```bash
SEIKA_BOOTSTRAP_DRY_RUN=1 ./ops/oracle-always-free/bootstrap_vm.sh
```

3. VM でユニットテスト実行（推奨）

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/run_unit_tests.sh
```

4. `.env` を編集して必須値を設定

```bash
nano /home/ubuntu/seika/.env
```

`.env.oracle.example` の Codex sandbox は `workspace-write`、
`SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS=false` が既定です。
`danger-full-access` はホスト全体へ変更できるため、通常運用では有効化しないでください。

5. `codex` を ChatGPT ログイン認証で有効化（`/seika codex` 用）

```bash
codex login
codex login status
```

6. X ログインセッションを準備

```bash
./ops/oracle-always-free/prepare_x_login.sh
```

必要な再起動は Discord の運用者アカウントから `/seika restart` を使ってください。

7. systemd 登録と起動（今後の標準）

```bash
./ops/oracle-always-free/install_systemd.sh
```

active/standby 構成が残っている場合も、上記コマンドで `seika` 単一運用へ戻せます（`seika-active` / `seika-standby` は停止・無効化）。

active/standby 構成が必要な過去互換ケースのみ、次を利用してください（非推奨）。

```bash
./ops/oracle-always-free/legacy/install_systemd_active_standby.sh
```

`install_systemd.sh` は unit 配置後に `systemd-analyze security seika` も実行するため、
hardening の崩れをその場で確認できます。

8. 受け入れ確認

```bash
./ops/oracle-always-free/acceptance_tests.sh
journalctl -u seika -f
```

`acceptance_tests.sh` は通常、`/seika restart` 実行後の健全性確認用です。

単一構成の確認例:

```bash
systemctl status seika --no-pager
journalctl -u seika -f
```
