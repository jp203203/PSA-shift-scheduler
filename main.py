"""Punkt wejścia: python main.py {generate-data|solve} ..."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from scheduler.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
