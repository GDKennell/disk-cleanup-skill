# disk-cleanup skill

A Claude Code skill for intelligently reclaiming disk space on macOS. Designed for developer laptops where "System Data" is really Xcode caches, `node_modules`, and forgotten build artifacts.

## What it does

When you tell Claude Code "my disk is almost full" or "help me clean up my Mac", this skill takes over and runs a staged workflow:

1. **Preflight (under 30 seconds)** — checks overall disk usage, breaks down your home directory one level deep, and counts files to estimate how long a deeper scan would take. Reports back before committing to any slow operation.
2. **Recommended first step: developer hotspots scan (~30s–2 min)** — after preflight, the skill offers this as the default next step and waits for your OK. It's a read-only check of ~20 specific known disk-hog locations (Xcode caches, `node_modules`, package manager caches, APFS snapshots, etc.). Fast, safe, and usually surfaces most of the easy wins on a dev laptop. The skill also mentions the alternatives (largest-files scan, stale-files scan) in case you want a different starting point.
3. **Categorize** — groups findings into 🟢 safe / 🟡 review / 🔴 don't touch tiers with estimated reclaim per category and concrete commands.
4. **Act on safe wins first** — Xcode DerivedData, package manager caches, Trash, APFS snapshots. Often reclaims 10–30 GB without any risk.
5. **Go deeper only if needed** — stale-files scan for forgotten project dirs and old personal files, or a full disk scan as a last resort.
6. **Confirmed cleanup** — never deletes anything without explicit per-category confirmation. Prefers `trash` (reversible) over `rm -rf` where possible.

## Why another disk tool?

Existing tools (CleanMyMac, DaisyDisk, GrandPerspective) are good but they're either visual-only or heuristic-based. This skill uses Claude's judgment on your specific situation — e.g., "you have 12 stale `node_modules` but 3 of them are under git worktrees that share a pnpm store, so deleting those won't actually free space." Raw tools can't reason about context like that.

It's also fully transparent: every command is shown before running, and there's no background phoning-home or paid unlock.

## What's in the skill

```
disk-cleanup/
├── SKILL.md                        # Claude's instructions: when to trigger + workflow
└── scripts/
    ├── scan_dev_hotspots.sh        # Fast check of ~20 known big-ticket dev locations
    ├── find_large_files.py         # Top-N largest files, with progress reporting
    └── find_stale_large.py         # Large + stale files/dirs (mtime-based)
```

### `scan_dev_hotspots.sh`
Read-only scan of specific known disk hogs. Does not walk your whole disk — just checks paths like `~/Library/Developer/Xcode/DerivedData`, `~/.gradle`, `~/.npm`, all `node_modules` in home, all Rust `target/` dirs, Docker containers, APFS local snapshots, etc. Typically finishes in 30 seconds to 2 minutes depending on how many `node_modules` you have.

Sample output:
```
=== Xcode / iOS dev ===
  12G         Xcode DerivedData (~/Library/Developer/Xcode/DerivedData)
  18G         CoreSimulator devices (~/Library/Developer/CoreSimulator/Devices)

=== Package manager caches ===
  3.2G        npm cache (~/.npm)
  1.8G        Homebrew cache (~/Library/Caches/Homebrew)

=== node_modules across home (this may take a moment) ===
  28.4G       47 node_modules directories totaling
```

### `find_large_files.py`
Walks the whole home dir (or any path you pass) and returns the top N biggest files. Uses `os.scandir` (faster than shelling out to `find | du`), handles permission errors gracefully, includes hidden files by default, and prints progress every 5 seconds so you know it's alive.

```bash
python3 scripts/find_large_files.py ~ --top 50 --min-size 100M
```

### `find_stale_large.py`
The most useful scanner. Finds items that are **both large AND haven't been touched in months** — the highest-confidence "safe to delete" signal, because you've demonstrably not needed them.

Two modes:
- `--mode files` — individual stale files
- `--mode dirs` — stale project-like directories (`node_modules`, `target/`, `.venv`, `build/`, `dist/`, `.next`, `.gradle`, etc.)

```bash
# Files >100 MB not modified in 6+ months
python3 scripts/find_stale_large.py ~ --mode files --min-size 100M --min-age 6m

# Stale node_modules / target / build dirs >500 MB untouched in a year
python3 scripts/find_stale_large.py ~ --mode dirs --min-size 500M --min-age 1y

# Both in one pass
python3 scripts/find_stale_large.py ~ --mode both --min-size 500M --min-age 9m
```

Two correctness details worth knowing:

1. **Uses `mtime`, not `atime`.** APFS mounts with `noatime` on modern macOS, so access time is effectively broken — reading a file doesn't update it. `mtime` (modification time) is the reliable signal.
2. **For directories, uses the newest `mtime` of any file inside**, not the directory's own `mtime`. A directory's `mtime` only changes when entries are added or removed, which is a bad proxy for "is anything in here still being used."

## How Claude uses staleness in its recommendations

When Claude presents findings, it uses age as a confidence signal:
- A 2-year-old 8 GB zip in `~/Downloads` → 🟢 high-confidence safe
- A `node_modules` you touched last week → 🟡 stays in review tier even if huge
- Something Claude doesn't recognize → 🟡 always review, regardless of age

You'll see age alongside size in the output so you can sanity-check Claude's tier assignments.

## Safety model

- **No deletions without per-category confirmation.** Claude shows the exact commands before running anything destructive.
- **Prefers `trash` over `rm -rf`.** If `trash` (from `brew install trash`) is installed, items go to the Trash and are recoverable. Otherwise Claude warns you before using `rm`.
- **Never touches `/System`, `/private`, `/Volumes`**, or anything inside an active app's data container without flagging it as 🔴.
- **One category at a time.** Reclaim bytes are reported after each step so you can stop whenever you've freed enough.

## macOS-specific things it knows about

- **APFS local Time Machine snapshots** — often 10–50 GB of invisible "System Data", checked via `tmutil listlocalsnapshots /`.
- **iCloud-optimized files** — sizes in `~/Library/Mobile Documents` can be misleading (stubs vs. local copies).
- **Full Disk Access** — if scans come back suspiciously empty in system-ish locations, the skill will tell you to grant Terminal Full Disk Access in System Settings.
- **Git worktrees + `node_modules`** — checks whether parallel worktrees are duplicating `node_modules` (real directories) or sharing (symlinks / pnpm global store) before recommending deletion. The fix differs depending on which situation you're in.

## Installation

The skill lives in `~/.claude/skills/disk-cleanup/` (or wherever you keep your Claude Code skills). Once it's in place, Claude Code will auto-select it whenever you mention running out of disk space, finding large files, cleaning up your Mac, etc.

No Python dependencies beyond the standard library. Scripts are executable (`chmod +x scripts/*`).

## Running it

Just talk to Claude Code naturally:
- "my disk is almost full"
- "find large files on my laptop"
- "help me clean up space, especially old node_modules"
- "what's eating my disk — I have only 8 GB left"

Claude will pick up the skill, run the preflight, tell you roughly how long the deeper scan will take, and work through the phases with you.

## Tuning thresholds

Defaults are chosen for a dev laptop in active use. If you want to adjust:

- **Aggressive** (very full disk): `--min-age 3m --min-size 50M`
- **Default**: `--min-age 6m --min-size 100M` for files, `--min-age 1y --min-size 500M` for dirs
- **Conservative**: `--min-age 1y --min-size 500M`

You can also just tell Claude in plain English ("be more aggressive" / "only show me stuff untouched in over a year") and it'll adjust the flags.
