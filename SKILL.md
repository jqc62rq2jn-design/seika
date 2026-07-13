# shift-table-textify

## 目的
- 月次シフト表の画像を、対象者の勤務日テキストとJSONに正しく変換する。

## 対象
- 対象者は `Shoto` 行のみを読む。
- 1か月分の画像シフト表またはPDFシフト表を入力とする。
- PDFは「画像相当」として扱い、ページ上の日付ヘッダ列と `Shoto` 行を突合して判定する。

## 月次更新ルール
1. `shift_templates` は画像提出のたびに再取得する。
2. シフト記号（例: `H`）の意味は月ごとに変わる前提で扱う。
3. 前月の `shift_templates` は流用しない。
4. 保持するシフトJSONは最大3か月分とする。
5. 新しい月を追加するとき、同じ `target_month` が既にある場合はその月のデータを置き換える。
6. 既に3か月分あり、さらに別の月を追加する場合は `target_month` が最も古い月のデータを削除して新しい月を追加する。
7. 同一月内で同一記号に複数時間帯が見つかった場合は不整合として確認を依頼する。

## 読み取りルール
1. 日付列（1日〜月末）に対応する `Shoto` セルを左から順に確認する。
2. セルが「アルファベット1文字」の場合のみシフト入りと判定する。
3. `OFF`、`-`（夜勤明け）、空欄、2文字以上の表記は休みとして扱う。
4. シフト記号の時間帯は表下段の定義表で対応づける（例: `H = 20:00-08:00`）。
5. 月と日付は表ヘッダ（例: `2026年2月`）を基準にする。

## 出力仕様
- 出力はシフト入り日のみ列挙する。
- 形式は `YYYY-MM-DD <SHIFT_CODE> <START-END>` を基本とする。
- 例: `2026-02-01 H 20:00-08:00`

## 時刻変換ルール（勤怠入力向け）
1. `HH:MM-HH:MM` を開始分・終了分に分解する。
2. 終了分が開始分以下なら夜勤と判定し、終了分に `24時間` を加算する。
3. 変換後の開始・終了を `HHMM` 4桁文字列にする（`H` が2桁を超えることを許容）。
4. 例: `20:00-08:00` は `start_time=2000`、`end_time=3200`。
5. 残業加算は `end_time` と分離し、別フィールド（例: `overtime_plus_minutes=10`）として保持する。
6. 実入力の終了時刻は `end_time + overtime_plus_minutes` を分計算して求める（例: `3200 + 10分 = 3210`）。

## 申請日オフセット判定ルール
1. `apply_offset_days` がテンプレートに明示されていれば、その値を最優先で使う。
2. 明示値がない場合、時刻変換の手順2で夜勤判定になったシフトは `apply_offset_days=1` とする。
3. 明示値がない場合、夜勤判定にならないシフトは `apply_offset_days=0` とする。
4. 実行日の対象抽出は `work_date + apply_offset_days == run_date` で行う。

## JSON出力仕様（推奨）
- ルートは複数月保持を前提とし、`months` 配列で月ごとのデータを保持する。
- 正本の保存先は原則 [`ops/kintai/shift_schedule.json`](/Users/tamakuwa/seika/ops/kintai/shift_schedule.json) とし、シフト表を受け取ったらこのファイルを更新する。
- 明示的に別ファイル出力を依頼されない限り、確認用・一時用を含めて別名の `.json` を新規作成しない。
- `months` の各要素は少なくとも `target_month`、`shift_templates`、`entries` を持つ。
- `target_month` は `YYYY-MM` 形式とする。
- `shift_templates` には画像から再取得した記号ごとの `start_time` / `end_time` を保存する。
- `end_time` は加算前の値（例: `3200`）を保存する。
- 残業分は `overtime_plus_minutes` で保持し、実入力時に加算する。
- `apply_offset_days` は任意項目とし、未指定時は夜勤判定から自動算出する。
- 勤務場所は `workplace` に `office` または `home` を保存する。日別、シフトテンプレート、月の `defaults` の順で上位設定を優先し、すべて未指定なら `office` とする。
- 既存データの `work_place` は互換入力として読み取れるが、新規・更新時は `workplace` を使う。
- 日別データは `entries` に `date` または `work_date` と `shift` を持たせる。
- `updated_at`、`version` などのメタ情報を月ごとに持たせてよい。
- 同じ `target_month` を再生成した場合は、その月の要素だけを置き換える。
- 新しい月を追加して4か月目になる場合は、`target_month` が最も古い要素を削除して3か月に戻す。
- ユーザーから「起こしてほしい」と依頼された場合は、結果をそのまま `.json` 形式で作成・提示する。
- 確認は原則 `.json` の内容確認で完了とする（別途テキスト一覧の併記は必須にしない）。

## 手順
1. 画像から対象月と対象者行を特定する。
2. 日付ごとに `Shoto` セル値を取得する。
3. ルールに従って「勤務」か「休み」を分類する。
4. PDF入力の場合は、日付ヘッダ件数と `Shoto` セル件数の一致を確認してから判定する。
5. 勤務日のみを月単位の `.json` データに整形し、原則として [`ops/kintai/shift_schedule.json`](/Users/tamakuwa/seika/ops/kintai/shift_schedule.json) へ反映する。
6. 既存の `months` 配列がある場合は、同月置換または最古月削除ルールを適用して更新する。
7. 更新後の [`ops/kintai/shift_schedule.json`](/Users/tamakuwa/seika/ops/kintai/shift_schedule.json) をユーザーに確認してもらう。
8. 明示的に止められていない限り、更新した `target_month` を [`scripts/sync_shift_calendar.py`](/Users/tamakuwa/seika/scripts/sync_shift_calendar.py) で macOS Calendar に同期する。

## 確認観点
- アルファベット1文字以外を誤って勤務扱いしていないか。
- 日付の取り違え（曜日列ずれ、月跨ぎ）がないか。
- シフト記号と時間帯の対応が定義表と一致しているか。
- PDF入力時に、日付ヘッダ件数と `Shoto` セル件数が一致しているか。
- `months` 配列が最大3か月に保たれているか。
- 同月更新時に重複追加ではなく置換になっているか。
- Calendar 同期後、対象月の予定が `シフト<SHIFT_CODE>` のタイトルで反映されているか。
- Calendar 同期はバックグラウンドで行い、前面アプリを奪っていないか。

## Calendar 同期ルール
- 実行は原則 [`scripts/sync_shift_calendar.py`](/Users/tamakuwa/seika/scripts/sync_shift_calendar.py) を使う。
- 例:
  - `python3 scripts/sync_shift_calendar.py --month 2026-05`
  - `python3 scripts/sync_shift_calendar.py --month 2026-05 --dry-run`
- 予定タイトルは必ず `シフト<SHIFT_CODE>` とする。
  - 例: `H` なら `シフトH`
  - `A` なら `シフトA`
- シフトコードが増えても、タイトルは固定で `シフトH` にせず、その日の `shift` 値を使う。
- 予定時刻は `shift_templates` または entry override の `start_time` / `end_time` から組み立てる。
- `end_time` が `2400` を超える夜勤は翌日へ跨る予定として登録する。
- 同月再同期時は、同月の `seika-shift-sync` マーカー付き予定を一度消してから再作成し、重複を残さない。
- 同期先カレンダーは、明示指定がなければ最初の書き込み可能カレンダーを使う。
- Calendar アプリを前面に出さず、バックグラウンドで同期する。

# shift-h-alarm-toggle

## 目的
- `shift_schedule.json` を正として、`Shoto` の `H` シフト日だけを対象に、指定日が該当するか判定する。
- GUI には頼らず、まず「その日が本当に H か」を機械的に確定する。

## 制約
- macOS の Clock は Apple 公式ガイド上、`Repeat` で **曜日単位** の繰り返しを持つ設計で、任意の日付列をそのままアラームへ結びつける API / CLI はこの repo には無い。
- そのため、**非GUIで確実に実装できる範囲**は次の2つに限る。
  1. 指定日が `H` かどうかの判定
  2. 月内の `H` 日一覧の抽出
- 月内すべての `H` 日へ通知を出したい場合は、Clock アラームではなく Calendar アラートへ寄せる前提で扱う。
- 参考: [Macの時計でアラームを設定する - Apple サポート](https://support.apple.com/ja-jp/guide/clock-mac/apdwe31bfcbc/mac)

## 実行コマンド
- 実行は原則 [`scripts/shift_alarm_targets.py`](/Users/tamakuwa/seika/scripts/shift_alarm_targets.py) を使う。
- 例:
  - `python3 scripts/shift_alarm_targets.py --date 2026-06-12`
  - `python3 scripts/shift_alarm_targets.py --month 2026-06`
  - `python3 scripts/shift_alarm_targets.py --month 2026-06 --shift A`
- 出力は JSON とする。
- `shift_alarm_targets.py` 自体は引き続き `--shift` 指定の一致判定を返す。
  - `--date` は `{"date":"YYYY-MM-DD","target_month":"YYYY-MM","shift":"H","matches":true|false}`
  - `--month` は `{"target_month":"YYYY-MM","shift":"H","dates":["YYYY-MM-DD", ...]}`
- 実運用の [`shift_h_alarm.py`](/Users/tamakuwa/seika/shift_h_alarm.py) は、この helper とは別に **その日に何らかのシフトがあるか** を見て鳴動を決める。

## 手順
1. まず [`scripts/shift_alarm_targets.py`](/Users/tamakuwa/seika/scripts/shift_alarm_targets.py) で、指定日または対象月のシフト情報を確認する。
2. 単発日の依頼なら、判定できてその日にシフトが無いと確定した時だけ自動化を止める。
3. 対象月が無い・壊れているなどで判定不能な場合は、fail-open で鳴らす側に倒す。
4. 既存の Clock を直接触るのではなく、原則として [`shift_h_alarm.py`](/Users/tamakuwa/seika/shift_h_alarm.py) の独自アラームを使う。
5. 毎日 17:50 に起動する launchd agent は [`scripts/install_shift_h_alarm_launch_agent.py`](/Users/tamakuwa/seika/scripts/install_shift_h_alarm_launch_agent.py) で入れる。
6. 鳴動中の停止は [`scripts/stop_shift_h_alarm.py`](/Users/tamakuwa/seika/scripts/stop_shift_h_alarm.py) を使う。

## 確認観点
- `target_month` が `shift_schedule.json` と一致しているか。
- シフトがある日を取りこぼしていないか。
- `--date` 判定で、対象日が entries に無い時だけ鳴らさない動きになっているか。
- 対象月が見つからない時に fail-open で鳴るか。
- GUI へ依存する前に、必ずこの JSON 判定を通しているか。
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

# hoyoverse-topup-purchase

## 目的
- HoYoVerse 公式のゼンレスゾーンゼロ チャージセンターで、指定されたアイテムだけを安全に購入する。

## 対象URLと表示言語
- 対象は [`https://sdk.hoyoverse.com/payment/zenless/index.html#/`](https://sdk.hoyoverse.com/payment/zenless/index.html#/) に固定する。
- Playwright の browser context は必ず `locale='ja-JP'` で起動する。
- ログイン iframe の `lang` も日本語側（`ja-jp`）になることを確認する。
- 画面が日本語になっていない場合は購入処理に進まない。

## 実行コマンド
- 実行は原則 [`scripts/hoyo_store_purchase.py`](/Users/tamakuwa/seika/scripts/hoyo_store_purchase.py) を使う。
- 例:
  - `python3 scripts/hoyo_store_purchase.py "マンスリーパス"`
  - `python3 scripts/hoyo_store_purchase.py "エリーファンド"`
  - `python3 scripts/hoyo_store_purchase.py "モノクローム ×300"`
- 既定では **headless + dry-run** とする。明示的に `--execute` が付いた時だけ購入を実行する。
- 前面表示が必要な時だけ `--headed` を付ける。
  - `python3 scripts/hoyo_store_purchase.py "マンスリーパス" --headed`
  - `python3 scripts/hoyo_store_purchase.py "マンスリーパス" --execute --headed`

## 認証
- HoYoVerse 認証情報は `zzz_redemption` と同じ取得方法を使う。
- macOS Keychain の service `seika-hoyoverse` から、account `login_email` と `login_password` を読む。
- 同じ service の `expected_uid` は必須とし、必要なら `expected_nickname` も設定する。
- persistent profileに既存セッションがあっても、送信直前に画面上identityを再取得して期待値と照合する。不一致・取得不能なら停止する。
- 平文の認証情報を Skill 内に保存しない。

## 到達確認
- ログイン後は次が見えることを確認する。
  - `アカウント詳細`
  - `UID:`
  - `ニックネーム：`
  - `チャージ`
- ログイン後に商品一覧へ進む CTA は、実際の進行ボタン `button.role__start`（表示文言 `チャージ`）を使う。
- 商品一覧ページでは少なくとも次が見えることを確認する。
  - `お支払い方法`
  - `商品選択`

## 商品一覧の取得
- 商品カードは原則 `.product__type-item` から読む。
- 商品名・価格・売り切れ状態を抽出する。
- 取得した商品一覧と選択結果の証跡は [`.playwright/hoyo-artifacts/`](./.playwright/hoyo-artifacts/) に保存する。
- artifact directoryは`0700`、fileは`0600`とし、7日経過または40ファイル超過で古いものから削除する。
- スクリーンショットはfull-pageを使わず、account/payment要素とUID・nickname・card表示・注文参照を黒塗りする。
- JSON証跡には生のUID・nickname・注文参照を保存しない。旧`output/`もGit除外する。

## 支払い前の必須確認
- 数量は常に `1` 固定とする。
- `UID`、`ニックネーム`、`アカウント` を画面上で確認する。
- 画面上の`UID`がKeychainの`expected_uid`と一致することを必須とし、`expected_nickname`設定時はnicknameも一致させる。
- `商品名`、`価格`、`支払い方法` を確定してから先へ進む。
- 既定の価格上限は `JP¥3,000` とする。これを超える商品は購入を実行しない。
- 支払い方法は固定設定を使う。固定設定が無い場合は購入を実行しない。

## 支払い方法ルール
- 自動で支払い方法を推測しない。
- 既定の固定支払い方法は `クレジットカード/デビットカード` とする。
- 実装上も `クレジットカード/デビットカード` を明示的に確認し、別の方法が選ばれている場合は切り替える。
- 保存済みカードが見つからない場合は、その時点で停止する。

## 許可商品ルール
- 許可商品は次だけに限定する。
  - `インターノット会員権`
  - `エリーファンド• プレミアムプラン`
  - `モノクローム ×60`
  - `モノクローム ×300`
  - `モノクローム ×980`
  - `モノクローム ×1980`
  - `モノクローム ×3280`
  - `モノクローム ×6480`
- 上記以外の商品は、明示指示があっても既定では購入対象にしない。

## 別名と禁止ルール
- `マンスリーパス` は `インターノット会員権` と同義として扱う。
- `インターノット会員権` と指示された場合も、そのまま `インターノット会員権` として扱う。
- `エリーファンド` は必ず `エリーファンド• プレミアムプラン` の意味として扱う。
- `エリーファンド• 成長プラン` は存在しないものとして扱い、購入対象にしない。
- `エリーファンド• 成長プラン` を直接指示されても実行しない。
- `モノクローム` 系は、対応する `モノクローム ×N` が直接明示された時だけ購入候補に含める。
- 商品が見つからない時の類似候補探索では、`モノクローム` 系を絶対に候補に出さない。
- 他商品の曖昧一致や代替候補として `モノクローム` 系を選んではいけない。

## マッチングルール
- 完全一致を最優先する。
- 許可された別名マップ以外で勝手に言い換えない。
- 一致しない場合や候補が複数ある場合は、勝手に近い商品へ進まない。
- `モノクローム` 系は、完全一致または明示された `×N` 指定がある場合だけ通す。

## 実行手順
1. `locale='ja-JP'` で対象 URL を開く。
2. `ログイン` を押し、Keychain の認証情報で HoYoVerse 通行証にログインする。
3. `アカウント詳細`、`UID`、`ニックネーム` が見え、Keychainの期待identityと一致することを確認する。
4. 進行ボタン `チャージ` を押して商品一覧を開く。
5. 商品一覧から許可商品ルールと別名マップに従って 1 件に特定する。
6. 支払い方法を固定設定どおりに選ぶ。
7. 数量 `1`、商品名、価格、支払い方法のマスク済み証跡を保存する。
8. 価格上限や禁止ルールに違反せず、送信直前のidentity再照合にも成功したことを確認し、**明示的に `--execute` が指定された時だけ** 購入を実行する。

### 決済submit後の結果不明
- `--execute` では、支払いclick前に persistent profile 配下の
  `.seika-hoyo-purchase-pending.json` へ決済予定を保存する。
- click後は購入完了表示と一意な注文参照の両方を確認できた場合だけ成功とする。
- timeout、通信断、完了画面のDOM変更などで注文参照を確認できなければ
  `unknown_after_submit` としてpendingを保持し、自動再実行しない。
- pendingは注文履歴・カード明細等で成否を手動照合するまで削除しない。
  照合せず削除して再実行してはならない。

## 確認観点
- 画面が日本語で表示されているか。
- ログイン後に `UID` と `ニックネーム` が見えているか。
- 送信直前のUID（および設定時のnickname）がKeychainの期待identityと一致しているか。不一致・取得不能で停止するか。
- `button.role__start` の `チャージ` から商品一覧へ進めているか。
- 商品名解釈で `マンスリーパス -> インターノット会員権`、`エリーファンド -> プレミアムプラン` が正しく適用されているか。
- `エリーファンド• 成長プラン` が選択不能になっているか。
- 商品が見つからない時に `モノクローム` 系へ誤ってフォールバックしていないか。
- `JP¥3,000` を超える商品を自動で通していないか。
- artifactがprivate path・private mode・保持上限・マスク方針を満たし、`output/`がGit除外されているか。
