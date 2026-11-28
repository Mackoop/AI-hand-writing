"""``python -m handwriting <polecenie>`` — same as ``python -m handwriting.cli``."""

import sys

from handwriting.cli import main

if __name__ == "__main__":
    sys.exit(main())
