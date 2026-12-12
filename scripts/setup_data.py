"""Unpack the organiser's dataset zip into data/ (safe extraction, no path traversal).
Usage: python scripts/setup_data.py path/to/H4B_S1_Round_2_Topic_1_dataset.zip
"""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(zip_path):
    dest = (ROOT / "data").resolve()
    with zipfile.ZipFile(zip_path) as z:
        for m in z.infolist():
            target = (dest / m.filename).resolve()
            if not str(target).startswith(str(dest)):
                raise SystemExit(f"unsafe path in zip: {m.filename}")
        z.extractall(dest)
    db = dest / "ai-working-capital-financing" / "data" / "working_capital.sqlite"
    print("OK" if db.exists() else "WARNING: working_capital.sqlite not found", "->", dest)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
