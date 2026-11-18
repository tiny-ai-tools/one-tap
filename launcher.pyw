"""Start One Tap directly from a source checkout or a PyInstaller bundle."""

from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from one_tap.app import main

if __name__ == "__main__":
    main()
