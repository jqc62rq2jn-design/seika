# seika ローカルスキル索引

依頼に一致する行のスキルだけを読む。詳細手順の正本は、このworktreeの `.agents/skills/` 配下に置く。

| 依頼 | スキル | 完了の確認 |
| --- | --- | --- |
| Shotoの月次勤務表の画像・PDFを反映する | [shift-table-textify](.agents/skills/shift-table-textify/SKILL.md) | 正本JSON、保留指示がなければ対象月のCalendar同期 |
| 勤務連動アラームを確認・停止・設定する | [shift-h-alarm-toggle](.agents/skills/shift-h-alarm-toggle/SKILL.md) | 対象日の停止と次回以降の状態 |
| ゼンレスゾーンゼロの指定課金商品を確認・購入する | [hoyoverse-topup-purchase](.agents/skills/hoyoverse-topup-purchase/SKILL.md) | 商品・identity照合、購入時は完了証跡 |

これらに該当しない実装・質問で各runbookを読む必要はない。担当分けが必要な場合は [TASK_ROUTING_GUIDE.md](TASK_ROUTING_GUIDE.md)、依頼文を作る場合は [タスクプロンプト例](docs/agent-workflows/task-prompts.md)を参照する。
