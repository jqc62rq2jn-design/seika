# Mac独立勤怠ジョブ

Seika Discord Botと独立した `kintai_daemon.py` をLaunchAgentで常駐させる。
Discord/Codexログインは不要。`kintai_config.py` の既存設定・Playwrightの申請処理を共用する。
LinuxのBotは `KINTAI_ENABLED=false` のままとし、このジョブをLinuxへ登録しない。

## 起動と保証の範囲

- `com.tamakuwa.kintai`: RunAtLoad、KeepAlive、30秒の再起動間隔。ユーザーログインで起動し、異常終了後もlaunchdが再起動。
- `com.tamakuwa.kintai-watchdog`: 独立して60秒ごとにhealthを検査。失敗・処理中断・停止・12分以上更新なしならMac通知（最大1時間に1回）。通知許可/集中モードで非表示になり得るためhealthとログも残す。
- 電源OFF、FileVaultの解除前、ログイン前、スリープ中は実行不可。自動ログインやFileVault変更はしない。
- 申請中のみ `caffeinate -i` でアイドルスリープを抑止する。復帰が遅れても当日の予定時刻以降なら実行する。Macの起動時刻やスリープの完全制御はしない。
- 起動しているだけで申請成功とは限らない。ネットワーク、認証、サイト変更、シフト表更新は必要。

## 既存の状態・重複防止

正本 `/Users/tamakuwa/seika` の `.env` の `KINTAI_*` と同じシフトJSONを利用。
`data/kintai_auto_run_state.json` と `data/kintai_auto_run_plan.json` を引き継ぎ、消去しない。
通常の8:30〜9:00のランダム実行予定を維持し、独立ジョブのみ当日の窓後catch-upを許可。
過去日の未申請は従来のサイト側確認・追跡仕様をそのまま使う。
失敗・途中終了・タイムアウトの当日claimは無条件再送しない。サイト上の登録状況を確認して対処する。
Mac Seikaと同じ `data/.seika_leader.lock` を保持し、Mac Botとの重複を防ぐ。
単独CLI `run_local_kintai.py` を同時に走らせない。手動保守時は常駐ジョブを先に停止する。

## 導入（本番はorigin/masterのコードのみ）

```sh
cd /Users/tamakuwa/seika
.venv/bin/python kintai_daemon.py --check
.venv/bin/python scripts/install_kintai_launch_agent.py --python /Users/tamakuwa/seika/.venv/bin/python
```

インストーラはMac Seikaがloaded、または同名plistが既存なら停止し、上書きしない。
credentials/Chromium/シフトを確認してから登録。`--check` はサイトへアクセスしない。

## 日常の確認

```sh
cd /Users/tamakuwa/seika
.venv/bin/python kintai_daemon.py --status
launchctl print gui/$(id -u)/com.tamakuwa.kintai
```

`data/kintai_daemon/health.json`: PID、更新日時、running/attention、今日の状態、予定時刻。
`output/kintai_daemon.log`: ローテーション付き運用ログ。
`data/kintai_daemon/attention.json`: watchdog通知の記録。
`started` が残る/`failure` は要確認。シフトが今月分不足なら `MissingScheduleMonth` として検知し、休みと誤認しない。

## 停止・復帰

停止は `launchctl disable gui/$(id -u)/com.tamakuwa.kintai` の後 `launchctl bootout gui/$(id -u)/com.tamakuwa.kintai`。
復帰はenableの後に `~/Library/LaunchAgents/com.tamakuwa.kintai.plist` をbootstrapする。
単なるSIGTERMではKeepAliveにより復帰する（検証・障害復帰用途）。
Mac Seika本体を同じホストで復旧する場合は、BotのLaunchAgentに次の環境変数を指定してから起動する。

- `KINTAI_ENABLED=false` および `KINTAI_AUTO_RUN_ENABLED=false`: Botからの勤怠実行を無効化。
- `SEIKA_LEADER_LOCK_PATH=/Users/tamakuwa/seika/data/.seika_discord_leader.lock`: Discord Bot専用のleader lock。

独立勤怠daemonは従来の `data/.seika_leader.lock` を保持し、既存の申請状態と予定を引き継ぐ。
`.env` の `KINTAI_AUTO_RUN_ENABLED=true` は独立daemon向けに維持する。BotのLaunchAgent内の上書きを `.env` に転記しない。
この共存構成ではBot内の勤怠を再有効化しない。別ホストの同一Discord Botも先に停止する。

## 今回の受け入れ

模擬テスト: 起動前待機、当日遅延起動、再起動後の重複防止、申請中断後の再送抑止、異常復帰、監視判定。
実サイトで申請するテストはユーザー指示により実施しない。
2026-09-21/22の通常運転結果をユーザーが確認してスモークテスト完了とする。確認前は未完了と記録する。

## 手動回復後の監視

自動実行失敗後に、同日の対象勤務日すべてを含む手動回復が成功した場合、
`record_manual_claim` は監視用の当日状態を成功へ更新し、元の失敗を
`previous_attempt` に保持する。送信なしの確認、回復失敗、対象日の不足では
警告を解除しない。監視表示を直す目的で勤怠やメールを再送しない。
