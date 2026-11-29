"""Allow running `python -m beyondraid.recovery` directly."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
