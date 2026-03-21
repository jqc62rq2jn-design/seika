#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path


def ensure_local_site_packages() -> None:
    root = Path(__file__).resolve().parents[1]
    lib_root = root / ".venv_re" / "lib"
    fallback = next(lib_root.glob("python*/site-packages"), None)
    if fallback is None:
        return
    fallback_text = str(fallback)
    if fallback_text not in sys.path:
        sys.path.insert(0, fallback_text)
