import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CALIBRE = Path(os.getenv("CALIBRE_CONTENTS", "/Applications/calibre.app/Contents"))
TOOLS = CALIBRE / "utils.app/Contents/MacOS"
