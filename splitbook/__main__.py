"""Module entrypoint for `python -m splitbook`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
