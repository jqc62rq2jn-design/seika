# shift-h-alarm-toggle

コマンドは、この worktree のリポジトリルートを作業ディレクトリとして実行する。

## 対象と判定の区別

- このリポジトリの勤務連動アラームは `shift_h_alarm.py` + `afplay` + `launchd`。macOS Clockのアラームとは別物。
- `scripts/shift_alarm_targets.py` は指定シフトの対象日を調べるhelperで、既定はH。`matches: false` でも別のシフトがある可能性があり、実アラームの鳴動なしとは断定しない。
- 実アラームは **何らかのシフトがある日** に鳴り、勤務表が判定不能ならfail-openで鳴る。実際の予定判定は `python3 shift_h_alarm.py run-once --date YYYY-MM-DD --dry-run` で確認する。
- macOS Clockへ任意の日付列を登録するAPI/CLIはこのrepoには無い。Clockの日付別登録の制約を、独自アラームのCLI停止・launchd設定の制約と混同しない。
- Clock自体の仕様が必要な場合だけ [Appleのガイド](https://support.apple.com/ja-jp/guide/clock-mac/apdwe31bfcbc/mac) を確認する。

## 実行コマンド
- 実行は原則 [`scripts/shift_alarm_targets.py`](../../../../scripts/shift_alarm_targets.py) を使う。
- 例:
  - `python3 scripts/shift_alarm_targets.py --date 2026-06-12`
  - `python3 scripts/shift_alarm_targets.py --month 2026-06`
  - `python3 scripts/shift_alarm_targets.py --month 2026-06 --shift A`
- 出力は JSON とする。
- `shift_alarm_targets.py` 自体は引き続き `--shift` 指定の一致判定を返す。
  - `--date` は `{"date":"YYYY-MM-DD","target_month":"YYYY-MM","shift":"H","matches":true|false}`
  - `--month` は `{"target_month":"YYYY-MM","shift":"H","dates":["YYYY-MM-DD", ...]}`
- 実運用の [`shift_h_alarm.py`](../../../../shift_h_alarm.py) は、この helper とは別に **その日に何らかのシフトがあるか** を見て鳴動を決める。

## 手順
1. 対象シフトの日一覧は [`scripts/shift_alarm_targets.py`](../../../../scripts/shift_alarm_targets.py)、指定日の実際の鳴動予定は `shift_h_alarm.py run-once --date YYYY-MM-DD --dry-run` で確認する。
2. シフト判定による自動の鳴動省略は、その日にシフトが無いと確定した時だけ行う。ユーザーが明示した停止は勤務日でも実行対象とする。
3. 対象月が無い・壊れているなどで判定不能な場合は、fail-open で鳴らす側に倒す。
4. 既存の Clock を直接触るのではなく、原則として [`shift_h_alarm.py`](../../../../shift_h_alarm.py) の独自アラームを使う。
5. 毎日 17:50 に起動する launchd agent は [`scripts/install_shift_h_alarm_launch_agent.py`](../../../../scripts/install_shift_h_alarm_launch_agent.py) で入れる。
6. 鳴動中の停止は [`scripts/stop_shift_h_alarm.py`](../../../../scripts/stop_shift_h_alarm.py) を使う。

## 確認観点
- `target_month` が `shift_schedule.json` と一致しているか。
- シフトがある日を取りこぼしていないか。
- `--date` 判定で、対象日が entries に無い時だけ鳴らさない動きになっているか。
- 対象月が見つからない時に fail-open で鳴るか。
- GUI へ依存する前に、この JSON 判定を通しているか。明示された鳴動停止は判定不能を理由に妨げない。
- launchd で 17:50 に `run-once` が起動するか。
- シフトがない日は何も鳴らず終了するか。
- 停止コマンドで現在鳴動中のプロセスを止められるか。

## 独自アラーム運用
- 実装は macOS 標準の Clock ではなく、`afplay` と `launchd` を使う独自アラームとする。
- デフォルト設定:
  - 時刻: `17:50`
  - 判定: その日に何らかのシフトがあれば鳴る。対象月が見つからない/壊れている場合も fail-open で鳴る
  - サウンド: `assets/shift_h_alarm/codex_alarm_sample_v2_wake_fixed.aiff`
  - 再生間隔: `6秒`
  - 最大鳴動時間: `0`（無限。停止するまで鳴り続ける）
  - 鳴動時出力音量: `100` に一時変更し、停止/終了後に元へ戻す
  - 停止方法: 画面上の `OK` ボタン、または `python3 scripts/stop_shift_h_alarm.py`
- install:
  - `python3 scripts/install_shift_h_alarm_launch_agent.py`
- 手動確認:
  - `python3 shift_h_alarm.py run-once --date 2026-06-12 --dry-run`
- 停止:
  - `python3 scripts/stop_shift_h_alarm.py`

## 「今日だけ停止」の完了条件

- `stop` は現在鳴動中のプロセスを止めるだけで、将来の17:50起動を抑止しない。`{"stopped": false}` は「鳴動中の対象なし」であり、予約停止の成功ではない。
- 日付限定の抑止は専用CLIが未実装。必要なら現在のlaunchd登録を確認し、翌日以降に復帰する可逆な運用を使う。永続無効化だけで完了にしない。
- 勤務表を休みに改ざんしない。指定日の抑止と復帰手段を別々に確認し、確認できた状態だけ報告する。

- CLIが未実装であることだけを理由に、明示された停止依頼を返さない。必要なら `scripts/install_shift_h_alarm_launch_agent.py` と現在のlaunchd登録を調べ、依頼範囲内で一時停止と復帰の手段を組み立てる。既定labelは `com.tamakuwa.shift-h-alarm` だが、実際の登録を優先する。
- 予約停止の完了は、指定日の抑止と翌日以降の復帰手段の登録を確認した時点。「復帰する設定を確認した」と「翌日、復帰が実行された」は区別し、後者を先取りして報告しない。
