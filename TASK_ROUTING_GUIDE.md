# タスクの担当を決める

単独で完結できる依頼は、現在の担当が実装・検証・統合まで進める。独立した並列変更、別担当への引き継ぎ、明示された監査レーンが必要なときに以下を使う。単なる誤字修正や局所調査を、担当分けのためだけに全体監査へ広げない。

## 担当の選択

| 担当 | 用途 | 記録先 |
| --- | --- | --- |
| `master` | 単一writerでの作業、司令塔、同期・統合確認 | 他レーンから渡す時は #187 |
| `codex/check-existing` | 実装前の独立調査・再現、明示された横断監査 | #188 |
| `codex/feature-main` | 独立して進めるnet-new feature | #189 |
| `codex/fix-proposal-1` / `2` / `3` | 既存機能の修正・proposal・design・test-gapの独立作業 | 対象product issue |

正本は `/Users/tamakuwa/seika`。既存レーンの慣例パスは `/Users/tamakuwa/.codex/worktrees/<lane>/seika` だが、割当前に `git worktree list` とissue ownershipで実在・稼働状態を確認する。履歴上のパスだけで担当やcheckoutを決めない。

- 関連する依存変更は同じ担当・統合系列にまとめる。分けるときは統合順を定める。
- `fix-proposal-*` に渡すときは、対象の生issueに担当ラベルを付けてから引き継ぐ。既存機能の修正を `agent:feature-main` に付け替えない。
- 他担当のissueを勝手にclaimしない。競合優先度は `fix-proposal-1` > `2` > `3`。
- ユーザーの「実装」依頼は原則commit・push・PR・master反映まで。デプロイと再起動は別途明示依頼が必要。

## 必要な場合だけ読む詳細

- issue作成、担当付与、引き継ぎ、競合解決: [ownership.md](docs/agent-workflows/ownership.md)
- `check-existing` の監査、所見の提出: [audit.md](docs/agent-workflows/audit.md)。そのレーンへ監査を依頼した場合は、明示的な除外がなければrepo全体を対象にする。
- daily automationの実行・変更: [automations.md](docs/agent-workflows/automations.md)。手動依頼の実行権限と混同しない。
- 新しい依頼文を作る: [task-prompts.md](docs/agent-workflows/task-prompts.md)

司令塔内で完結した場合は、担当先やinboxコメントの定型報告を使わず、変更内容と検証・統合結果を直接伝える。
