# TMDbベース Netflix配信判定の issue 分解

## Epic
- 自然文会話の中で、聖華が TMDb の JP watch provider 情報を参照し、Netflix 配信有無を根拠つきで自然言語応答できるようにする。

## Issue 1: TMDb 参照レイヤー追加
- `TMDB_API_KEY` を読める設定を追加する
- TMDb search / watch providers を叩く最小クライアントを実装する
- JP 固定の provider 判定を返す
- in-memory cache で短時間の重複照会を抑える

## Issue 2: Netflix照会トリガー検出
- 「Netflix」「ネトフリ」「配信ある？」系の自然文を検出する
- 作品名らしき文字列を抽出する
- `これ/それ` のような曖昧参照では、返信先や直近文脈から補助的に候補を拾う

## Issue 3: LLMへ渡す根拠コンテキスト整形
- TMDb の取得結果を短い構造化テキストへ整形する
- 候補が複数ある場合は、年・種別付きで複数候補を渡す
- 取得失敗時は「配信なし」と混同しない注意を明示する

## Issue 4: join / direct mention への統合
- `talk.response_mode=answer` 側の返答に TMDb 根拠コンテキストを注入する
- 固定文テンプレではなく、既存の自然言語返答フローを維持する
- Xリンク文脈や画像文脈と共存させる

## Issue 5: テストとドキュメント
- env 読み込みテスト追加
- TMDb クライアントの単体テスト追加
- join_feature への統合テスト追加
- README に env と挙動を追記
