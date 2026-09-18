# issueの担当・引き継ぎ・競合

## inbox issue 運用
- 固定 inbox issue を持つのは `master` / `check-existing` / `feature-main` の3レーンだけとする
- 司令塔がこの3レーンへ仕事を渡す時は、原則として対象レーンの inbox issue にコメントを残す
- handoff 用に毎回新しい issue を起票しない。既存 product issue は product issue のまま維持し、必要な指示だけを inbox issue のコメントで管理する
- product issue を実装対象として握る時は、必要に応じて `agent:fix-proposal-*` ラベルなどで ownership を表現する
- `fix-proposal-*` には固定 inbox issue を持たせず、司令塔が見つけた修正対象は生 issue を直接起票または指定して渡す
- 複数の独立作業が生まれて本当に別チケット化が必要な時だけ、新規 issue を追加で作る
- inbox を持つレーン側は、自分の inbox issue の最新コメントを優先して読み、進行中 task と矛盾する場合は司令塔へ確認する

## product issue 起票ルール
- product issue の正式起票と close / reopen 判断は、原則として司令塔が行う
- `check-existing` / `feature-main` / `fix-proposal-*` は、明示指示がない限り product issue を直接起票しない
- 各レーンが新しい不具合、提案、follow-up task を見つけた時は、まず既存 issue または inbox issue に evidence と提案を残し、正式 issue 化は司令塔へ返す
- 司令塔が新しい product issue を起票して `fix-proposal-*` に渡す時は、起票と同時、または直後に担当レーンの `agent:fix-proposal-*` ラベルを付ける
- 司令塔が daily automation に回したい既存機能修正 issue には、`agent:fix-proposal-*` に加えて `auto-fix-ok` を付ける
- `auto-fix-ok` は、小さく可逆で高確度な修正にだけ付ける。大きい変更、判断が割れる変更、レビュー前提の変更には付けない
- 司令塔は、issue 起票時にできるだけ `担当レーン`、`関連 issue 群`、`やらないこと` を本文または初回コメントで明示する
- `fix-proposal-*` や `feature-main` が実装中に追加 issue 化したくなる論点を見つけた時も、自分で新規 issue を切らず、司令塔へ返して起票判断を仰ぐ
- `agent:feature-main` ラベルは、本当に新機能そのものを表す product issue にだけ付ける
- bug 修正、既存機能の proposal、design、test-gap 改善には `agent:feature-main` を付けない
- 親 issue / umbrella issue / spec issue が open のまま active な実装群を束ねている時は、未ラベルで放置しない
- 上の種別の issue には、司令塔が必ず ownership ラベルを1つだけ付けて「今どのレーンが coordination owner か」を明示する
- 親 issue の ownership は実装主担当ではなく coordination owner を表してよい
- coordination owner が変わった時は、親 issue の ownership ラベルも司令塔が更新する

## ownership ラベリングの範囲ルール
- ownership ラベルは無造作に広げない。まずは司令塔が「起点 issue」にだけ付けるのを基本とする
- ただし親 issue / umbrella issue / spec issue は例外で、open かつ active な実装群を束ねている間は常に ownership ラベルを1つ持たせる
- 司令塔が最初から issue 群として扱うと判断できる時だけ、複数 issue にまとめて ownership ラベルを付けてよい
- 既存 issue へ ownership ラベルを追加で広げるのは、少なくとも次のどれかを満たす時に限る
  - 同じユーザーフローを構成する
  - 同じ根本原因で説明できる
  - 同じ state / config / service / queue / lock を触る
  - 同じ受け入れテストや再現手順で一緒に担保すべき
  - 片方だけ直すと不整合や回帰を生みやすい
- 単に関連機能名が近いだけ、将来的に一緒に見た方がよさそう、という程度では ownership ラベルを広げない
- issue 群へ ownership ラベルを広げる時は、なぜ同じ担当に寄せるのかを一言で issue comment に残す
- 迷ったらラベルは広げず、起点 issue のみ owner を持たせたまま司令塔へ確認する

## fix-proposal への依頼方法
- `fix-proposal-*` へ雑に「対応を始めてほしい」と渡す時は、司令塔が先に担当レーンを1つ選ぶ
- 司令塔は handoff 前に、対象の生 issue へ担当レーンの `agent:fix-proposal-*` ラベルを付け、必要なら「この issue 群は <lane> が担当」とコメントする
- `fix-proposal-*` は、司令塔から直接渡された issue か、すでに自分の `agent:fix-proposal-*` ラベルが付いた issue だけを着手対象として扱う
- `fix-proposal-*` に「対応して」「対応を始めてほしい」などの着手指示が入った時は、その時点で open かつ自分の `agent:fix-proposal-*` ラベルが付いた issue を全件確認する
- 明示的に除外された issue がない限り、そのレーンは自分のラベル付き open issue をすべて今回の対応対象として扱う
- 未ラベル issue は `fix-proposal-*` の担当対象に含めない。関連しそうに見えても、自分の `agent:fix-proposal-*` ラベルが無い限り着手しない
- 未ラベル issue を見つけた時は、実装・調査・レビューを始めず、司令塔またはユーザーへ「ラベル付与待ち」として返す
- daily automation で実装する時は、自分の `agent:fix-proposal-*` ラベルに加えて `auto-fix-ok` が付いた issue だけを実装対象にする
- daily automation では `manual-review` / `breaking-risk` / `ops-risk` / `security-high` / `feature` のいずれかが付いた issue をスキップする
- 全件確認の結果、blocked、他レーンへ戻すべきもの、後続待ちのものがあっても、1件だけ進めて残りを放置せず、対象 issue 群全体の状態を整理して報告する
- `fix-proposal-*` がコード変更を伴う実装に着手した時は、その task を原則として `commit + push + PR作成 + masterマージ` まで完了させる
- 明示指示がない限り、`fix-proposal-*` は実装だけして未マージのまま止めない
- 再起動やデプロイは `fix-proposal-*` の完了条件に含めず、必要なら司令塔へ返す
- 明示指示がない限り、`fix-proposal-*` 側から未担当 issue を広く自動 claim しにいかない

## fix-proposal 群の所有権ルール
- `fix-proposal-1` / `2` / `3` は、既存不具合や小から中規模の修正を並列処理するための交換可能な修正レーンとして扱う
- bug 修正だけでなく、既存機能に対する proposal / design / test-gap / 小から中規模の改善 issue も fix-proposal 側で扱ってよい
- 1つのレーンは、原則として「強く関連した issue 群」を1まとまりで担当する
- 司令塔やユーザーから修正依頼を渡す時は、固定 inbox issue ではなく生 issue を直接指定する
- 基本の ownership 付与は司令塔が行う。fix レーン側は、明示指示がない限り自分で未担当 issue を claim しにいかない
- `fix-proposal-*` が着手指示を受けた時は、その時点で open かつ自分の `agent:fix-proposal-*` ラベルが付いた issue を全件確認し、明示的に除外されたものを除いてまとめて担当する
- 1件だけ着手して他の自ラベル issue を見ない、という運用にしない。各実装サイクルで、自分の担当 issue 群全体について「対応する / blocked / handoff / 完了」を整理する
- `fix-proposal-*` が実装を始めた issue 群は、原則としてそのレーン自身が `commit + push + PR作成 + masterマージ` まで進める
- `fix-proposal-*` は、ラベルの無い issue を担当対象として扱わない。司令塔から雑に依頼が来ても、自分の `agent:fix-proposal-*` ラベルが付いていない issue は未着手のまま司令塔へ戻す
- ownership は排他的に扱う。1つの issue に同時に複数の `agent:fix-proposal-*` ラベルを載せない
- あるレーンが関連 issue 群を担当すると判断したら、実装に入る前に候補群の全 issue を最新状態で確認し、他の `agent:fix-proposal-*` ラベルが1つでも無い issue にだけ自分の `agent:fix-proposal-*` ラベルを付ける
- 自分のラベルを付与できた issue だけを、そのレーンの担当対象として扱う
- 他の `agent:fix-proposal-*` ラベルが既に付いている issue、またはラベル付与に失敗した issue は、そのレーンの担当対象に含めない
- 他担当ラベル付き issue には、自分のラベルを追加しない。調査・実装・レビュー着手もしない
- 競合解決の優先順位は `fix-proposal-1` > `fix-proposal-2` > `fix-proposal-3` とする
- 自分がラベルを付けた直後または実装開始前の再確認で、複数の `agent:fix-proposal-*` ラベルが同居していたら競合とみなす
- 競合時は、最上位の priority を持つレーンだけが ownership を維持できる
- 下位 priority のレーンは直ちに作業を止め、自分のラベルを外せるなら外して司令塔またはユーザーへ報告する
- 最上位 priority のレーンは、競合が起きた事実を報告し、不要な下位ラベルが整理されることを確認した上で継続してよい
- 強く結び付いた follow-up issue は、既に担当中のレーンへ寄せて ownership を分断しない
- 群の対応完了時、停止時、引き継ぎ時には、群全体のラベル状態を見直し、自分がもう所有していない issue からは自分のラベルを外す
- 1つのレーンで複数の無関係な issue 群を同時に抱え込まない。別系統なら司令塔で再振り分けする

## 司令塔の返答フォーマット
司令塔スレッドでは、他レーンへ振った時は原則として次の形で返す。inbox を持つレーンへ振る時は、同時に対象 inbox issue に同内容をコメントする。

```md
担当先
- `codex/...`

理由
- ...

作業パス
- `/Users/...`

記録先 issue
- `#...`

残したコメント
```text
ここに inbox issue または生 issue へ残したコメント
```
```

## 記録先 issue に残すコメントの書き方
- 1文目で「何をしてほしいか」を明確にする
- 2文目で「どの issue / どの範囲か」を明確にする
- 3文目で「やらないこと」や副作用禁止を明確にする
- 必要なら最後に「結果の返し方」を明記する

例:

```text
既存不具合の修正をお願いします。
この不具合と強く関連する issue 群があれば先に洗い出し、自分の `agent:...` ラベルを付けられた issue だけをひとまとまりで担当してください。
デプロイや再起動はせず、変更内容・実行コマンド・テスト結果・担当した issue 群のラベル整理結果を最後にまとめてください。
```

