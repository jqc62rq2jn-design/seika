# seika Oracle Always Free Runbook

## 目的

- Oracle Always Free で `seika` を無料最優先で常駐運用する
- 停止や回収が起きる前提で、復旧を 15-30 分で完了できるようにする
- `x_feed` を初期有効 (`X_FEED_ENABLED=true`) で運用する

## 前提

- VM は手動作成済み（推奨: `VM.Standard.A1.Flex 1 OCPU / 2GB`）
- デプロイ元: `/Users/tamakuwa/seika`
- 実行先: `/home/ubuntu/seika`
- Oracle 側の Budget Alert と Quota は事前設定済み
- OpenAI API の課金上限は別途管理する

---

## 1. 通常更新（通常デプロイ）

### 1-1. ローカルから同期

```bash
cd /Users/tamakuwa/seika
./ops/oracle-always-free/sync_to_vm.sh ubuntu@<PUBLIC_IP>
```

### 1-2. VM で依存更新（必要時）

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/bootstrap_vm.sh
```

### 1-3. VM でユニットテスト実行（推奨）

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/run_unit_tests.sh
```

### 1-4. `codex` ログイン状態の確認（`/seika codex` 用）

```bash
codex login status
```

- `Not logged in` の場合は以下を実行:

```bash
codex login
```

### 1-5. サービス再起動

```bash
sudo systemctl restart seika-active
sudo systemctl status seika-active --no-pager
sudo systemctl status seika-standby --no-pager
```

- active/standby 運用では `seika.service` は使用しません（`install_systemd_active_standby.sh` 実行時に mask されます）。

### 1-5-1. active/standby の手動切替（必要時のみ）

```bash
# active -> standby
sudo systemctl stop seika-active
sudo systemctl start seika-standby
sudo systemctl status seika-active --no-pager
sudo systemctl status seika-standby --no-pager

# standby -> active
sudo systemctl stop seika-standby
sudo systemctl start seika-active
sudo systemctl status seika-active --no-pager
sudo systemctl status seika-standby --no-pager
```

### 1-6. ログ確認

```bash
journalctl -u seika-active -n 200 --no-pager
journalctl -u seika-active -n 200 --no-pager | grep -E 'ERROR|WARNING'
journalctl -u seika-active -n 300 --no-pager | grep -E '\[(join|starter|x_feed|command)\]'
```

- ログは `[time][seika] LEVEL: ...` 形式で出力されます。
- 機能別調査時は `join/starter/x_feed/command` のタグで絞り込みます。

### 1-7. 状態バックアップ（推奨: 週1）

```bash
cd /Users/tamakuwa/seika
./ops/oracle-always-free/backup_runtime_state.sh ubuntu@<PUBLIC_IP>
```

---

## 2. 障害復旧（VM は生きているが bot 停止）

### 2-1. 稼働確認

```bash
sudo systemctl is-active seika-active
sudo systemctl status seika-active --no-pager
sudo systemctl status seika-standby --no-pager
```

### 2-2. まず再起動

```bash
sudo systemctl restart seika-active
sleep 5
sudo systemctl status seika-active --no-pager
```

### 2-3. ユニットテストで依存崩れを確認

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/run_unit_tests.sh
```

### 2-4. `x_feed` ログイン切れを確認

`journalctl` に `X のログインセッションがありません` が出る場合:

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/prepare_x_login.sh
sudo systemctl restart seika-active
```

### 2-5. 受け入れ確認

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/acceptance_tests.sh
```

---

## 3. 回収時再作成（VM 再起動不可 / 実質再構築）

### 3-1. 新規 VM を作成

- 同リージョンで新規 VM を作成
- shape はまず `VM.Standard.A1.Flex (1 OCPU/2GB)` を試す
- 容量不足時は AD を変えて再試行
- 24 時間以上確保できない場合のみ `E2.1.Micro` を暫定利用

### 3-2. 初期デプロイ

```bash
cd /Users/tamakuwa/seika
./ops/oracle-always-free/sync_to_vm.sh ubuntu@<NEW_PUBLIC_IP>
```

```bash
ssh ubuntu@<NEW_PUBLIC_IP>
cd /home/ubuntu/seika
./ops/oracle-always-free/bootstrap_vm.sh
```

### 3-3. ユニットテスト実行

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/run_unit_tests.sh
```

### 3-4. `.env` 復元と確認

- 事前保管した `.env` と `data/` を復元
- 以下の絶対パスを再確認:
  - `JOIN_USAGE_FILE=/home/ubuntu/seika/data/reply_usage.json`
  - `X_STATE_PATH=/home/ubuntu/seika/data/x_feed_state.json`
  - `X_USER_DATA_DIR=/home/ubuntu/seika/data/playwright/x-feed-user-data`
  - `X_FEED_LOCK_PATH=/home/ubuntu/seika/data/.x_feed.lock`

復元例:

```bash
rsync -avz ./backups/oracle-vm/.env ubuntu@<NEW_PUBLIC_IP>:/home/ubuntu/seika/.env
rsync -avz ./backups/oracle-vm/data/ ubuntu@<NEW_PUBLIC_IP>:/home/ubuntu/seika/data/
```

### 3-5. `x_feed` セッション再準備

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/prepare_x_login.sh
```

### 3-6. systemd を復元

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/install_systemd.sh
./ops/oracle-always-free/acceptance_tests.sh
```

active/standby の器を用意する場合:

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/install_systemd_active_standby.sh
```

- この時点では `seika-active` のみ起動し、`seika-standby` は停止状態です。
- leader lock 未導入の間は `seika-standby` を起動しないでください。

---

## 4. x_feed 再ログイン手順

### 4-1. ログイン実行

```bash
cd /home/ubuntu/seika
./ops/oracle-always-free/prepare_x_login.sh
```

### 4-2. 注意点

- コマンドはブラウザ操作前提です（GUI セッションが必要）
- ログイン完了後に Enter を押してセッションを保存
- 完了後に `sudo systemctl restart seika-active` で反映

---

## 受け入れ基準（実運用）

1. `./ops/oracle-always-free/run_unit_tests.sh` が成功する
2. `systemctl restart seika-active` 後に `active (running)` を維持
3. `RUN_CRASH_TEST=1 ./ops/oracle-always-free/acceptance_tests.sh` で自動復旧
4. VM 再起動後 5 分以内に Discord でオンライン化
5. `x_feed` の新規投稿通知が 1 件以上通る
6. 多重起動せず `X_FEED_LOCK_PATH` が 1 つだけ生成される
7. Budget Alert メールを受信できる
8. 月次で Always Free 対象外リソースが無いことを確認

---

## Oracle 側の必須設定（課金ガード）

### Budget Alert

- `ACTUAL 80%`
- `ACTUAL 100%`
- `FORECAST 80%`

### Quota Policy

`quota-policy.txt` をそのまま適用する。
