---
name: shift-h-alarm-toggle
description: seikaの勤務連動アラームの対象日確認、鳴動停止、日付限定の停止、launchd設定を扱う時に使う。
---

# 勤務連動アラーム

[運用手順](references/runbook.md)を必要な操作の節に絞って読む。macOS Clockの一般的なアラーム設定には使わない。

- 現在鳴動中なら `python3 scripts/stop_shift_h_alarm.py`。ユーザーの明示した停止を、勤務日であることだけを理由に拒まない。
- 指定シフトの日一覧は `scripts/shift_alarm_targets.py`（既定H）。実際の鳴動予定は `shift_h_alarm.py run-once --date YYYY-MM-DD --dry-run` で確認する。実アラームは何らかのシフトがあれば鳴り、勤務表が判定不能ならfail-openで鳴る。
- 「今日だけ止めて」なら、現在の鳴動停止と本日の予約抑止を区別する。`stop` だけで予約が消えたと報告しない。復帰手段を登録・確認できる可逆な方法で、以後の設定を保つ。復帰設定の確認を、翌日に復帰済みという意味で報告しない。
- launchdの再インストールや全日停止は、その設定変更が依頼に含まれる場合だけ行う。
- 完了報告では、対象日、停止済みか、次回以降の状態を、実際に確認できた範囲で伝える。
