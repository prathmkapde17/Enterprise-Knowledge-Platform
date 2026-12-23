"""Validate runtime configuration without starting network servers."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings


def main() -> int:
    settings = get_settings()
    print(
        f"Configuration valid: env={settings.app_env} role={settings.app_role} "
        f"store={settings.object_store_kind} embed={settings.embedding_provider}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
