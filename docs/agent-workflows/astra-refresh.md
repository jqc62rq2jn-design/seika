# スキルと依頼文の見直し（2026-09-18）

対象はseikaのリポジトリ内のエージェント向け指示。基準コミットは `6bafb05c7bb192305ecd4a5220d02c7806d2ed23`。

参考: [Rethinking skills and prompts for GPT-6 Astra](https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra)、[公式のスキル配置・発見仕様](https://developers.openai.com/codex/skills)。

## 発見した問題と対応

| 問題 | 対応 |
| --- | --- |
| ルートSKILL.mdに勤務表・アラーム・課金購入が混在し、無関係な依頼でも詳細を読む規約だった | ルートを短い索引にし、用途が一致するスキルとrunbookだけ読む |
| 見出しだけのスキル集で、repo内の正式な発見ディレクトリとfrontmatterが無い | `.agents/skills/<name>/SKILL.md` に3件を配置し、短く具体的なdescriptionを付与 |
| 担当分けガイドに、監査・ownership・automationの細則と同じ指示の反復がある | ガイドは判断の入口にし、該当作業時だけ読む3参照へ分離。既存の担当・決済・秘密情報の境界は維持 |
| 単独実装でも担当分けや全体監査へ誘導され得る | 単独で完結する依頼を直接完了できると明記。明示された横断監査の全範囲確認は維持 |
| 計画や最初の実装で止まる余地、検証を過剰に繰り返す余地 | 成果と受入れ証拠を起点に、実装・関連検証・PR・master反映までの完了条件と停止条件を明記 |
| アラーム文書でClockの制約、H判定helper、全シフトを対象とする実アラームが混同される | それぞれの責務を区別し、現在の鳴動停止と本日の予約抑止、復帰登録と復帰実行も区別 |

## 維持した境界

- 勤務表のShoto行限定、月ごとの定義取得、最大3か月、夜勤・残業・申請日、Calendar同期の保留指示。
- 課金商品の許可リスト・厳密な別名、数量1、上限JP¥3,000、固定支払い方法、送信直前の期待identity確認、秘密情報の非表示、決済結果不明時のpending保持と再実行禁止。
- Gitの既存変更保護、依存変更の統合順、PRとmaster反映。デプロイ・再起動は実装と分離。
- daily automationの制限と、fixレーンのownership競合優先度。

## 検証

- 3スキルをskill-creatorの `scripts/quick_validate.py` で検証し、全件成功。検証器用PyYAMLは一時venvだけへ導入し、プロジェクト依存は変更しない。
- ローカルMarkdownリンクの到達先を検査。runtime生成のartifactディレクトリを除き欠落なし。
- 勤務表と課金購入のrunbookは、基準SKILL.mdからパス移植と実行cwdの注記を除いて本文一致を確認。
- `python -m unittest tests.test_shift_alarm_targets tests.test_shift_calendar_sync tests.test_shift_h_alarm tests.test_shift_h_alarm_pid_lock tests.test_hoyo_store_purchase tests.test_hoyoverse_identity tests.test_seika_restart_notifier`: 87 tests、OK。AGENTS.mdを読む再起動文体ローダーも対象。
- 独立した読取り専用エージェントで7ケースを評価。専用スキル不要のREADME修正、Calendar同期保留、勤務表読込失敗時の明示停止、予約停止、価格だけの照会、支払い方法欠落、決済結果不明の再試行を扱った。実アカウント・課金・launchd・Calendar操作は評価では実行していない。
- 評価で出たClock/独自アラームの混同とH/helperの混同を修正。予約停止は将来の復帰実行を待つ意味ではなく、抑止と復帰登録の確認であると明記。勤務表索引にも同期保留の例外を明記。
- `python -m unittest discover -s tests -p 'test_*.py'`: 全1047 tests、OK（Python 3.14）。
- `uvx --from 'ruff==0.15.21' ruff check .` と `python3 scripts/check_github_action_pins.py`: 成功。
- `git diff --check`: 成功。
- [PR #525](https://github.com/jqc62rq2jn-design/seika/pull/525)のGitHub Actionsは、アカウントの支払い/利用上限に関するannotationによりジョブが起動しなかった（stepsなし）。CI成功とは報告しない。ローカル全回帰で補完したが、Linux/Python 3.10・3.11・3.14のホストCIを実行した証拠ではない。CIや保護設定を変更して通したことにはしない。

構造検査と限定的なシナリオの読み合わせであり、すべてのモデルでの自動選択精度、実サービス操作の成功、実測トークン削減率を保証するものではない。ここで外部に副作用を与えるテストを実行してはいない。
