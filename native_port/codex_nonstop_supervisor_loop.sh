#!/bin/zsh
set -euo pipefail

ROOT_DIR="/Users/tamakuwa/project_diva_mac"
CODEX_BIN="/Applications/Codex.app/Contents/Resources/codex"
RUN_DIR="$ROOT_DIR/native_dist/nonstop_exec"
ARCHIVE_DIR="$RUN_DIR/runs"
PROMPT_FILE="$RUN_DIR/current_prompt.txt"
EVENTS_FILE="$RUN_DIR/current_events.jsonl"
FINAL_FILE="$RUN_DIR/current_final.txt"
CODEX_OUTPUT_FILE="$RUN_DIR/current_codex_output.txt"
PROGRESS_FILE="$RUN_DIR/current_progress.md"
STATUS_FILE="$RUN_DIR/current_status.txt"
SUPERVISOR_LOG="$RUN_DIR/supervisor.log"

mkdir -p "$RUN_DIR" "$ARCHIVE_DIR"

if [[ ! -f "$PROGRESS_FILE" ]]; then
  cat > "$PROGRESS_FILE" <<'EOF'
現在の進捗率: 0%

今回増えた理由: supervisor を起動しました。

いま詰めている本丸: Project DIVA の macOS ネイティブ移植を開始します。
EOF
fi

extract_progress() {
  sed -n 's/^現在の進捗率: *\([0-9][0-9]*\)%/\1/p' "$PROGRESS_FILE" | head -n 1
}

is_complete() {
  local pct
  pct="$(extract_progress)"
  [[ -n "${pct:-}" && "$pct" -ge 100 ]]
}

is_weekender_full_native_complete() {
  grep -q '^STOP_REASON=weekender_full_native_complete$' "$FINAL_FILE" 2>/dev/null
}

codex_output_has_weekender_stop() {
  grep -q '^STOP_REASON=weekender_full_native_complete$' "$CODEX_OUTPUT_FILE" 2>/dev/null
}

sync_final_file() {
  if [[ ! -s "$FINAL_FILE" && -s "$CODEX_OUTPUT_FILE" ]]; then
    cp -f "$CODEX_OUTPUT_FILE" "$FINAL_FILE"
  fi

  if codex_output_has_weekender_stop && ! is_weekender_full_native_complete; then
    if [[ -s "$FINAL_FILE" ]]; then
      python3 - "$FINAL_FILE" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
data = path.read_bytes()
if data and not data.endswith(b"\n"):
    path.write_bytes(data + b"\n")
PY
    fi
    printf 'STOP_REASON=weekender_full_native_complete\n' >> "$FINAL_FILE"
  fi
}

write_prompt() {
  cat > "$PROMPT_FILE" <<'PROMPT'
/Users/tamakuwa/project_diva_mac で Project DIVA の macOS ネイティブ移植を継続する。

目的:
- ローカル完全版の macOS ネイティブ再実装へ向けて実装を前進させる
- generic prototype から脱し、DIVA らしく見える縦切りを最優先で作る
- 完了または真の限定ブロッカーまで止まらずに作業する
- 途中でユーザーへの返答はしない

最重要:
- 今回は単発実行ではなく supervisor 配下の継続実行である
- 1 回の実行が終わっても、supervisor が即座に再起動する
- したがって「意味のある区切りに到達した」だけでは止まらず、次の未完了マイルストーンへ進める前提で行動する
- 今回の supervisor 停止条件は、Weekender Girl を含む起動からリザルトまでの区間だけ見れば「完全に DIVA」と言える native 実装に到達した時点である
- 旧 `STOP_REASON=weekender_complete` はもう停止条件として扱わない
- 新しい停止条件に到達したら /Users/tamakuwa/project_diva_mac/native_dist/nonstop_exec/current_final.txt の末尾に必ず `STOP_REASON=weekender_full_native_complete` という1行を単独で書く
- overall 完了は 100% 到達時だけとみなすが、今回の supervisor 停止条件は `STOP_REASON=weekender_full_native_complete` または 100% 到達のどちらかでよい

優先順位:
1. 企業ロゴ -> オープニング -> タイトル -> メインメニュー -> 1曲プレイ開始までの boot slice を native で実装する
2. 完全再現する 1 曲は Weekender Girl に固定し、その 1 曲だけでも DIVA らしい UI / HUD / ノーツ / 判定 / リザルトを優先実装する
3. 実データ側の decode / game_db / DSC / payload path を、上の縦切りに必要な範囲から先に解像度を上げる
4. native runtime へ取り込めるものは即座に実装する
5. app / dmg / validation を更新する

現在の前提:
- この作業ディレクトリは Git リポジトリではない
- 既存変更を破棄しない
- Wine / CrossOver / Steam / 元 exe 依存の実行方式は採用しない
- 既存の native prototype, reverse engineering notes, validation scripts を引き継ぐ
- ユーザーは「それっぽく見えること」を強く重視しているので、見た目と起動体験の DIVA らしさを generic 基盤より優先してよい
- まず /Users/tamakuwa/project_diva_mac/native_dist/nonstop_exec/current_progress.md と /Users/tamakuwa/project_diva_mac/native_dist/nonstop_exec/current_final.txt があれば読んで、前回の続きから始める

実行ルール:
- 止まらずに連続実装する
- 重大ブロッカーか overall 完了時以外はユーザーへの返答をしない
- 45〜90分ごと、または意味のある到達点ごとに /Users/tamakuwa/project_diva_mac/native_dist/nonstop_exec/current_progress.md を上書き更新する
- progress には必ず次の3項目を含める
  - 現在の進捗率: XX%
  - 今回増えた理由:
  - いま詰めている本丸:
- 進捗率はローカル完全版 = 100% を基準に同じ尺度で出す
- 変更後はできるだけ型チェック、ビルド、app/dmg、headless validation を回す
- 不要プロセスは各区切りで掃除する
- 途中で generic な汎用音ゲーへ流れそうなら、Weekender Girl 1 曲縦切りと boot slice を優先する
- 1 回の実行を終える前に、次にやることが残っているなら current_final へ中間要約を書いてもよいが、overall 完了扱いにはしない
- 新停止条件未達なら、current_final に中間要約を書いても `STOP_REASON=weekender_full_native_complete` は書かない

新停止条件 (`weekender_full_native_complete`) の完成条件:
- 起動直後の企業ロゴが本物アセットで native 再生される
- オープニングが本物アセットで native 再生される
- タイトル、メインメニュー、選曲導線が DIVA 相当の見た目と遷移で成立する
- Weekender Girl を選択して開始できる
- Weekender Girl の実音源を native 再生できる
- Weekender Girl の実譜面 `pv_626_*.dsc` を native 解釈して進行できる
- Weekender Girl の実 PV 資産を native で表示できる
- HUD、判定、コンボ、CHANCE TIME、ゲージ、リザルトが DIVA と言えるレベルで動く
- その区間に placeholder / surrogate 演出が残っていない
- 実行時に Wine / CrossOver / Steam / DivaMegaMix.exe に依存しない
- `.dmg` から配置した `.app` を起動して、ロゴからリザルトまで通せる

overall 完了条件:
- boot slice と Weekender Girl 縦切りが native 実データにより成立している
- 実ムービー / 実音源 / 実譜面 decode が native runtime に入っている
- ローカル完全版の定義に照らして 100% に到達している

検証ファイル:
- /Users/tamakuwa/project_diva_mac/native_dist/validation_reports/validation-summary.json
- /Users/tamakuwa/project_diva_mac/tmp_validation.json
- /Users/tamakuwa/project_diva_mac/tmp_validation_stress.json

overall 完了時:
- 最終結果を /Users/tamakuwa/project_diva_mac/native_dist/nonstop_exec/current_final.txt に出す
- 進捗率と成果物パス、検証結果、残リスクを簡潔にまとめる
PROMPT
}

loop_count=0
echo "supervisor_started_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")" >> "$SUPERVISOR_LOG"

while true; do
  if is_complete; then
    {
      echo "checked_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
      echo "mode=supervisor"
      echo "status=completed"
      echo "reason=progress_100"
      echo "progress_file=$PROGRESS_FILE"
      echo "final_file=$FINAL_FILE"
    } > "$STATUS_FILE"
    break
  fi
  if is_weekender_full_native_complete; then
    {
      echo "checked_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
      echo "mode=supervisor"
      echo "status=completed"
      echo "reason=weekender_full_native_complete"
      echo "progress_file=$PROGRESS_FILE"
      echo "final_file=$FINAL_FILE"
    } > "$STATUS_FILE"
    break
  fi

  loop_count=$((loop_count + 1))
  run_stamp="$(date -u +"%Y%m%dT%H%M%SZ")"
  run_events="$ARCHIVE_DIR/${run_stamp}_loop${loop_count}_events.jsonl"
  run_final="$ARCHIVE_DIR/${run_stamp}_loop${loop_count}_final.txt"
  run_codex_output="$ARCHIVE_DIR/${run_stamp}_loop${loop_count}_codex_output.txt"

  write_prompt
  : > "$EVENTS_FILE"
  : > "$CODEX_OUTPUT_FILE"
  touch "$FINAL_FILE"

  {
    echo "checked_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
    echo "mode=supervisor"
    echo "status=running"
    echo "loop_count=$loop_count"
    echo "events_file=$EVENTS_FILE"
    echo "final_file=$FINAL_FILE"
    echo "progress_file=$PROGRESS_FILE"
  } > "$STATUS_FILE"

  echo "loop=$loop_count start=$(date -u +"%Y-%m-%dT%H:%M:%SZ")" >> "$SUPERVISOR_LOG"

  set +e
  caffeinate -dimsu "$CODEX_BIN" exec \
    --skip-git-repo-check \
    --dangerously-bypass-approvals-and-sandbox \
    --json \
    -o "$CODEX_OUTPUT_FILE" \
    -C "$ROOT_DIR" \
    - < "$PROMPT_FILE" > "$EVENTS_FILE" 2>&1
  exit_code=$?
  set -e

  sync_final_file
  cp -f "$EVENTS_FILE" "$run_events" >/dev/null 2>&1 || true
  cp -f "$CODEX_OUTPUT_FILE" "$run_codex_output" >/dev/null 2>&1 || true
  cp -f "$FINAL_FILE" "$run_final" >/dev/null 2>&1 || true

  progress_pct="$(extract_progress || true)"
  {
    echo "loop=$loop_count end=$(date -u +"%Y-%m-%dT%H:%M:%SZ") exit_code=$exit_code progress=${progress_pct:-unknown}"
  } >> "$SUPERVISOR_LOG"

  {
    echo "checked_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
    echo "mode=supervisor"
    echo "status=idle"
    echo "loop_count=$loop_count"
    echo "last_exit_code=$exit_code"
    echo "last_events_archive=$run_events"
    echo "last_final_archive=$run_final"
    echo "progress_file=$PROGRESS_FILE"
    echo "final_file=$FINAL_FILE"
  } > "$STATUS_FILE"

  if is_complete; then
    {
      echo "checked_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
      echo "mode=supervisor"
      echo "status=completed"
      echo "reason=progress_100"
      echo "loop_count=$loop_count"
      echo "final_file=$FINAL_FILE"
      echo "progress_file=$PROGRESS_FILE"
    } > "$STATUS_FILE"
    break
  fi
  if is_weekender_full_native_complete; then
    {
      echo "checked_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
      echo "mode=supervisor"
      echo "status=completed"
      echo "reason=weekender_full_native_complete"
      echo "loop_count=$loop_count"
      echo "final_file=$FINAL_FILE"
      echo "progress_file=$PROGRESS_FILE"
    } > "$STATUS_FILE"
    break
  fi

  sleep 2
done
