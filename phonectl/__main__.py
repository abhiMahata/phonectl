"""Allow `python -m phonectl`."""

import sys

from phonectl.cli import main

if __name__ == "__main__":
    sys.exit(main())
