"""Paths for generation transcripts. Run with --apply to organize existing books."""
import argparse
import os
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parent
PREVIEWS = ROOT / "previews"
FOLDERS = {
    ".prompt.txt": "prompts",
    ".response.txt": "responses",
    ".interrupted.response.txt": "responses",
    ".events.raw.txt": "events",
    ".events.cleaned.txt": "events",
    ".raw_event_log.txt": "events",
    ".txt": "prose",
}


def transcript(page, suffix, *, writing=False):
    """Use the flat path only when reading a book made before the split."""
    flat = page.with_suffix(suffix)
    path = flat.parent / FOLDERS[suffix] / flat.name
    if writing:
        path.parent.mkdir(exist_ok=True)
    elif not path.exists():
        return flat
    return path


def inherit_assets(page, target):
    """Copy media and transcripts, including those from a flat parent book."""
    for asset in page.parent.glob(page.stem + ".*"):
        if asset == page or asset.name[len(page.stem):] in FOLDERS:
            continue
        dest = target.parent / asset.name
        if asset.is_file() and not dest.exists():
            shutil.copyfile(asset, dest)
    for suffix in FOLDERS:
        source = transcript(page, suffix)
        if source.is_file() and not transcript(target, suffix).exists():
            shutil.copyfile(source, transcript(target, suffix, writing=True))


def organize(root, *, apply=False):
    count = 0
    for book in root.glob("*/*"):
        if not book.is_dir():
            continue
        modified = book.stat()
        moved = False
        try:
            for source in list(book.glob("*.txt")):
                match = re.fullmatch(r"(day[0-9]+|prologue)(\..+)", source.name)
                if not match or match[2] not in FOLDERS or not source.is_file():
                    continue
                dest = book / FOLDERS[match[2]] / source.name
                if dest.exists():
                    print(f"Conflict, leaving both files in place: {source}")
                    continue
                if apply:
                    dest.parent.mkdir(exist_ok=True)
                    source.rename(dest)
                    moved = True
                count += 1
        finally:
            # The dashboard uses book modification time to order diaries.
            if moved:
                os.utime(book, ns=(modified.st_atime_ns, modified.st_mtime_ns))
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Move files (default is a dry run)")
    args = parser.parse_args()
    count = organize(ROOT / "chronicles", apply=args.apply)
    print("Moved" if args.apply else "Would move", count, "files.")
