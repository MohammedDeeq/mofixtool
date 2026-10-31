"""Desktop entry point for the packaged Mofixtool app (double-click launch)."""
import sys

from mofixtool.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
