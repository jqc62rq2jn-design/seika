# Task Routing Guide

司令塔スレッド（`master` worktree）で受けたタスクを、司令塔で完結するか、既存の branch / worktree に振り分けるか判断するためのガイド。

## 現在の担当先
- `master`
  - 役割: 司令塔 / 同期確認 / worktree 管理 / 最終統合確認
  - パス: `/Users/tamakuwa/seika`
- `codex/check-existing`
  - 役割: 調査・再現・ログ確認・原因切り分け
  - 主担当: issue `#176-#180` の横断調査
  - パス: `/Users/tamakuwa/.codex/worktrees/check-existing/seika`
- `codex/feature-main`
  - 役割: 本命実装
  - 主担当: issue `#179`, `#180`
  - パス: `/Users/tamakuwa/.codex/worktrees/feature-main/seika`
- `codex/fix-proposal-1`
  - 役割: 個別不具合修正 1
  - 主担当: issue `#176`
  - ラベル: `agent:fix-proposal-1`
  - パス: `/Users/tamakuwa/.codex/worktrees/fix-proposal-1/seika`
- `codex/fix-proposal-2`
  - 役割: 個別不具合修正 2
  - 主担当: issue `#177`
  - ラベル: `agent:fix-proposal-2`
  - パス: `/Users/tamakuwa/.codex/worktrees/fix-proposal-2/seika`
- `codex/fix-proposal-3`
  - 役割: 個別不具合修正 3
  - 主担当: issue `#178`
  - ラベル: `agent:fix-proposal-3`
  - パス: `/Users/tamakuwa/.codex/worktrees/fix-proposal-3/seika`

## ルーティング基準
- 司令塔だけで完結できるなら、無理に他スレッドへ振らず `master` で処理してよい
- 調査・再現・ログ確認・原因切り分けだけなら `codex/check-existing`
- feed 共通の構造改善、共通 health、fixture / smoke test 整備なら `codex/feature-main`
- issue `#176` に直接関係する修正は `codex/fix-proposal-1`
- issue `#177` に直接関係する修正は `codex/fix-proposal-2`
- issue `#178` に直接関係する修正は `codex/fix-proposal-3`
- 複数 issue にまたがるが、まず現状把握が必要なら `codex/check-existing`
- 本命実装の blocker だけを切り出すなら `codex/fix-proposal-*`

## 司令塔で完結してよいタスク
- 情報収集
- 疑問への回答
- 方針相談
- issue の監査や整理
- Git / worktree 管理
- 軽い状態確認
- 「どの担当先に振るべきか」の判定

## 他スレッドへ振る方がよいタスク
- 実装
- まとまった修正
- テスト追加
- 複数ファイルにまたがる変更
- 長時間かかる調査
- 調査しつつそのまま修正まで入る作業

## 司令塔の返答フォーマット
司令塔スレッドでは、他スレッドへ振る時だけ原則として次の形で返す。

```md
担当先
- `codex/...`

理由
- ...

作業パス
- `/Users/...`

そのまま貼る指示文
```text
ここに次スレッドへ渡す依頼文
```
```

## そのまま貼る指示文の書き方
- 1文目で「何をしてほしいか」を明確にする
- 2文目で「どの issue / どの範囲か」を明確にする
- 3文目で「やらないこと」や副作用禁止を明確にする
- 必要なら最後に「結果の返し方」を明記する

例:

```text
issue #177 の修正をお願いします。
一部ターゲットだけ壊れても health に反映されない問題に絞って、関連箇所の修正とテスト追加まで進めてください。
デプロイや再起動はせず、変更内容・実行コマンド・テスト結果を最後にまとめてください。
```

## 迷った時の優先順
1. まず「司令塔で完結できるか」を見る
2. 完結しないなら `check-existing`
3. 明確に `#176` / `#177` / `#178` に落ちるなら対応する `fix-proposal-*`
4. `#179` / `#180` のような構造改善・共通化なら `feature-main`
