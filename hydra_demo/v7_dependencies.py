"""Use the installer-provided V7 dependencies when running from an installation."""
from pathlib import Path
import sys


def load():
    path = Path(__file__).resolve().parents[1] / ".hydra-v7-deps"
    if path.is_dir() and str(path) not in sys.path:
        sys.path.insert(0, str(path))
