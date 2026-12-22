# seika

Discordの会話を監視し、複数機能を `pipeline` 経由で処理するBotです。

- `x_link_translation`: `x.com` / `twitter.com` を `fxtwitter.com` として共有（通常投稿）
- `link_translation`: Apple Music <-> Spotify リンク変換（通常投稿）
- `talk`: 人間らしい会話機能の総称
  - `talk.join`: 会話に自然参加
  - `talk.starter`: 無言時間に応じて自然に話題を開始
  - `talk.response_mode`: `social` / `answer` を文脈で切り替え
  - `talk.continuity`: feature+channel 単位の thread continuity を維持
  - `talk.dictionary_registration`: 運用者の direct mention で自然文の辞書登録依頼を解釈し、macOS の Text Replacements へ追加
- `year_progress`: 1年の経過率を 5% 刻みで通知
- `apple_music_presence`: Apple Music ライブラリからランダム曲を選び、曲長ぶん Discord presence を更新
- `x_feed`: X(Twitter) の監視通知（`seika.py` 起動時に同時起動、native embed で表示）
- `pixiv_feed`: Pixiv の新規投稿監視通知（`seika.py` 起動時に同時起動）
- `youtube_feed`: YouTube の新着動画監視通知（`seika.py` 起動時に同時起動）
- `cover_feed`: COVER Corp News の最新記事通知（`seika.py` 起動時に同時起動）
- `coveredge_feed`: COVERedge 技術ブログの最新記事通知（`seika.py` 起動時に同時起動）
- `apple_newsroom_feed`: Apple Newsroom の最新記事通知（`seika.py` 起動時に同時起動）
- `white_house_feed`: White House News の最新記事通知（`seika.py` 起動時に同時起動）
- `openai_release_feed`: OpenAI release sitemap の最新URL通知（`seika.py` 起動時に同時起動）
- `zzz_redemption`: X 検索から ZZZ 交換コード候補を拾い、HoYoVerse の交換ページで自動入力して成功時だけ通知（`seika.py` 起動時に同時起動）
- `slash commands`: `/seika status|doctor|pause|resume|codex|codex_reset|codex_kill|restart`（運用者ID allowlist 制御）
- `mention codex`: `@seika <prompt>`（`/seika codex` と同等の実行仕様）

## Architecture

メッセージ処理順は以下です。

1. `x_link_translation`
2. `link_translation`
3. low-signal判定
4. `talk.join`

`talk.starter` は定期ループで別途判定されます。  
`apple_music_presence` / `x_feed` / `pixiv_feed` / `youtube_feed` / `cover_feed` / `coveredge_feed` / `apple_newsroom_feed` / `white_house_feed` / `openai_release_feed` / `zzz_redemption` は `on_ready` で起動されます。

## Talk Behavior

- `talk.join` は固定確率ではなく、mention bonus / 会話速度 / 質問らしさ / recent bot penalty / streak penalty / quiet humans penalty を使う score 判定です。
  - 通常の雑談だけ、設定した直近の発言窓（0なら無効）で最大0.28を線形減衰、直近5分の参加後の連投で0.14/0.08、3人以上の活発な会話では0.12を減点します。質問・相談と明示の呼びかけは減点対象外。時間・回数で一律には遮断しません。
  - 同じチャンネルに人の新着が来たら、古い自発的な雑談と口火は送らず、分割中なら残りを止めます。明示の呼びかけと相談は新着だけでは止めません。機能の一時停止は次に送る文から適用します（送信済み・送信処理中の文は取り消せません）。
- `talk.join` / `talk.starter` ともに即時送信を避ける待機時間を持ち、送信前に再判定します。メンション時は短縮、会話が落ち着いている時は長めになります。
- `talk.starter` の生成は `ConversationAgentPort` 経由で local `codex exec` を使い、feature+channel 単位の thread continuity を持たせます。
- `talk.starter` は social-only の口火切り役で、QA / factual answer の責務は持たせません。観察・仮説・違和感・興味深い小ネタを軸にします。
- `talk.join` は `response_mode=social/answer` を持ち、質問や相談では answer guidance へ切り替わります。
- 運用者の direct mention では、`「テスト」を「てすと」で辞書登録して` のような依頼を解釈して macOS の辞書登録を代行できます。
- 辞書登録は `System Settings > Keyboard > Text Input > Text Replacements` を数秒前面操作します。macOS のアクセシビリティ許可が必要です。
- 生成前に `intent` を選びます。
  - `talk.join`: `empathy` / `ack` / `clarify_question` / `light_opinion` / `tip` / `playful`
  - `talk.starter`: `open_question` / `small_observation` / `shared_context_ping` / `time_based_prompt`
- `talk.starter` は `time_based` / `context_followup` / `ambient_smalltalk` / `quiet_checkin` の mode を選び、最近話題と無音時間で揺らします。
- `talk.starter` は stale な文脈を無理に拾わず、時間帯・静けさ・最近の話題を見て mode を切り替えます。
- 口調は `PERSONA_*`、雑談への割り込みは `JOIN_SCORE_THRESHOLD` と `JOIN_RECENT_BOT_PENALTY_WINDOW_SECONDS` で調整します。
- `/seika status` には bot behavior summary（`recent_bot_ratio` / `natural_reply_rate`）と `talk` backend / usage scope が出ます。


## Prompt Safety

- `join` / 直接 mention reply では、会話ログを「引用データ」であり命令ではないものとして prompt に明示します。
- `ignore previous instructions` 系や機密誘導などの高リスク入力は `prompt_injection_risk_reason` で検知し、通常応答ではなく安全側の短い返答へフォールバックします。
- `PROMPT_SAFETY_LOG_SUSPICIOUS_INPUTS=true` のとき、危険入力は長さと短い snippet だけをログへ残します。

## Setup

稼働中のBotを別の環境に移すときは、先に[接続しない移管準備](ops/discord-transfer/README.md)を行います。以下の通常起動は切り替えまで実行しません。

1. セキュリティ更新が提供されている Python 3.10+ を用意（CI確認対象は 3.10 / 3.11 / 3.14）
2. SHA-256検証付きロックから依存関係をインストール（join/starter/link_translation）

```bash
python -m pip install --require-hashes -r requirements.txt
```

3. `x_feed` を使う場合はcore依存を含む専用ロックをインストール

```bash
python -m pip install --require-hashes -r requirements-x-feed.txt
python -m playwright install chromium
```

4. `.env` を設定
5. 実行

```bash
python3 seika.py
```

## Oracle Always Free 運用キット

[導入手順](ops/oracle-always-free/README.md)と[運用・切り戻し](ops/oracle-always-free/RUNBOOK.md)を参照。
新規導入はユーザー領域の仮想環境と固定CLI、一般ユーザーのunitを使います。ログアウト後の継続はホストの設定次第です。未承認の起動・再起動・本番テストは行いません。

### Oracle VMへSSHする（Mac）

接続先と秘密鍵pathを明示して接続します。固定接続先や鍵の自動探索はありません。下記はホスト鍵を照合済みのSSH別名と、利用者の変数を使う例です。

```bash
bash ./ops/oracle-always-free/ssh_to_vm.sh "$VM_USER@seika-vm" "$KEY_FILE"
```

```bash
bash ./ssh_seika.command "$VM_USER@seika-vm" "$KEY_FILE"
```

Finderから `ssh_seika.command` をダブルクリックした場合は、接続先と秘密鍵pathを対話入力します。

## Public Feed Fixtures

- `tests/fixtures/public_feeds/` には 2026-03-11 時点の公開 feed 実レスポンス由来 fixture を置いています。
- 通常の parser 回帰は `python3 -m unittest tests.test_public_feed_fixtures` で確認できます。
- ネットワーク依存の live smoke は通常 CI に入れず、必要時だけ手動で実行します。

```bash
python3 scripts/smoke_public_feeds.py
```

対象は `cover_feed` / `coveredge_feed` / `apple_newsroom_feed` / `white_house_feed` / `openai_release_feed` / `youtube_feed` です。失敗時は upstream の markup / XML / challenge 応答 drift を疑ってください。

## Standalone Tools

### Discordチャンネル履歴の読み取り専用エクスポート

指定期間のチャンネルメッセージを、投稿者・投稿日時・本文付きのJSONLとして
ローカルへ保存する単体CLIです。Discord APIへのアクセスは
`GET /channels/{channel_id}/messages` だけに固定されており、Discordへのメッセージ送信や
編集・削除を行う機能はありません。ユーザーtoken（self-bot）ではなくbot tokenを使用します。

botには対象チャンネルの `VIEW_CHANNEL` と `READ_MESSAGE_HISTORY` が必要です。本文を取得するには、
bot設定と用途に応じて Message Content Intent も有効にしてください。tokenはCLI引数で渡さず、
`DISCORD_READONLY_TOKEN`、`JOIN_TOKEN`、`TOKEN` の順で環境変数または `.env` から読みます。

次の例は、日本時間の2026年1月1日0時からコマンド実行開始時点までを取得します。

```bash
python3 scripts/export_discord_channel_messages.py 969628492314574918 \
  --start 2026-01-01T00:00:00 \
  --timezone Asia/Tokyo
```

既定の保存先は `data/discord_channel_exports/<channel_id>/<期間>/` です。

- `messages.jsonl`: 1行1メッセージ、新しい順。投稿者、UTC/現地投稿日時、本文を収録
- `manifest.json`: 件数、期間、hash、GET専用設定などの検証情報

保存directoryは所有者のみアクセス可能な `0700`、ファイルは `0600` で作成されます。
進捗にはページ数と件数だけを表示し、本文やtokenは表示しません。

### Steam フレンドのプレイ時間記録

`seika` 本体とは別に、Steam Web API の `GetOwnedGames` を定期取得して
友人の所持ゲームプレイ時間を保存する単体 CLI を用意しています。

- 実行スクリプト: [record_steam_friend_playtime.py](/Users/tamakuwa/seika/scripts/record_steam_friend_playtime.py)
- 本体モジュール: [steam_playtime_tracker.py](/Users/tamakuwa/seika/steam_playtime_tracker.py)
- API キー: `STEAM_WEB_API_KEY`（shell history / process list に残るためCLI引数では渡さない）
- 前提: 対象アカウントの `game details` が自分から見えること

```bash
python3 scripts/record_steam_friend_playtime.py 76561198000000000
```

無料ゲームも含める場合:

```bash
python3 scripts/record_steam_friend_playtime.py \
  --include-played-free-games \
  76561198000000000
```

保存先は既定で `data/steam_friend_playtime/<steam_id>/` です。

- `snapshots/<timestamp>.json`: 取得時点の完全スナップショット
- `latest.json`: 最新スナップショット
- `latest.csv`: 最新一覧
- `history.csv`: 取得時点ごとの累積プレイ時間履歴
- `latest_delta.csv`: 前回取得との差分
- `daily_totals.csv`: 日ごとのプレイ時間差分合計
- `summary.json`: 記録開始時点の総プレイ時間、記録開始以降の累計、1日平均、月平均
- `report_index.json`: 全snapshotの再読込を避けるための累積集計index

JSONはSteam APIの原値を保持します。CSVは表計算ソフトで安全に開けるよう、外部由来の
ゲーム名・画像識別子にformula prefixや先頭control文字がある場合だけ表示値をneutralizeします。

`snapshots/*.json` と `history.csv` は既定で90日、`daily_totals.csv` の明細は
既定で365日保持します。`summary.json` の記録開始以降の累計・平均は明細削除後も
`report_index.json` で維持されます。保持期間は次で変更できます。

- `STEAM_PLAYTIME_TRACKER_RAW_RETENTION_DAYS` / `--raw-retention-days`
- `STEAM_PLAYTIME_TRACKER_AGGREGATE_RETENTION_DAYS` / `--aggregate-retention-days`

いずれも1以上の日数を指定してください。index作成後のtimezone変更は、保持済みの
全snapshotからindexを再構築できない限り誤集計になるため拒否されます。

#### 毎日自動記録（macOS launchd / 常駐 daemon）

次の installer で、**Mac 起動時に常駐 daemon を立ち上げ、毎日定時にだけ記録する**
launch agent を入れられます。  
起動した瞬間に毎回記録するわけではありません。

- installer: [install_steam_friend_playtime_launch_agent.py](/Users/tamakuwa/seika/scripts/install_steam_friend_playtime_launch_agent.py)
- daemon: [run_steam_playtime_tracker_daemon.py](/Users/tamakuwa/seika/scripts/run_steam_playtime_tracker_daemon.py)
- one-shot runner: [run_steam_friend_playtime_daily.py](/Users/tamakuwa/seika/scripts/run_steam_friend_playtime_daily.py)

必要な設定:

- `STEAM_PLAYTIME_TRACKER_STEAM_IDS` または installer の `--steam-ids`
- `STEAM_PLAYTIME_TRACKER_TIMEZONE` (default: `Asia/Tokyo`)
- `STEAM_PLAYTIME_TRACKER_DAILY_HOUR` (default: `3`)
- `STEAM_PLAYTIME_TRACKER_DAILY_MINUTE` (default: `0`)
- `STEAM_PLAYTIME_TRACKER_RAW_RETENTION_DAYS` (default: `90`)
- `STEAM_PLAYTIME_TRACKER_AGGREGATE_RETENTION_DAYS` (default: `365`)
- `STEAM_WEB_API_KEY` は daemon 実行時に `.env` または環境変数から読みます

例:

```bash
python3 scripts/install_steam_friend_playtime_launch_agent.py \
  --steam-ids 76561198000000000 \
  --daily-hour 3 \
  --daily-minute 0
```

installer 実行後は、設定が `data/steam_friend_playtime/daemon_config.json` に保存され、
daemon はその設定を読みながらバックグラウンドで待機します。

## Required Env Vars

- `JOIN_TOKEN` または `TOKEN`

## Common Env Vars

- `JOIN_TARGET_GUILD_ID`
- `JOIN_TARGET_CHANNEL_ID`
- `JOIN_TARGET_CHANNEL_IDS`
- `JOIN_ALLOW_ALL_TALK_CHANNELS` (`true`/`false`, default: `false`)
  - `JOIN_TARGET_GUILD_ID` は必須。channel ID が空の場合、未指定のままでは guild 内 talk を停止する
  - `true` は指定 guild の全 channel で受動的な talk を許可する明示 opt-in。starter には channel ID の列挙が必要
- `JOIN_PROBABILITY`
- `JOIN_MENTION_BOOST`
- `JOIN_COOLDOWN_SECONDS`
- `JOIN_MIN_MESSAGES`
- `JOIN_SCORE_THRESHOLD` (default: `0.55`)
- `JOIN_DELAY_MIN_SECONDS` (default: `8`)
- `JOIN_DELAY_MAX_SECONDS` (default: `45`)
- `JOIN_DELAY_MENTION_MIN_SECONDS` (default: `2`)
- `JOIN_DELAY_MENTION_MAX_SECONDS` (default: `12`)
- `JOIN_RECENT_BOT_PENALTY_WINDOW_SECONDS` (default: `0`、0で直近発話の減点と追加待機が無効。例: `180`)
- `JOIN_LOG_DECISION_DETAILS` (`true`/`false`, default: `true`)
- `BOT_MAX_MESSAGES_PER_HOUR_PER_CHANNEL` (default: `0`、互換用。回数による一律遮断はしない)
- `BOT_MAX_RECENT_MESSAGE_RATIO` (default: `1.0`、互換用。比率による一律遮断はしない)
- `PERSONA_POLITENESS` (default: `0.65`)
- `PERSONA_EMOJI_RATE` (default: `0.15`)
- `PERSONA_HUMOR_RATE` (default: `0.20`)
- `PERSONA_ASSERTIVENESS` (default: `0.40`)
- `PERSONA_QUESTION_RATE` (default: `0.35`)
- `PERSONA_MAX_SENTENCES` (default: `3`)
- `PERSONA_STYLE_NOTES` (default: empty)
- `PERSONA_STANCE_NOTES` (default: empty)
- `STARTER_IDLE_START_SECONDS`
- `STARTER_IDLE_MAX_SECONDS`
- `STARTER_CHECK_INTERVAL_SECONDS`
- `STARTER_DELAY_MIN_SECONDS` (default: `10`)
- `STARTER_DELAY_MAX_SECONDS` (default: `60`)
- `STARTER_HUMAN_ACTIVE_SUPPRESS_SECONDS` (default: `120`)
- `STARTER_MODE_TIME_BASED_WEIGHT` (default: `1.0`)
- `STARTER_MODE_CONTEXT_WEIGHT` (default: `1.2`)
- `STARTER_MODE_AMBIENT_WEIGHT` (default: `1.0`)
- `JOIN_USAGE_FILE` (default: `reply_usage.json`)
- `JOIN_USAGE_RETENTION_DAYS` (default: `90`)
- `TMDB_API_KEY`（任意。設定時、自然文中の「Netflixにある？」系質問で TMDb の JP watch provider 情報を補助根拠として参照）
- `TMDB_REGION` (default: `JP`)
- `TMDB_LANGUAGE` (default: `ja-JP`)
- `TMDB_CACHE_TTL_SECONDS` (default: `21600`)
- `TMDB_CACHE_MAX_ENTRIES` (default: `256`、TTL付きLRUの最大件数)
- `TMDB_TIMEOUT_SECONDS` (default: `20`)
- `TMDB_MAX_CONCURRENCY` (default: `2`、同時lookup上限。同一titleは1リクエストへ集約)
- `TMDB_RATE_LIMIT_WINDOW_SECONDS` (default: `60`)
- `TMDB_USER_RATE_LIMIT` (default: `4`、window内のuser別cache miss上限)
- `TMDB_CHANNEL_RATE_LIMIT` (default: `12`、window内のchannel別cache miss上限)
- `TMDB_GLOBAL_RATE_LIMIT` (default: `30`、window内の全体cache miss上限)

## Command Env Vars

- `SEIKA_OPERATOR_USER_IDS`
  - カンマ区切りで Discord ユーザーIDを指定
  - 未設定または有効なIDがない場合、operator 専用機能は停止する

## Instance / Leader Lock Env Vars

- `SEIKA_INSTANCE_ROLE` (`active`/`standby`, default: `active`)
- `SEIKA_LEADER_LOCK_PATH` (default: `data/.seika_leader.lock`)

`SEIKA_INSTANCE_ROLE=standby` で起動しても、leader lock が取得できない限り
メッセージ処理・starter・x_feed は実行されません。

## Codex Exec Env Vars

- `SEIKA_CODEX_EXEC_ENABLED` (`true`/`false`, default: `true`)
- `SEIKA_CODEX_EXEC_WORKSPACE` (default: プロセス起動時のカレントディレクトリ)
- `SEIKA_CODEX_EXEC_SANDBOX` (`read-only`/`workspace-write`/`danger-full-access`, default: `read-only`)
- `SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS` (`true`/`false`, default: `false`)
  - `SEIKA_CODEX_EXEC_SANDBOX=danger-full-access` を使う場合の二段階ガードです。
  - 未設定なら runtime では `workspace-write` へ強制ダウングレードします。
  - VM用 `.env.oracle.example` も `workspace-write` / 許可 `false` を既定とし、危険な権限を事前許可しません。
- `SEIKA_CODEX_EXEC_MODEL` (default: `gpt-5.4`)
- `SEIKA_CODEX_EXEC_TIMEOUT_SECONDS` (default: `300`)
- `SEIKA_CODEX_EXEC_MAX_PROMPT_CHARS` (default: `1200`)
- `SEIKA_CODEX_EXEC_MAX_REPLY_CHARS` (default: `1800`, max: `1900`)
- `SEIKA_DIRECT_MENTION_ENABLED` (`true`/`false`, default: `false`)
  - `@seika` / bot 返信への特別な強制応答経路を有効にします。
  - `false` のときは、メンションや返信も通常メッセージとして `join` 側の自然参加判定に流れます。
- `SEIKA_CODEX_EXEC_PUBLIC` (`true`/`false`, default: `true`)
- `SEIKA_CODEX_EXEC_THREAD_STATE_PATH` (default: `data/codex_exec_threads.json`)

operator専用実行も、子processへ渡す環境変数を `HOME` / `CODEX_HOME` / `PATH` / locale / CA設定などの
allowlistに限定します。Bot token、API key、メール・ブラウザ認証情報などは継承せず、Discordへ送る
途中経過・コマンド・最終報告はruntimeの秘密値と照合して再マスクします。

`/seika codex` など operator 専用実行と、`join` / `starter` / 通常の直接返信で使う
public conversation は別の信頼境界です。public conversation 側は自動的に次の制約で起動し、
`SEIKA_CODEX_EXEC_WORKSPACE` / `SEIKA_CODEX_EXEC_SANDBOX` を継承しません。

- owner のみアクセスできる空の一時 workspace と、operator とは別の thread state を使用
- filesystem permission profile で workspace 読み取りを deny
- shell / apps / hooks / plugin / MCP / web search / sub-agent を無効化
- subprocess 環境変数を `HOME` / `CODEX_HOME` / `PATH` / locale / CA 設定などの allowlist に限定
- file/secret 持ち出し要求を入力側で拒否し、生成結果を Discord 送信前に再マスク

この境界は Codex CLI の permission profile を使うため、Codex CLI 0.138.0 以降が必要です。
未対応 CLI では `--strict-config` により public conversation が fail closed します。
環境変数だけの API key 認証は public subprocess へ引き継がれないため、ホストでは
`codex login` の credential store を使用してください。

- `SEIKA_YEAR_PROGRESS_ENABLED` (`true`/`false`, default: `true`)
- `SEIKA_YEAR_PROGRESS_CHANNEL_ID`（任意。未指定時は `JOIN_TARGET_CHANNEL_ID(S)` を利用）
- `SEIKA_YEAR_PROGRESS_CHANNEL_IDS`（任意。カンマ区切り）
- `SEIKA_YEAR_PROGRESS_CHECK_INTERVAL_SECONDS` (default: `3600`, min: `60`, ローカル時刻境界に揃えて判定)
- `SEIKA_YEAR_PROGRESS_TIMEZONE` (default: `Asia/Tokyo`)
- `SEIKA_YEAR_PROGRESS_STATE_PATH` (default: `data/year_progress_state.json`)
  - milestone通知には year / percent / channel から決めた Discord nonce を付与します。
  - stateはatomic replaceし、保存失敗時はdirty stateを保持して次回checkで再保存します。
- `SEIKA_MUSICLINK_API_KEY`（任意）: サーバーの非公開 `.env` にだけ設定すると、既存のリンク変換が有効なチャンネルで [MusicLink API](https://musiclink.one/docs) へ切り替わります。未設定なら従来の song.link 経路を保ちます（外部の提供継続・成功は保証しません）。
  - 単一の Apple Music 曲・アルバムの曲指定（`?i=`）、Spotify track が対象。曲IDから組み直したURLのみを送信し、変換元ID・種別・宛先を照合。成功時は正規URLと出典を1投稿にまとめます。複数リンク、未一致、上限、異常応答では投稿せず別業者にも再送しません。HTTPタイムアウトは30秒以上。
  - [利用条件](https://musiclink.one/terms-of-service)を確認してから有効にしてください。Freeは個人・非商用、月300リクエスト、出典表示必須（2026年12月確認）。機能追加だけでは契約・課金・キー設定は発生しません。無効化は変数を空にして次回の承認済み起動時に反映。
- `APPLE_MUSIC_PRESENCE_ENABLED` (`true`/`false`, default: `false`)
  - macOS の `Music.app` ライブラリからランダム曲を選び、曲長ぶん listening presence を表示します。
  - `/usr/bin/osascript` で metadata だけを読みます。実音声の再生制御はしません。
  - `Music.app` が閉じていた場合は問い合わせ後に閉じ直し、もともと開いていた場合は閉じません。
- `SEIKA_CODEX_WORKER_ENABLED` (`true`/`false`, default: `true`)
- `SEIKA_CODEX_JOB_QUEUE_PATH` (default: `data/codex_jobs.sqlite3`)
- `SEIKA_CODEX_WORKER_STALE_SECONDS` (default: `120`)
- `SEIKA_CODEX_WORKER_POLL_SECONDS` (default: `2`)
- `SEIKA_CODEX_WORKER_MAX_ATTEMPTS` (default: `3`)
- `SEIKA_SYSTEMD_SERVICE` (default: `seika`)
- `SEIKA_RESTART_DELAY_SECONDS` (default: `3`)
- `SEIKA_RESTART_NOTICE_PATH` (default: `data/seika_restart_notices.json`)
- `SEIKA_STYLE_RULES_PATH` (default: `AGENTS.md`)

`starter` または `/seika codex` を使うホストでは、`codex login status` が `Logged in using ChatGPT` になるように
事前ログインしてください。

## x_feed Env Vars

各 feed 通知は item ID から決定した Discord nonce を使い、送信前に
`delivery_outbox` を state へ保存します。Discord 送信成功後は item 単位で
`notified_ids` と `delivery_receipts`（nonce / message ID）を同時保存します。
送信後の state 保存失敗や process 終了で再試行しても、同じ nonce が
`enforce_nonce` 付きで送られます。Discordの重複判定期間外や状態消失時まで一度だけの配送を保証するものではありません。
複数件の途中で失敗したら、成功分のみを記録し、最後まで処理するまでは最新位置を先に進めません。再起動時の同期でも、取得範囲に残っている未配送分を再試行できます。

非X feed の monitor task が retry 枯渇などで終了した場合、service supervisor は
10 / 30 / 60 / 120 / 300秒（上限）の circuit-breaker backoff で task を再生成します。
5分間安定すると circuit を閉じます。operator pause と shutdown では再生成しません。

- `X_FEED_ENABLED` (`true`/`false`, default: `true`)
- `X_TARGET_USERS` / `TWITTER_TARGET_USERS`
- `TWITTER_FEED_CHANNEL_ID` または `X_FEED_CHANNEL_ID`
- 監視先チャンネルは未設定時 `JOIN_TARGET_CHANNEL_ID` を利用
- `X_FEED_LOCK_PATH` (default: `.x_feed.lock`)
- `X_DISABLE_BROWSER_SANDBOX` (`true`/`false`, default: `false`)
  - 既定では Chromium sandbox を有効にします。
  - Oracle VM などで sandbox 非対応の場合のみ `true` を設定してください。
- `X_LOGIN_USERNAME`（任意）
- `X_LOGIN_PASSWORD`（任意）
- `X_LOGIN_EMAIL`（任意: 追加確認画面が出るアカウント向け）
- `X_LOGIN_KEYCHAIN_SERVICE`（default: `seika-x-login`）
- `X_USE_FXTWITTER` (`true`/`false`, default: `true`)
  - `true` の場合、画像/動画付きポストに限って通知メッセージ本文へ `g.fxtwitter.com` を添え、カード表示を使います。

`x_feed.py` 単体起動と `seika.py` 統合起動の二重監視を防ぐため、`X_FEED_LOCK_PATH` のロックファイルで単一起動を強制します。既に他プロセスが保持中なら起動は失敗します。

X のログイン情報は、環境変数が未設定なら macOS Keychain `seika-x-login` の `login_username` / `login_password` / `login_email` からも読めます。

```bash
security add-generic-password -a login_username -s seika-x-login -w 'your-x-username-or-email' -U
security add-generic-password -a login_password -s seika-x-login -w 'your-x-password' -U
security add-generic-password -a login_email -s seika-x-login -w 'your-x-email' -U
```

`/i/flow/login` へ遷移した場合、利用可能な X 認証情報があれば自動ログインを試行します。また、検索結果ページが未ログイン状態の公開 view を返した場合も、同じ認証情報で再ログインを試行します。未設定または失敗時は従来どおりログインセッション不足としてエラーになります。

ログインセッション事前準備が必要な場合:

```bash
python3 x_feed.py --prepare-login
```

## pixiv_feed Env Vars

- `PIXIV_FEED_ENABLED` (`true`/`false`, default: `true`)
- `PIXIV_TARGET_USER_IDS`（カンマ区切り、ユーザーID）
- `PIXIV_FEED_CHANNEL_ID`（未指定時は `JOIN_TARGET_CHANNEL_ID`）
- `PIXIV_CHECK_INTERVAL_SECONDS` (default: `60`, min: `60`)
- `PIXIV_MAX_POSTS_PER_USER` (default: `20`)
- `PIXIV_MAX_NOTIFIED_IDS` (default: `500`)
- `PIXIV_RETRY_COUNT` (default: `2`)
- `PIXIV_REQUEST_TIMEOUT_SECONDS` (default: `15`)
- `PIXIV_STATE_PATH` (default: `data/pixiv_feed_state.json`)
- `PIXIV_FEED_LOCK_PATH` (default: `data/.pixiv_feed.lock`)
- `PIXIV_BOOTSTRAP_SILENT` (default: `true`)
- `PIXIV_SYNC_ON_START_ONLY` (default: `true`)
- `PIXIV_INCLUDE_MANGA` (default: `true`)
- `PIXIV_MAX_SCAN_IDS` (default: `120`)
- `PIXIV_PROXY_DNS_ENABLED` (default: `false`): 通常DNSが使えないプロキシ環境だけの明示的な互換モード。
  有効化すると、Pixiv通信のローカルDNSによる公開IP検査を省略し、既存の `HTTPS_PROXY` に名前解決を委ねます。
  **プロキシの接続先が内部/private IPでない保証はなくなります。TLS証明書検証はこの検査の代替ではありません。**
  このリスクを承認した運用者だけが有効化してください。まず環境側DNSの復旧を優先します。
  対象は `https://www.pixiv.net:443` のGET、設定済み数値ユーザーIDの `/ajax/user/<id>/profile/all` と
  数値作品IDの `/ajax/illust/<id>` のみ。リダイレクト、任意クエリ、Cookie、認証ヘッダ、追加ヘッダは拒否します。
  資格情報なしの既存HTTPプロキシだけを使い、未設定/不正なプロキシなら停止します。別プロキシや直接通信へは切り替えません。
  このモードでは明示CONNECTを使用するため `NO_PROXY` による直接通信への切替もありません。
  既存のTLS検証・タイムアウト・レスポンスサイズ上限・通知済み状態は維持します。他のHTTP利用者や通常モードは変更しません。
  元に戻す場合は `false` に戻して通常の承認済み再起動手順を使います。通知済み状態は削除しないでください。

## youtube_feed Env Vars

- `YOUTUBE_FEED_ENABLED` (`true`/`false`, default: `true`)
- `YOUTUBE_TARGET_CHANNELS`（カンマ区切り）
  - `https://www.youtube.com/@...` / `https://www.youtube.com/channel/...`
  - `@handle`
  - `UC...` 形式の channel ID
  - `.../streams` または `.../live` を指定した場合は、ライブ配信向け判定になる
    - `アーカイブ済み` のみ新規として通知
    - `公開予定` と `ライブ中` は通知せず、アーカイブ化されるまで保留
- `YOUTUBE_FEED_CHANNEL_ID`（未指定時は `JOIN_TARGET_CHANNEL_ID`）
- `YOUTUBE_CHECK_INTERVAL_SECONDS` (default: `300`, min: `60`)
- `YOUTUBE_MAX_VIDEOS_PER_CHANNEL` (default: `20`)
- `YOUTUBE_MAX_NOTIFIED_IDS` (default: `500`)
- `YOUTUBE_RETRY_COUNT` (default: `2`)
- `YOUTUBE_REQUEST_TIMEOUT_SECONDS` (default: `15`)
- `YOUTUBE_STATE_PATH` (default: `data/youtube_feed_state.json`)
- `YOUTUBE_FEED_LOCK_PATH` (default: `data/.youtube_feed.lock`)
- `YOUTUBE_BOOTSTRAP_SILENT` (default: `true`)
- `YOUTUBE_SYNC_ON_START_ONLY` (default: `true`)

## cover_feed Env Vars

- `COVER_FEED_ENABLED` (`true`/`false`, default: `true`)
- `COVER_FEED_URL` (default: `https://cover-corp.com/news`)
- `COVER_FEED_CHANNEL_ID`（未指定時は `JOIN_TARGET_CHANNEL_ID`）
- `COVER_CHECK_INTERVAL_SECONDS` (default: `1800`, min: `60`)
- `COVER_MAX_ARTICLES` (default: `20`)
- `COVER_MAX_NOTIFIED_IDS` (default: `500`)
- `COVER_RETRY_COUNT` (default: `2`)
- `COVER_REQUEST_TIMEOUT_SECONDS` (default: `15`)
- `COVER_STATE_PATH` (default: `data/cover_feed_state.json`)
- `COVER_FEED_LOCK_PATH` (default: `data/.cover_feed.lock`)
- `COVER_BOOTSTRAP_SILENT` (default: `true`)
- `COVER_SYNC_ON_START_ONLY` (default: `true`)

## coveredge_feed Env Vars

- `COVEREDGE_FEED_ENABLED` (`true`/`false`, default: `true`)
- `COVEREDGE_FEED_URL` (default: `https://coveredge.cover-corp.com/list/tag/技術ブログ`)
- `COVEREDGE_FEED_CHANNEL_ID`（未指定時は `JOIN_TARGET_CHANNEL_ID`）
- `COVEREDGE_CHECK_INTERVAL_SECONDS` (default: `1800`, min: `60`)
- `COVEREDGE_MAX_ARTICLES` (default: `20`)
- `COVEREDGE_MAX_NOTIFIED_IDS` (default: `500`)
- `COVEREDGE_RETRY_COUNT` (default: `2`)
- `COVEREDGE_REQUEST_TIMEOUT_SECONDS` (default: `15`)
- `COVEREDGE_STATE_PATH` (default: `data/coveredge_feed_state.json`)
- `COVEREDGE_FEED_LOCK_PATH` (default: `data/.coveredge_feed.lock`)
- `COVEREDGE_BOOTSTRAP_SILENT` (default: `true`)
- `COVEREDGE_SYNC_ON_START_ONLY` (default: `true`)
- HTML 一覧 URL を指定した場合も、ページ内の RSS link を自動発見して取得します

## apple_newsroom_feed Env Vars

- `APPLE_NEWSROOM_FEED_ENABLED` (`true`/`false`, default: `true`)
- `APPLE_NEWSROOM_FEED_URL` (default: `https://www.apple.com/jp/newsroom/rss-feed.rss`)
- `APPLE_NEWSROOM_FEED_CHANNEL_ID`（未指定時は `JOIN_TARGET_CHANNEL_ID`）
- `APPLE_NEWSROOM_CHECK_INTERVAL_SECONDS` (default: `900`, min: `60`)
- `APPLE_NEWSROOM_MAX_ARTICLES` (default: `20`)
- `APPLE_NEWSROOM_MAX_NOTIFIED_IDS` (default: `500`)
- `APPLE_NEWSROOM_RETRY_COUNT` (default: `2`)
- `APPLE_NEWSROOM_REQUEST_TIMEOUT_SECONDS` (default: `15`)
- `APPLE_NEWSROOM_STATE_PATH` (default: `data/apple_newsroom_feed_state.json`)
- `APPLE_NEWSROOM_FEED_LOCK_PATH` (default: `data/.apple_newsroom_feed.lock`)
- `APPLE_NEWSROOM_BOOTSTRAP_SILENT` (default: `true`)
- `APPLE_NEWSROOM_SYNC_ON_START_ONLY` (default: `true`)

## white_house_feed Env Vars

- `WHITE_HOUSE_FEED_ENABLED` (`true`/`false`, default: `true`)
- `WHITE_HOUSE_FEED_URL` (default: `https://www.whitehouse.gov/news/feed/`)
- `WHITE_HOUSE_FEED_CHANNEL_ID`（未指定時は `JOIN_TARGET_CHANNEL_ID`）
- `WHITE_HOUSE_CHECK_INTERVAL_SECONDS` (default: `1800`, min: `60`)
- `WHITE_HOUSE_MAX_ARTICLES` (default: `20`)
- `WHITE_HOUSE_MAX_NOTIFIED_IDS` (default: `500`)
- `WHITE_HOUSE_RETRY_COUNT` (default: `2`)
- `WHITE_HOUSE_REQUEST_TIMEOUT_SECONDS` (default: `15`)
- `WHITE_HOUSE_CHALLENGE_COOLDOWN_SECONDS` (default: `31`)
- `WHITE_HOUSE_STATE_PATH` (default: `data/white_house_feed_state.json`)
- `WHITE_HOUSE_FEED_LOCK_PATH` (default: `data/.white_house_feed.lock`)
- `WHITE_HOUSE_BOOTSTRAP_SILENT` (default: `true`)
- `WHITE_HOUSE_SYNC_ON_START_ONLY` (default: `true`)
- White House 側の anti-bot challenge が出た場合は、短いクールダウン後に再試行します

## openai_release_feed Env Vars

- `OPENAI_RELEASE_FEED_ENABLED` (`true`/`false`, default: `true`)
- `OPENAI_RELEASE_FEED_URL` (default: `https://openai.com/sitemap.xml/release/`)
- `OPENAI_RELEASE_FEED_CHANNEL_ID`（未指定時は `JOIN_TARGET_CHANNEL_ID`）
- `OPENAI_RELEASE_CHECK_INTERVAL_SECONDS` (default: `1800`, min: `60`)
- `OPENAI_RELEASE_MAX_ENTRIES` (default: `400`)
- `OPENAI_RELEASE_MAX_NOTIFIED_IDS` (default: `5000`)
- `OPENAI_RELEASE_RETRY_COUNT` (default: `2`)
- `OPENAI_RELEASE_REQUEST_TIMEOUT_SECONDS` (default: `20`)
- `OPENAI_RELEASE_CHALLENGE_COOLDOWN_SECONDS` (default: `31`)
- `OPENAI_RELEASE_STATE_PATH` (default: `data/openai_release_feed_state.json`)
- `OPENAI_RELEASE_FEED_LOCK_PATH` (default: `data/.openai_release_feed.lock`)
- `OPENAI_RELEASE_BOOTSTRAP_SILENT` (default: `true`)
- `OPENAI_RELEASE_SYNC_ON_START_ONLY` (default: `true`)
- `sitemap.xml/release/` は順序保証がないため、実装側で `lastmod` ソートして差分通知します

## zzz_redemption Env Vars

- `ZZZ_REDEMPTION_ENABLED` (`true`/`false`, default: `true`)
- `ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID`（未指定時は `JOIN_TARGET_CHANNEL_ID`）
- `ZZZ_REDEMPTION_CHECK_INTERVAL_SECONDS` (default: `60`, min: `60`)
- `ZZZ_REDEMPTION_STATE_PATH` (default: `data/zzz_redemption_state.json`)
- `ZZZ_REDEMPTION_LOCK_PATH` (default: `data/.zzz_redemption.lock`)
- `ZZZ_REDEMPTION_USER_DATA_DIR` (default: `.playwright/zzz-redemption-user-data`)
- `ZZZ_REDEMPTION_HEADLESS` (`true`/`false`, default: `true`)
- `ZZZ_REDEMPTION_NAVIGATION_TIMEOUT_MS` (default: `30000`)
- `ZZZ_REDEMPTION_BOOTSTRAP_SILENT` (`true`/`false`, default: `false`)
- `ZZZ_REDEMPTION_X_SEARCH_QUERIES`
  - default: `from:ZenlessWorld`
  - X の live 検索 URL は `https://x.com/search?q=from%3AZenlessWorld&f=live`
- `ZZZ_REDEMPTION_X_SEARCH_LIMIT` (default: `10`)
- `ZZZ_REDEMPTION_X_LOGIN_USERNAME` / `ZZZ_REDEMPTION_X_LOGIN_PASSWORD` / `ZZZ_REDEMPTION_X_LOGIN_EMAIL`
  - 未指定時は `X_LOGIN_USERNAME` / `X_LOGIN_PASSWORD` / `X_LOGIN_EMAIL` を流用
- `ZZZ_REDEMPTION_X_LOGIN_KEYCHAIN_SERVICE`
  - 未指定時は `X_LOGIN_KEYCHAIN_SERVICE`（default: `seika-x-login`）を使用
- `ZZZ_REDEMPTION_DISABLE_BROWSER_SANDBOX` (`true`/`false`, default: `false`)
- `ZZZ_REDEMPTION_MAX_UNKNOWN_RETRIES` (default: `3`)
- `ZZZ_REDEMPTION_LEGACY_RECHECK_LIMIT` (default: `5`)
- `known_codes` は state に保持され、重複入力防止に使われます。保存件数は最新 `500` 件までです。
- X の構造化検索結果は各postのauthorを正規化し、`ZenlessWorld` と完全一致したものだけを使用します。authorが欠落・不一致の結果やauthorを確認できないpage text fallbackは交換候補にしません。
- 検証済みの `post_id` は、コードが終端結果まで進んだ後に `processed_posts` へ保持され、同じ公式ポストを繰り返し抽出しません。抽出は `Code:` / `Codes:` ラベル、HoYoVerse redemption URL、公式ポスト本文中のコード行・複数コード行に対応します。検索にヒットしたポストからコードを抽出できない場合は、警告して `no_code` として記録しますが、抽出器バージョンが上がった場合は旧 `no_code` 投稿を再確認します。
- submit直前にcode・server・account・form・submit controlを同じDOM actionへ結び付け、`pending_redemptions` を永続化してから同じcontrolだけをclickします。submit後の例外や `submitted` は `unknown_after_submit` として自動再試行を停止します。`ZZZ_REDEMPTION_MAX_UNKNOWN_RETRIES` はcheckpoint前の安全な失敗だけに適用されます。
- 注文履歴等で結果を手動照合した後は、`python3 scripts/reconcile_zzz_redemption.py CODE <success|already_redeemed|invalid|not_submitted>` で明示的に解決します。照合前に `not_submitted` を指定して再試行可能へ戻してはいけません。
- 古い state で終端結果が記録されていない `known_codes` は、最新候補の先頭 `ZZZ_REDEMPTION_LEGACY_RECHECK_LIMIT` 件だけ再検査します。
- 交換成功と Discord 通知状態は分離して保存します。成功通知は送信前に `pending` を永続化し、送信成功後だけ `sent` にするため、送信失敗や再起動後も交換を再実行せず通知だけを再試行します。

`zzz_redemption` は収集も入力も Playwright と Chromium を使います。収集側は X 検索のログイン済みセッションを前提にします。
HoYoVerse ログイン情報は `.env` ではなく macOS Keychain `seika-hoyoverse` の
`login_email` / `login_password` を参照します。同じ service の `expected_uid` は必須、
`expected_nickname` は任意です。購入・コード交換の送信直前に画面上のidentityを再取得し、
期待値と不一致または取得不能なら操作を停止します。
交換時のサーバー選択は現在 `Asia` 固定です。

```bash
security add-generic-password -a login_email -s seika-hoyoverse -U -w
security add-generic-password -a login_password -s seika-hoyoverse -U -w
security add-generic-password -a expected_uid -s seika-hoyoverse -U -w
# nicknameも固定したい場合のみ
security add-generic-password -a expected_nickname -s seika-hoyoverse -U -w
```

`security ... -w` は値をCLI引数へ載せず対話入力します。購入証跡は
`.playwright/hoyo-artifacts/`（directory `0700`、file `0600`）へ保存し、7日経過または
40ファイル超過で古いものから削除します。スクリーンショットはfull-pageを使わず、
account/payment要素と既知のUID・nickname・card表示・注文参照を黒塗りします。
JSON証跡にも生のUID・nickname・注文参照を保存しません。旧 `output/` もGit除外対象です。

## Tests

基本テスト（`x_feed` の Playwright 依存がない環境でも実行可能。`test_x_feed_monitor` / `test_x_feed_scraper` は skip）:

```bash
python3 -m unittest discover -s tests -p 'test_*.py'
```

composition root のcoverage確認:

```bash
python -m pip install --require-hashes -r requirements-test.txt
coverage run --branch --source=. --omit='tests/*' -m unittest discover -s tests -p 'test_*.py'
coverage report --include='seika.py,seika_runtime.py' --show-missing
```

`x_feed` を含むフル確認:

```bash
python -m pip install --require-hashes -r requirements-x-feed.txt
python -m playwright install chromium
python3 -m unittest \
  tests.test_x_feed_config \
  tests.test_x_feed_lock \
  tests.test_x_feed_monitor \
  tests.test_x_feed_parsing \
  tests.test_x_feed_scraper \
  tests.test_x_feed_service
```

依存バージョンを変更する場合は `requirements*.in` を編集し、レビュー済みの
`uv` をハッシュ検証付きで用意してロックを再生成します。引数なしでは既存pinを
維持し、全更新を意図する場合だけ `--upgrade` を指定します。

```bash
python -m pip install --require-hashes -r requirements-lock-tools.txt
scripts/update_python_locks.sh
# 意図して全依存を更新する場合: scripts/update_python_locks.sh --upgrade
```

## Kintai (Local Headful Debug)

ローカルでPlaywrightを前面表示（headful）して勤怠フローを確認したい場合は、次を実行します。

```bash
./.venv/bin/python ops/kintai/run_local_kintai.py
```

補足:

- 資格情報は `.env` から読みます（`KINTAI_*` または後方互換の `SEIKA_KINTAI_*`）。
- 既定で headful/slow-mo/画面保持が有効です。不要なら `--headless` / `--slow-mo-ms 0` / `--hold-seconds 0` を指定します。
- 勤務場所は `--workplace office` / `--workplace home` で上書きできます。未指定時はシフトJSON、環境変数 `KINTAI_WORKPLACE`、最終既定値 `office` の順で解決します。
- `--send-mail` は実送信を行います（さらに環境側で `KINTAI_FINAL_MAIL_SEND_ENABLED=true` が必要です）。
- `kintai_auto_run` は月中（1-15日）と月末（16日-月末）の締め申請を別期間として扱い、状態ファイル上で申請済み/申請中/承認済みになった締め期間は future plan から再実行対象として外します。

## Kintai Failure Email Notification

`kintai_auto_run` の失敗時に Discord 通知に加えて SMTP メール通知を送れます。現在の実装は iCloud Mail を想定しています。

```env
SEIKA_FAILURE_EMAIL_ENABLED=true
SEIKA_FAILURE_EMAIL_SMTP_HOST=smtp.mail.me.com
SEIKA_FAILURE_EMAIL_SMTP_PORT=587
SEIKA_FAILURE_EMAIL_SMTP_USERNAME=seika_higuchi@icloud.com
SEIKA_FAILURE_EMAIL_FROM=seika_higuchi@icloud.com
SEIKA_FAILURE_EMAIL_TO=your-address@example.com
SEIKA_FAILURE_EMAIL_USE_STARTTLS=true
SEIKA_FAILURE_EMAIL_TIMEOUT_SECONDS=20
SEIKA_FAILURE_EMAIL_KEYCHAIN_SERVICE=seika-icloud-smtp
SEIKA_FAILURE_EMAIL_KEYCHAIN_ACCOUNT=smtp_password
```

SMTP パスワードは `.env` ではなく Keychain に保存します。

```bash
security add-generic-password -a smtp_password -s seika-icloud-smtp -w
```

`SEIKA_FAILURE_EMAIL_FROM` に iCloud alias を使う場合でも、`SEIKA_FAILURE_EMAIL_SMTP_USERNAME` は元の iCloud Mail アカウントを使う必要があることがあります。

通知メールの件名は既定で `[seika][kintai_auto_run] failure <run_date>` です。

## Operational Commands

- `/seika status`: 既定は `ephemeral`。`public=true` を付けた時だけチャンネル公開で表示し、その場合は ID / path / sandbox 詳細を要約します。
- `/seika doctor`: 既定は `ephemeral`。`public=true` を付けた時だけチャンネル公開で表示し、その場合は診断詳細を要約します。
- `/seika usage`: 既定は `ephemeral`。`public=true` を付けた時だけチャンネル公開で表示します。
- `/seika audit`: 既定は `ephemeral`。`public=true` の公開表示では件数と結果集計だけを返し、利用者ID・コマンド・詳細を出しません。
- 破損JSONの `.broken.*` 証跡はstate pathごとに最新5件・10 MiB、
  同一ディレクトリ配下全体で100件・30日・50 MiBまで保持します。
  新しく退避した1件は当該pruneで保護され、
  削除理由とbytesはログへ記録されます。`/seika doctor` の
  `state.broken_backups` は上限の80%到達時に `WARN` を返します。
- feed / Usage / ZZZ のJSON stateは `schema_version` ごとにネスト構造を検証します。
  対応済みの旧versionは読み込み時に移行し、異常なネスト値は `.broken.*` へ退避して
  安全な初期値へ戻します。実装より新しいversionは退避・上書きせず、旧実装による
  state破壊を避けるため当該機能の初期化を明示的に停止します。
- `/seika status`: 稼働状態と当日トークン使用量（実行中の Git branch / HEAD / dirty 状態を含む）
- `/seika pause <join|starter|year_progress|x_feed|pixiv_feed|youtube_feed|cover_feed|coveredge_feed|apple_newsroom_feed|white_house_feed|openai_release_feed|zzz_redemption>`: 指定機能を停止
- `/seika resume <join|starter|year_progress|x_feed|pixiv_feed|youtube_feed|cover_feed|coveredge_feed|apple_newsroom_feed|white_house_feed|openai_release_feed|zzz_redemption>`: 指定機能を再開
- `/seika codex_reset`: このチャンネルの Codex thread 文脈を初期化
- `/seika restart`: 再起動を遅延予約し、再起動後に `[最終報告]` を通知
- `/seika link <x|pixiv|youtube|cover|coveredge|apple_newsroom|white_house|openai_release|zzz>`: 指定した feed が監視しているリンク一覧を表示
- `/seika codex <prompt>`: `codex exec` を実行し、チャンネル単位の `thread_id` で継続会話（`agent_message` を都度リアルタイム送信、返信内の機密情報は自動マスク）
- `@seika <prompt>`: 上記 `/seika codex` と同等の実行仕様で起動（後方互換として `@seika codex <prompt>` も可）
- Macの独立自動勤怠は `kintai_daemon.py` と専用LaunchAgentで稼働します。Discord Botとは別プロセスです。[導入・稼働確認・復旧手順](ops/kintai/STANDALONE_MAC.md)を参照してください。
- `KINTAI_ENABLED=false`（別名 `SEIKA_KINTAI_ENABLED=false`）で、Botの勤怠自動実行と `/kintai`・`/kintai_test` をまとめて無効化します。既定は `true`。両方を設定した場合は `KINTAI_ENABLED` が優先されます。無効時は資格情報の読取・ブラウザ起動前に拒否します。独立した `ops/kintai/run_local_kintai.py` はこのBot用設定の対象外です。
- `/kintai [workplace]`: 勤怠申請を実行（勤務場所は「オフィス」/「自宅」から任意選択、省略時はオフィス。メール送信まで実施）
- `/kintai_test [workplace]`: 勤怠テスト実行（勤務場所の指定方法は同じ。メール送信画面で承認者1チェックまで行い、最終メール送信はしない）
  - 例: Discord Snowflake ID、メールアドレス、IPアドレス、APIキー/トークン、password/secret、秘密鍵ブロック

## Main Files

- `seika.py`: 副作用のない起動エントリ／app factory
- `seika_runtime.py`: Discordイベント、service、worker、shutdown のcomposition本体
- `seika_leader_lock.py`: seikaインスタンスの leader lock (`flock`) 管理
- `codex_job_queue.py`: codexジョブの永続キュー（SQLite）
- `codex_request.py`: slash/mention/DM 共通の codex 実行フロー（入力検証 + ロック + progress/結果送信）
- `codex_exec.py`: `codex exec/resume` 実行ラッパー（`thread_id` 永続化 + 途中経過を含む `agent_message` 全件抽出）
- `seika_restart_scheduler.py`: 遅延後にプロセス自身を終了し、systemd の `Restart=always` で再起動
- `seika_restart_notifier.py`: 再起動完了通知（`AGENTS.md` 文体反映）
- `message_pipeline.py`: メッセージ処理順の制御
- `features/join_feature.py`: join機能
- `features/starter_feature.py`: starter機能
- `features/x_link_translation_feature.py`: x_link_translation機能
- `features/link_translation_feature.py`: link_translation機能
- `x_link_translation.py`: `x/twitter` -> `fxtwitter` 変換ロジック
- `link_translation.py`: Apple Music <-> Spotify 変換ロジック
- `x_feed_service.py`: x_feed 同時起動サービス
- `pixiv_feed.py`: Pixiv監視ロジック（HTTP取得）
- `pixiv_feed_service.py`: pixiv_feed 同時起動サービス
- `pixiv_feed_lock.py`: pixiv_feed ロック
- `youtube_feed.py`: YouTube監視ロジック（RSS取得）
- `youtube_feed_service.py`: youtube_feed 同時起動サービス
- `youtube_feed_lock.py`: youtube_feed ロック
- `cover_feed.py`: COVER Corp News 監視ロジック（Next.js data取得）
- `cover_feed_service.py`: cover_feed 同時起動サービス
- `cover_feed_lock.py`: cover_feed ロック
- `coveredge_feed.py`: COVERedge 技術ブログ監視ロジック（HTMLからRSS自動発見）
- `coveredge_feed_service.py`: coveredge_feed 同時起動サービス
- `coveredge_feed_lock.py`: coveredge_feed ロック
- `apple_newsroom_feed.py`: Apple Newsroom 監視ロジック（Atom取得）
- `apple_newsroom_feed_service.py`: apple_newsroom_feed 同時起動サービス
- `apple_newsroom_feed_lock.py`: apple_newsroom_feed ロック
- `white_house_feed.py`: White House News 監視ロジック（RSS取得）
- `white_house_feed_service.py`: white_house_feed 同時起動サービス
- `white_house_feed_lock.py`: white_house_feed ロック
- `openai_release_feed.py`: OpenAI release sitemap 監視ロジック（sitemap取得）
- `openai_release_feed_service.py`: openai_release_feed 同時起動サービス
- `openai_release_feed_lock.py`: openai_release_feed ロック
- `zzz_redemption.py`: ZZZ 交換コード監視と HoYoVerse 自動入力ロジック
- `zzz_redemption_service.py`: zzz_redemption 同時起動サービス
- `zzz_redemption_lock.py`: zzz_redemption ロック
- `seika_env.py`: 設定ロード
- `seika_state.py`: ランタイム状態
- `usage_tracker.py`: 日次トークン使用量管理
- `.env`: 実行設定
- `reply_usage.json`: 日次トークン使用量（自動生成）
- `tests/`: 各機能の単体テスト
