---
name: shift-table-textify
description: 月次シフト表の画像・PDFからShotoの勤務日を正本JSONへ反映し、指定月をmacOS Calendarへ同期する時に使う。
---

# 月次シフト表の反映

[運用手順](references/runbook.md)を読み、対象月の画像またはPDFに基づいて処理する。通常のJSON編集やカレンダー閲覧には使わない。

- 入力は対象月のシフト表。対象者はShoto。月ごとのシフト記号定義を今回の資料から確認する。
- 正本はリポジトリルートの `ops/kintai/shift_schedule.json`。同月を置換し、保持は最大3か月。頼まれていない別名JSONを作らない。
- 夜勤の24時間加算、残業加算と申請日オフセットは運用手順の別々のフィールドで表す。
- JSONをユーザーに確認してもらう。明示的に止められていなければ、既存の `scripts/sync_shift_calendar.py` で対象月をバックグラウンド同期する。
- 完了は正本JSONと、依頼範囲に含まれるCalendar同期の読戻しで判定する。読めない日付・記号だけを確認し、未確認の月や人へ広げない。
