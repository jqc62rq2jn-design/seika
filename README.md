# seika

Discordの会話を監視し、低頻度で自然に会話へ参加するBotです。
OpenAI APIを使い、トークン浪費を抑える設計（確率・クールダウン・日次予算）を入れています。

## Setup

1. Python 3.9+ を用意
2. 依存関係をインストール

```bash
pip install -r requirements.txt
```

3. `.env` を設定
4. 実行

```bash
python3 seika.py
```

## Main Files

- `seika.py`: Bot本体
- `.env`: 実行設定
- `reply_usage.json`: 日次トークン使用量（自動生成）
