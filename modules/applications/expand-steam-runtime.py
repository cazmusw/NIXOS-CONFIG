"""Restore files and links from Valve's minimized /usr runtime manifest."""
import gzip
import os
from pathlib import Path
import re
import shutil
import sys


def unescape(value):
    return os.fsdecode(re.sub(rb"\\([0-7]{3})", lambda match: bytes([int(match[1], 8)]), value))


def relative(value):
    path = Path(unescape(value))
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Invalid runtime manifest path: {path}")
    return path


def expand(platform, output):
    with gzip.open(platform / "usr-mtree.txt.gz", "rb") as manifest:
        for line in manifest:
            if not line.startswith(b"./"):
                continue
            name, *fields = line.split()
            attributes = dict(field.split(b"=", 1) for field in fields if b"=" in field)
            path = relative(name)
            destination = output / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            kind = attributes[b"type"]
            if kind == b"dir":
                destination.mkdir(exist_ok=True)
            elif kind == b"link":
                destination.symlink_to(unescape(attributes[b"link"]))
            elif kind == b"file":
                source = platform / "files" / relative(attributes.get(b"contents", name))
                if attributes.get(b"size") == b"0":
                    destination.touch()
                else:
                    shutil.copyfile(source, destination)
                destination.chmod(int(attributes.get(b"mode", b"644"), 8))
            else:
                raise ValueError(f"Unsupported runtime manifest entry: {kind!r}")


if __name__ == "__main__":
    expand(Path(sys.argv[1]), Path(sys.argv[2]))
