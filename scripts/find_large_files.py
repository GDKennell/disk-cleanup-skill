#!/usr/bin/env python3
"""
Find the largest files under a given path.

Faster than `find ... -exec du` because it uses os.scandir and avoids forking
per file. Handles permission errors and symlinks gracefully. Includes hidden
files by default.

Usage:
  python3 find_large_files.py ~ --top 50 --min-size 100M
  python3 find_large_files.py / --top 100 --min-size 500M --exclude-system
"""

import argparse
import os
import re
import sys
import time
from heapq import heappush, heappushpop

SIZE_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*([KMGT]?)B?$", re.IGNORECASE)
UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}

# Dirs we never want to descend into — either system-critical, virtual, or
# cause permission errors / infinite loops.
ALWAYS_SKIP = {
    "/System",
    "/private/var/db",
    "/private/var/folders",
    "/private/var/vm",  # swap/sleepimage, huge but system-managed
    "/dev",
    "/Volumes",         # other mounted disks
    "/.Spotlight-V100",
    "/.fseventsd",
    "/.DocumentRevisions-V100",
    "/.TemporaryItems",
}

# Dirs we skip by name anywhere (user data is elsewhere, these are noise)
SKIP_NAMES = {
    ".Trash",  # we'll report its total separately if needed
}


def parse_size(s):
    m = SIZE_RE.match(s.strip())
    if not m:
        raise argparse.ArgumentTypeError(f"invalid size: {s}")
    num, unit = m.groups()
    return int(float(num) * UNITS[unit.upper()])


def human(n):
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def walk(root, min_size, exclude_system, progress_every=5.0):
    """Yield (size, path) for files >= min_size. Prints progress to stderr."""
    top_heap = []  # (size, path) min-heap
    file_count = 0
    byte_count = 0
    start = time.monotonic()
    last_print = start
    current_dir = root

    # Explicit stack instead of os.walk so we can prune efficiently
    stack = [root]
    while stack:
        d = stack.pop()
        current_dir = d

        # Pruning
        if exclude_system and any(d == p or d.startswith(p + "/") for p in ALWAYS_SKIP):
            continue
        base = os.path.basename(d)
        if base in SKIP_NAMES:
            continue

        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue  # don't follow; would double-count or loop
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            try:
                                size = entry.stat(follow_symlinks=False).st_size
                            except OSError:
                                continue
                            file_count += 1
                            byte_count += size
                            if size >= min_size:
                                yield (size, entry.path)
                    except OSError:
                        continue
        except (PermissionError, FileNotFoundError, OSError):
            continue

        now = time.monotonic()
        if now - last_print >= progress_every:
            elapsed = now - start
            print(
                f"  [{elapsed:5.0f}s] scanned {file_count:>9,} files "
                f"({human(byte_count):>10})  in: {current_dir[:70]}",
                file=sys.stderr,
                flush=True,
            )
            last_print = now

    elapsed = time.monotonic() - start
    print(
        f"  done: {file_count:,} files, {human(byte_count)}, {elapsed:.1f}s",
        file=sys.stderr,
        flush=True,
    )


def main():
    ap = argparse.ArgumentParser(description="Find the largest files under a path.")
    ap.add_argument("root", help="directory to scan")
    ap.add_argument("--top", type=int, default=50, help="how many biggest files to report")
    ap.add_argument(
        "--min-size",
        type=parse_size,
        default=parse_size("50M"),
        help="minimum file size to consider (e.g. 100M, 1G). Default: 50M",
    )
    ap.add_argument(
        "--exclude-system",
        action="store_true",
        default=True,
        help="skip /System, /dev, /Volumes, APFS metadata dirs (default: on)",
    )
    ap.add_argument(
        "--include-system",
        dest="exclude_system",
        action="store_false",
        help="include system dirs (usually a bad idea)",
    )
    ap.add_argument(
        "--format",
        choices=["table", "tsv"],
        default="table",
        help="output format",
    )
    args = ap.parse_args()

    root = os.path.abspath(os.path.expanduser(args.root))
    if not os.path.isdir(root):
        print(f"error: {root} is not a directory", file=sys.stderr)
        sys.exit(1)

    print(
        f"scanning {root} (min size {human(args.min_size)}, top {args.top})...",
        file=sys.stderr,
        flush=True,
    )

    heap = []  # min-heap of (size, path), capped at args.top
    for size, path in walk(root, args.min_size, args.exclude_system):
        if len(heap) < args.top:
            heappush(heap, (size, path))
        else:
            heappushpop(heap, (size, path))

    results = sorted(heap, key=lambda x: -x[0])

    if args.format == "tsv":
        for size, path in results:
            print(f"{size}\t{path}")
    else:
        print()
        print(f"{'SIZE':>10}  PATH")
        print(f"{'-' * 10}  {'-' * 60}")
        for size, path in results:
            print(f"{human(size):>10}  {path}")


if __name__ == "__main__":
    main()
