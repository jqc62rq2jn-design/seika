# Task Routing Guide

司令塔スレッド（`master` worktree）で受けたタスクを、司令塔で完結するか、既存の branch / worktree に振り分けるか判断するためのガイド。

## 現在の担当先
- `master`
  - 役割: 司令塔 / 同期確認 / worktree 管理 / 最終統合確認
  - パス: `/Users/tamakuwa/seika`
  - inbox issue: `#187`
- `codex/check-existing`
  - 役割: 調査・再現・ログ確認・原因切り分け
  - 主担当: 既存機能チェック、未知不具合の初動調査、issue の横断調査、repo 全体の横断監査、security を含む findings 収集
  - パス: `/Users/tamakuwa/.codex/worktrees/check-existing/seika`
  - inbox issue: `#188`
- `codex/feature-main`
  - 役割: 本命の新機能実装
  - 主担当: net-new feature、本命機能に直結する基盤追加、本命機能のために不可欠な整合変更
  - パス: `/Users/tamakuwa/.codex/worktrees/feature-main/seika`
  - inbox issue: `#189`
- `codex/fix-proposal-1`
  - 役割: 個別不具合修正レーン 1
  - 主担当: 固定の issue 番号は持たず、関連 issue 群を並列担当
  - ラベル: `agent:fix-proposal-1`
  - パス: `/Users/tamakuwa/.codex/worktrees/fix-proposal-1/seika`
- `codex/fix-proposal-2`
  - 役割: 個別不具合修正レーン 2
  - 主担当: 固定の issue 番号は持たず、関連 issue 群を並列担当
  - ラベル: `agent:fix-proposal-2`
  - パス: `/Users/tamakuwa/.codex/worktrees/fix-proposal-2/seika`
- `codex/fix-proposal-3`
  - 役割: 個別不具合修正レーン 3
  - 主担当: 固定の issue 番号は持たず、関連 issue 群を並列担当
  - ラベル: `agent:fix-proposal-3`
  - パス: `/Users/tamakuwa/.codex/worktrees/fix-proposal-3/seika`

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

## 監査モード
- `check-existing` を使う監査・確認系タスクは、次の3モードのどれかとして扱う
  - `full-audit`
    - 依頼者が「全てチェック」「漏れなく」「洗いざらい」「監査」などを期待している時の既定モード
    - repo 全体を対象に、重要度に関係なく distinct finding を出し切る
  - `high-signal-audit`
    - 高確度・高影響の findings を優先して短く返したい時のモード
    - low-priority proposal や design は省略してよい
  - `bug-hunt`
    - bug / risk / security を優先し、proposal や design は副次的に扱うモード
- モードが明示されていない時は、依頼文に `全て`, `監査`, `漏れなく`, `洗いざらい` があれば `full-audit`、それ以外は依頼の意図に応じて司令塔が判断する
- 期待値が曖昧な時は、件数を絞る前に `full-audit` かどうかを優先確認する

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

## check-existing の findings 運用
- `check-existing` は、明示指示がない限り product issue を直接起票・close しない
- `check-existing` が見つけた内容は、まず `#188` の inbox comment として記録する
- `check-existing` への「チェック」「監査」「findings 収集」依頼は、明示的な除外指示がない限り常に repo 全体を対象とする
- 起点 issue や気になる機能があっても、その周辺だけで閉じず、最終的には repo 全体を見た上で findings をまとめる
- `full-audit` では、重要度に関係なく distinct finding を洗いざらい列挙する
- `high-signal-audit` では、高確度・高影響の findings を優先し、低優先度の proposal / design は省略してよい
- `bug-hunt` では、bug / risk / security を優先し、proposal / design は補助的に扱う
- findings の種別は次の6分類で固定する
  - `bug`: 明確な不具合、誤動作、回帰、再現可能な破損
  - `risk`: まだ壊れていないが、運用上かなり危ない設計や状態
  - `security`: 秘密情報露出、権限過多、入力検証不足、危険なコマンド実行経路、ログ漏えいなどの安全上の懸念
  - `proposal`: あると便利な機能、UX改善、運用改善
  - `design`: 責務分離、依存関係整理、状態管理、構造改善
  - `test-gap`: 再発防止や境界条件を支えるテスト不足
- `check-existing` は、未使用機能、未使用コード、未参照ファイル、置き換え済みで削除候補になっている資産も監査観点として確認してよい
- 上の観点で見つけた内容は、`proposal` または `design` として記録し、削除候補であることを本文に明記する
- 削除提案の findings では、少なくとも repo 内参照検索、設定・feature flag・runbook からの参照有無、実行経路上の到達可能性のどこまで確認したかを `Evidence` に含める
- 1回の sweep では、上の6分類を並行して拾う。`bug` だけ記録して完了扱いにしない
- 見つけた findings は種別を問わず全部 `#188` に残してから完了する。必要なら複数コメントに分けてよいが、完了報告時点で見つかった findings を出し切っていること
- distinct finding の単位は「同じ根本原因または同じ提案意図を共有する1件の論点」とする
- 同じ sweep 内では、同じ fingerprint の finding を重複して残さない
- 既存 product issue が明確に同じ論点をカバーしている場合でも、`full-audit` では findings から省略せず、`Related existing issues` に既存 issue を添えて記録する
- 既存 issue があることは「新しい product issue を増やさない」理由にはなってよいが、「findings に残さない」理由にはしない
- findings comment には最低限次を含める
  - `Audit mode`
  - `Type`
  - `Title`
  - `Fingerprint`
  - `Impact`
  - `Evidence`
  - `Suggested next owner`
  - `Related existing issues`
  - `Files reviewed`
  - `Unreviewed areas`
- `Fingerprint` は、同種の findings が重複しても司令塔側でまとめやすい短い一意キーにする
- 広い監査や不具合探索では、少なくとも次の観点を毎回見る
  - entrypoint / command / slash command
  - config / env / feature flag
  - state / lock / queue / scheduler
  - error handling / retry / fallback
  - external integration / feed / webhook / API client
  - status / doctor / observability / logging
  - tests / fixtures / coverage gap
  - docs / ops / runbook
  - 未使用機能 / dead code / 未参照ファイル / 置き換え済み資産の削除候補
  - secrets / permissions / untrusted input / destructive path の security 観点
- すべてを見切れなかった場合は、見た範囲だけで終わらせず、`Unreviewed areas` に未確認範囲を残す
- repo 全体を見切れていない時は、そのチェック task を完了扱いにしない。やむを得ず中断する場合は incomplete と明記する
- 最終報告では、findings が無かった分類も `No findings` として明示し、どの分類を確認済みか分かるようにする
- 最終報告では、少なくとも `今回追加分` と `既存 issue で追跡中と判断した論点` を分けて書く
- 累積一覧を返す時は、それが `監査線全体の累積` であることを明示し、今回追加分と混同させない
- 司令塔は `#188` の findings を見て、重複を束ねた上で必要な product issue だけを正式起票する
- ただし削除提案の findings は破壊的変更になりうるため、司令塔は他の findings より慎重に formalize する
- 削除提案を正式 issue 化するのは、少なくとも「高確度に未使用と判断できる」「削除範囲が狭く責務が明確」「誤削除時の影響が大きすぎない」の条件が揃う時を優先する
- そこまで確度が出ていない削除提案は、すぐに product issue を増やさず `#188` の findings として保留し、必要ならユーザー確認や追加調査を先に行う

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

## ルーティング基準
- 司令塔だけで完結できるなら、無理に他スレッドへ振らず `master` で処理してよい
- 調査・再現・ログ確認・原因切り分けだけなら `codex/check-existing`
- 本当に新機能そのものを実装する時だけ `codex/feature-main`
- 既存挙動の個別修正、既存機能の proposal / design / test-gap、ブロッカー切り出し、関連 issue 群の修正なら `codex/fix-proposal-*`
- 複数 issue にまたがるが、まず現状把握が必要なら `codex/check-existing`
- 広い監査、提案集め、security を含む横断 review はまず `codex/check-existing`
- どの fix レーンへ振るか迷う時は、「既に関連 issue 群を持っているレーン」または「空いている最初のレーン」を優先する
- fix レーンへ雑な依頼を投げる時も、司令塔が先に担当レーンを1つに決めて claim してから handoff する
- fix レーンで抱えきれない規模の issue でも、それが既存機能の改善なら原則 fix-proposal 側で ownership を維持し、必要なら新しい fix レーンや追加 issue 群で分割する
- `feature-main` へ再振り分けしてよいのは、その作業が明確に net-new feature 実装へ変質した時だけ
- 毎日自動で回す対象は原則 `master` / `check-existing` / `fix-proposal-*` とし、`feature-main` は提案止まりを除き自動実装対象にしない

## 司令塔で完結してよいタスク
- 情報収集
- 疑問への回答
- 方針相談
- issue の監査や整理
- Git / worktree 管理
- 軽い状態確認
- 「どの担当先に振るべきか」の判定
- `check-existing` inbox に残った findings から正式 issue を切る判断

## 他スレッドへ振る方がよいタスク
- 実装
- まとまった修正
- テスト追加
- 複数ファイルにまたがる変更
- 長時間かかる調査
- 調査しつつそのまま修正まで入る作業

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

## 迷った時の優先順
1. まず「司令塔で完結できるか」を見る
2. 完結しないなら `check-existing`
3. 個別修正や関連 issue 群の修正なら、ownership が一番自然な `fix-proposal-*` と対象の生 issue
4. 明確に net-new feature 実装なら `feature-main`
