# Discord log archive

This directory stores privacy-filtered, compressed Discord channel exports.

- Raw exports remain local under `data/discord_channel_exports/` and are not tracked.
- Git archives replace credential-shaped values in message content with explicit redaction markers.
- Each archive manifest records the message count, source interval, hashes, and redaction counts.
- Extract with `gzip -dc messages.redacted.jsonl.gz` when local analysis needs JSONL.
