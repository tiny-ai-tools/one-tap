"""Make the checkout's src package available to unittest discovery."""

from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / "src"
sys.path.insert(0, str(SOURCE))
