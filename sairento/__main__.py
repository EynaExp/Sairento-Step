"""Allow running the framework with `python -m sairento`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
