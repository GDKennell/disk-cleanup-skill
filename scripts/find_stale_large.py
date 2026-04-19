#!/usr/bin/env python3
"""
Find large files AND directories that haven't been touched in a while.

Staleness uses mtime (modification time). On macOS, atime is unreliable
because APFS mounts noatime by default, so we ignore it. For directories,
"last touched" means the max mtime of any file contained within — a
directory's own mtime only updates when entries are added or removed,
which isn't a good proxy for "is anything in here still being used".

Usage:
  # Files larger than 100 MB not modified in 6+ months
  python3 find_stale_large.py ~ --min-size 100M --min-age 6m

  # Directories larger than 1 GB not touched in a year (classic node_modules hunt)
  python3 find_stale_large.py ~ --mode dirs --min-size 1G --min-age 1y

  # Mixed report: both files and project-like directories
  python3 find_stale_large.py ~ --mode both --min-size 500M --min-age 9m
"""

import argparse
import os
import re
import sys
import time
from dataclasses import dataclass, field
from heapq import heappush, heappushpop

# --- size parsing (same format as find_large_files.py) ---
SIZE_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*([KMGT]?)B?$", re.IGNORECASE)
SIZE_UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}

# --- age parsing: 30d, 6m, 1y, 18m, 90d ---
AGE_RE = re.compile(r"^(\d+)\s*([dmy])$", re.IGNORECASE)
AGE_SECONDS = {"d": 86400, "m": 86400 * 30, "y": 86400 * 365}

ALWAYS_SKIP = {
    "/System",
    "/private/var/db",
    "/private/var/folders",
    "/private/var/vm",
    "/dev",
    "/Volumes",
    "/.Spotlight-V100",
    "/.fseventsd",
    "/.DocumentRevisions-V100",
    "/.TemporaryItems",
}
SKIP_NAMES = {".Trash"}

# Directory names that are "project roots" or "cache roots" — natural units
# to report as whole directories (a 2 GB node_modules is one finding, not
# thousands of tiny file findings).
PROJECT_DIR_NAMES = {
    "node_modules",
    "target",          # Rust / Java
    "build",
    "dist",
    ".next",
    ".nuxt",
    ".gradle",
    ".venv",
    "venv",
    "__pycache__",
    ".tox",
    "DerivedData",
    ".cargo",
    ".pnpm-store",
}


def parse_size(s):
    m = SIZE_RE.match(s.strip())
    if not m:
        raise argparse.ArgumentTypeError(f"invalid size: {s}")
    num, unit = m.groups()
    return int(float(num) * SIZE_UNITS[unit.upper()])


def parse_age(s):
    m = AGE_RE.match(s.strip())
    if not m:
        raise argparse.ArgumentTypeError(
            f"invalid age: {s} (examples: 30d, 6m, 1y)"
        )
    num, unit = m.groups()
    return int(num) * AGE_SECONDS[unit.lower()]


def human_size(n):
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def human_age(seconds):
    """Render seconds as a rough human age: '3 months', '1.2 years'."""
    days = seconds / 86400
    if days < 60:
        return f"{days:.0f} days"
    if days < 730:
        return f"{days / 30:.1f} months"
    return f"{days / 365:.1f} years"


@dataclass(order=True)
class Finding:
    # Sort key is size (ascending, so heap keeps smallest at top)
    sort_key: int
    size: int = field(compare=False)
    path: str = field(compare=False)
    mtime: float = field(compare=False)
    kind: str = field(compare=False)  # "file" or "dir"


# --- file mode: identical shape to find_large_files, but filters by mtime ---

def walk_files(root, min_size, min_age_seconds, exclude_system,
               progress_every=5.0):
    now_ts = time.time()
    age_cutoff = now_ts - min_age_seconds
    file_count = 0
    matched_count = 0
    byte_count = 0
    start = time.monotonic()
    last_print = start

    stack = [root]
    while stack:
        d = stack.pop()
        if exclude_system and any(d == p or d.startswith(p + "/") for p in ALWAYS_SKIP):
            continue
        if os.path.basename(d) in SKIP_NAMES:
            continue

        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            try:
                                st = entry.stat(follow_symlinks=False)
                            except OSError:
                                continue
                            file_count += 1
                            byte_count += st.st_size
                            if st.st_size >= min_size and st.st_mtime <= age_cutoff:
                                matched_count += 1
                                yield Finding(
                                    sort_key=st.st_size,
                                    size=st.st_size,
                                    path=entry.path,
                                    mtime=st.st_mtime,
                                    kind="file",
                                )
                    except OSError:
                        continue
        except (PermissionError, FileNotFoundError, OSError):
            continue

        now = time.monotonic()
        if now - last_print >= progress_every:
            print(
                f"  [{now - start:5.0f}s] scanned {file_count:>9,} files, "
                f"{matched_count} matches so far  in: {d[:60]}",
                file=sys.stderr,
                flush=True,
            )
            last_print = now

    print(
        f"  done: {file_count:,} files, {human_size(byte_count)}, "
        f"{time.monotonic() - start:.1f}s",
        file=sys.stderr,
        flush=True,
    )


# --- dir mode: finds project-like directories, reports total size + newest mtime inside ---

def scan_project_dir(dir_path):
    """
    Walk a project dir, return (total_size_bytes, newest_mtime).
    newest_mtime is the max mtime of any file inside — 'has anything in this
    dir been touched recently?'.
    """
    total = 0
    newest = 0.0
    stack = [dir_path]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            try:
                                st = entry.stat(follow_symlinks=False)
                            except OSError:
                                continue
                            total += st.st_size
                            if st.st_mtime > newest:
                                newest = st.st_mtime
                    except OSError:
                        continue
        except (PermissionError, FileNotFoundError, OSError):
            continue
    return total, newest


def walk_dirs(root, min_size, min_age_seconds, exclude_system,
              progress_every=5.0):
    """
    Find project-like dirs (node_modules, target/, .venv, etc.) and directly
    under-home "project" dirs that are large + stale.
    """
    now_ts = time.time()
    age_cutoff = now_ts - min_age_seconds
    dir_count = 0
    matched = 0
    start = time.monotonic()
    last_print = start

    # Find candidate directories by name, pruning under them so we don't
    # descend into a node_modules/node_modules etc.
    stack = [root]
    candidates = []
    while stack:
        d = stack.pop()
        if exclude_system and any(d == p or d.startswith(p + "/") for p in ALWAYS_SKIP):
            continue
        base = os.path.basename(d)
        if base in SKIP_NAMES:
            continue
        if base in PROJECT_DIR_NAMES:
            candidates.append(d)
            continue  # prune: don't descend further
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False) and not entry.is_symlink():
                            stack.append(entry.path)
                    except OSError:
                        continue
        except (PermissionError, FileNotFoundError, OSError):
            continue

    print(f"  found {len(candidates)} candidate project dirs, measuring...",
          file=sys.stderr, flush=True)

    for path in candidates:
        dir_count += 1
        total, newest = scan_project_dir(path)
        if total >= min_size and newest and newest <= age_cutoff:
            matched += 1
            yield Finding(
                sort_key=total,
                size=total,
                path=path,
                mtime=newest,
                kind="dir",
            )
        now = time.monotonic()
        if now - last_print >= progress_every:
            print(
                f"  [{now - start:5.0f}s] measured {dir_count}/{len(candidates)} dirs, "
                f"{matched} stale matches",
                file=sys.stderr,
                flush=True,
            )
            last_print = now

    print(
        f"  done: {dir_count} dirs measured, {time.monotonic() - start:.1f}s",
        file=sys.stderr,
        flush=True,
    )


def main():
    ap = argparse.ArgumentParser(
        description="Find large files/dirs that haven't been touched in a while.",
    )
    ap.add_argument("root", help="directory to scan")
    ap.add_argument(
        "--mode",
        choices=["files", "dirs", "both"],
        default="files",
        help="files = individual stale files; dirs = stale project-like dirs "
        "(node_modules, target/, .venv, etc); both = both reports",
    )
    ap.add_argument(
        "--min-size",
        type=parse_size,
        default=parse_size("100M"),
        help="minimum size to consider (e.g. 100M, 1G). Default: 100M",
    )
    ap.add_argument(
        "--min-age",
        type=parse_age,
        default=parse_age("6m"),
        help="minimum age since last modification (e.g. 30d, 6m, 1y). Default: 6m",
    )
    ap.add_argument("--top", type=int, default=50, help="max items per report")
    ap.add_argument(
        "--exclude-system",
        action="store_true",
        default=True,
        help="skip /System, /dev, /Volumes (default: on)",
    )
    ap.add_argument(
        "--format",
        choices=["table", "tsv"],
        default="table",
    )
    args = ap.parse_args()

    root = os.path.abspath(os.path.expanduser(args.root))
    if not os.path.isdir(root):
        print(f"error: {root} is not a directory", file=sys.stderr)
        sys.exit(1)

    print(
        f"scanning {root}\n"
        f"  min size: {human_size(args.min_size)}\n"
        f"  min age:  {human_age(args.min_age)}\n"
        f"  mode:     {args.mode}",
        file=sys.stderr,
        flush=True,
    )

    all_findings = []

    def collect(generator):
        heap = []
        for f in generator:
            if len(heap) < args.top:
                heappush(heap, f)
            else:
                heappushpop(heap, f)
        return sorted(heap, key=lambda x: -x.size)

    if args.mode in ("files", "both"):
        print("\n-- files --", file=sys.stderr)
        files = collect(walk_files(root, args.min_size, args.min_age, args.exclude_system))
        all_findings.extend(files)
        render("STALE LARGE FILES", files, args.format)

    if args.mode in ("dirs", "both"):
        print("\n-- directories --", file=sys.stderr)
        dirs = collect(walk_dirs(root, args.min_size, args.min_age, args.exclude_system))
        all_findings.extend(dirs)
        render("STALE LARGE DIRECTORIES", dirs, args.format)

    total = sum(f.size for f in all_findings)
    print(
        f"\nTotal potential reclaim from stale items: {human_size(total)}",
        file=sys.stderr,
    )


def render(title, findings, fmt):
    now_ts = time.time()
    if fmt == "tsv":
        for f in findings:
            print(f"{f.kind}\t{f.size}\t{int(now_ts - f.mtime)}\t{f.path}")
        return
    print()
    print(f"== {title} ==")
    if not findings:
        print("  (none matched the size + age criteria)")
        return
    print(f"{'SIZE':>10}  {'LAST MODIFIED':>15}  PATH")
    print(f"{'-' * 10}  {'-' * 15}  {'-' * 60}")
    for f in findings:
        age = human_age(now_ts - f.mtime)
        print(f"{human_size(f.size):>10}  {age:>15}  {f.path}")


if __name__ == "__main__":
    main()
