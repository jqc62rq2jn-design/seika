from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from zzz_redemption import JsonStateStore, normalize_code_token  # noqa: E402


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="結果不明のZZZ交換を手動照合後に明示解決します。",
    )
    parser.add_argument("code", help="照合した交換コード")
    parser.add_argument(
        "outcome",
        choices=("success", "already_redeemed", "invalid", "not_submitted"),
        help="注文履歴等で確認した結果",
    )
    parser.add_argument(
        "--state-path",
        type=Path,
        default=Path(
            os.environ.get(
                "ZZZ_REDEMPTION_STATE_PATH", "data/zzz_redemption_state.json"
            )
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_argument_parser().parse_args(argv)
    code = normalize_code_token(args.code)
    store = JsonStateStore(args.state_path)
    store.reconcile_pending_redemption(code, outcome=args.outcome)
    store.save(force=True)
    print(
        json.dumps(
            {"code": code, "outcome": args.outcome, "reconciled": True},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
