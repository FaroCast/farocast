"""python -m video ... (see build.py). Run from core/, or as farocast video ..."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from video.build import main  # noqa: E402

sys.exit(main())
