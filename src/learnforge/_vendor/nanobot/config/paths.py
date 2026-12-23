import os
from pathlib import Path

def get_media_dir(channel=None):
    root = Path(os.environ.get("LF_HOME", ".learnforge")).resolve() / "media"
    path = root / channel if channel else root
    path.mkdir(parents=True, exist_ok=True)
    return path
