"""Entry point of the packaged (PyInstaller) build: the same as the ``qmeld`` command."""
import sys

from qmeld.cli import main

if __name__ == "__main__":
    sys.exit(main())
