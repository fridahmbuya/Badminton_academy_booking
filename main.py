"""Start the CFK Badminton Academy booking system:  python main.py

Options:  --file PATH   use another data file      --no-save   work in memory only
"""

import sys

from cfk.cli import main

if __name__ == "__main__":
    sys.exit(main())
