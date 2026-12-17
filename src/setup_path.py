"""Make every script under `src` importable."""
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent


def add_src_to_path(src_dir=SRC_DIR, verbose=True):
    """Add `src_dir` and all its subfolders that contain `.py` files to `sys.path`.

    Hidden folders (e.g. `.git`, `.ipynb_checkpoints`) and `__pycache__` are skipped.
    Folders already on the path are not added again. Folders are appended, so
    installed packages keep priority over scripts in `src`.

    **Parameters**
    - `src_dir`: root folder to scan. Defaults to the folder containing this file.
    - `verbose`: print the folders that were added.

    **Returns**
    - List of the folders added to `sys.path`.
    """
    src_dir = Path(src_dir).resolve()
    candidates = [src_dir] + sorted(
        p for p in src_dir.rglob("*")
        if p.is_dir()
        and p.name != "__pycache__"
        and not any(part.startswith(".") for part in p.relative_to(src_dir).parts)
    )
    added = []
    for folder in candidates:
        if any(folder.glob("*.py")) and str(folder) not in sys.path:
            sys.path.append(str(folder))
            added.append(folder)
    if verbose:
        print("Added to sys.path:", *added, sep="\n  ")
    return added
