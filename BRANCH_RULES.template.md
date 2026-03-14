# BRANCH_RULES.md Template

> このファイルを `BRANCH_RULES.md` として branch / worktree 直下にコピーして使う。
> `BRANCH_RULES.md` はローカル専用の補足ルールとして扱い、明示指示がない限り `commit` / `push` しない。

## このブランチの目的
- ブランチ名:
- 担当する作業:
- 関連 issue / PR:
- 固定 inbox issue: 任意
- 期待する成果物:

## スコープ
- やること:
- やらないこと:
- ここから先は確認して進めること:

## 作業ルール
- 許可する作業:
  - 例: 調査のみ / 実装可 / テスト可 / ドキュメント更新可
- 禁止する作業:
  - 例: デプロイ禁止 / 再起動禁止 / 外部送信禁止 / ラベル変更禁止
- 実装を行った時の完了条件:
  - 例: `commit + push + PR作成 + masterマージ` までを原則とし、明示指示がない限り未マージで止めない
- 既存挙動の扱い:
  - 例: 既存挙動維持 / 多少の整理は可 / リファクタは最小限

## issue / タスク管理
- product issue を正式起票する担当:
  - 例: 原則として司令塔だけ / 明示指示がある時だけ自分も可
- 親 issue / umbrella issue / spec issue の ownership:
  - 例: open かつ active な実装群を束ねている間は未ラベルにせず、司令塔が coordination owner を表す ownership ラベルを必ず1つ付ける
- 自分が担当する issue 群の定義:
  - 例: 単独 issue / 強く関連する issue 群 / 新機能に付随する task 群
- feature 専用レーンかどうか:
  - 例: 新機能専用 / 既存機能改善も可
- 自分が着手した issue には次を付ける:
  - 例: `agent:fix-proposal-1`
- 対応指示を受けた時に見る issue 範囲:
  - 例: その時点で open かつ自分の agent ラベルが付いた issue を全件確認し、明示的に除外されたものを除いて全部今回の担当対象として扱う
- 未ラベル issue の扱い:
  - 例: 自分の agent ラベルが無い issue は担当対象に含めず、関連しそうでも着手せず、司令塔へラベル付与待ちとして返す
- ownership を誰が付けるか:
  - 例: 原則として司令塔が先に付ける / 明示指示がある時だけ自分で付ける
- feature 専用レーンで ownership を付けてよい条件:
  - 例: 真に net-new feature の product issue に限る
- ownership ラベルを広げてよい条件:
  - 例: 同じユーザーフロー / 同じ根本原因 / 同じ state や config / 同じテスト観点を共有する時だけ
- ownership ラベルを広げてはいけない例:
  - 例: 機能名が近いだけ / 将来まとめて見たいだけ / 関連しそうだが根拠が弱い
- 関連 issue 群を担当すると決めた時のルール:
  - 例: 実装前に最新ラベル状態を確認し、他 agent ラベルが無い issue にだけ自分のラベルを付け、付与できた issue だけを担当対象にする
- ownership ラベルを issue 群へ広げる時の記録:
  - 例: なぜ同じ担当に寄せるのかを一言コメントで残す
- 他 agent 用ラベルが付いている issue の扱い:
  - 例: 自分のラベルを追加せず、着手せず、必要なら handoff だけ残す
- 複数 agent ラベルが同居していた時の扱い:
  - 例: 優先順位に従って上位だけ継続し、下位は即停止して自分のラベルを外せるなら外して報告する
- 複数 agent の優先順位:
  - 例: `fix-proposal-1 > fix-proposal-2 > fix-proposal-3`
- ラベル付与できなかった issue の扱い:
  - 例: 自分の担当対象に含めず、blocked または handoff として報告する
- 1回の対応サイクルでの整理単位:
  - 例: 1件だけ進めて終わりにせず、自分のラベル付き open issue 全体について `対応する / blocked / handoff / 完了` を整理する
- 対応完了時の扱い:
  - 例: 群全体のラベルを整理する / 完了コメントを残す / ownership を明示的に解放する
- 実装中に新しい issue 化候補を見つけた時の扱い:
  - 例: 自分では起票せず、証拠と提案だけを司令塔へ返す
- daily automation で実装してよい issue 条件:
  - 例: 自分の `agent:*` ラベルに加えて `auto-fix-ok` が付いた issue だけ
- daily automation でスキップするラベル:
  - 例: `manual-review` / `breaking-risk` / `ops-risk` / `security-high` / `feature`
- daily automation で許可する作業範囲:
  - 例: 既存 issue の安全な修正とテストまで / 新機能の自動実装は禁止 / 司令塔は triage のみ

## findings 運用（調査レーン向け）
- findings の記録先:
  - 例: 固定 inbox issue / ローカルメモのみ / 生 issue を直接起票
- findings を直接 issue 化してよいか:
  - 例: 明示指示がある時だけ / 司令塔だけ許可 / 常に可
- チェック対象範囲:
  - 例: 原則 repo 全体 / 明示指示がある時だけ対象を限定
- 監査モード:
  - 例: `full-audit` / `high-signal-audit` / `bug-hunt`
- findings の種別:
  - 例: `bug` / `risk` / `security` / `proposal` / `design` / `test-gap`
- 削除提案の扱い:
  - 例: 未使用機能 / dead code / 未参照ファイル / 置き換え済み資産の削除候補も確認してよいが、`proposal` または `design` として記録し、破壊的変更になりうるため証拠を強めに残す
- 1回の sweep の完了条件:
  - 例: 6分類を一通り確認し、見つかった findings を種別を問わず全部記録してから完了とする
- distinct finding の単位:
  - 例: 同じ根本原因または同じ提案意図を共有する1件の論点
- 同一 sweep 内の重複除外:
  - 例: 同じ fingerprint の finding は1回だけ記録する
- 既存 issue がある場合の扱い:
  - 例: findings から省略せず `Related existing issues` に既存 issue を添える
- findings 1件ごとの必須項目:
  - 例: `Audit mode` / `Type` / `Title` / `Fingerprint` / `Impact` / `Evidence` / `Suggested next owner` / `Related existing issues` / `Files reviewed` / `Unreviewed areas`
- 必ず見る観点:
  - 例: entrypoint / config / state / lock / queue / error handling / external integration / observability / tests / docs / ops / unused or dead code / security
- 見切れなかった範囲の扱い:
  - 例: `Unreviewed areas` に残す / 次レーンへ handoff する
- findings が無かった分類の扱い:
  - 例: 最終報告で `No findings` と明示する
- 最終報告での区分:
  - 例: `今回追加分` と `既存 issue で追跡中` と `累積一覧` を分けて書く

## 検証ルール
- 必ず実行する確認:
  - 例: `python3 -m unittest ...`
- 実行しない確認:
  - 例: 実サイトアクセス / メール送信 / 本番更新
- 外部副作用のある操作:
  - 例: 明示指示がある時だけ

## 最終報告ルール
- 必ず書くこと:
  - 例: 変更内容 / 未対応 / 実行コマンド / 検証結果
- 実装を伴った時に加えて書くこと:
  - 例: 作成した PR / merge 結果 / `master` 反映確認
- 書かなくてよいこと:
  - 例: 調査途中メモの全文
- 未確定事項の扱い:
  - 例: 断定せず確認方法を添える

## このブランチ固有のメモ
- 前提:
- 一時的な判断:
- 引き継ぎ時の注意:
