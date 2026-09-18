# Daily Automationの許可範囲

## Daily Automation 運用
- `master` の daily automation は司令塔処理だけを行う
  - やること: `#188` / `#189` / open issue の確認、formalize、ownership ラベル付与、handoff コメント
  - やらないこと: tracked file 編集、PR 作成、PR マージ、コード実装
- `check-existing` の daily automation は `full-audit` を前提に repo 全体を確認し、findings を `#188` に残す
- `fix-proposal-*` の daily automation は、自分の `agent:fix-proposal-*` ラベルに加えて `auto-fix-ok` が付いた issue だけを実装対象にする
- `fix-proposal-*` の daily automation は、次のいずれかのラベルが付いた issue を自動実装しない
  - `manual-review`
  - `breaking-risk`
  - `ops-risk`
  - `security-high`
  - `feature`
- `feature-main` は daily automation の自動実装レーンとしては使わない。自動化する場合でも `#189` への提案コメントまでに留める

