---
name: disk-cleanup
description: Intelligently find and clean up large files and wasted disk space on macOS. Use whenever the user mentions running out of disk space, low storage, "disk almost full", "System Data" bloat, freeing up space, finding large files, finding stale/old/unused files, or wanting to clean up their Mac/laptop. Especially useful for developers with Xcode, Android Studio, Docker, node_modules, or git worktrees eating disk. This skill runs a fast preflight scan first to estimate how long a full scan will take, communicates timing expectations clearly to the user, uses file age (mtime) to identify stale content that's safe to delete, categorizes findings intelligently, and never deletes anything without explicit confirmation.
---

# Disk Cleanup (macOS)

Help the user reclaim disk space through a **staged, transparent, safety-first** workflow. Never delete anything without explicit user confirmation for that specific deletion.

## Operating principles

1. **Transparency about time.** Scans can take from seconds to 30+ minutes depending on disk size and file count. Always run the fast preflight first and tell the user the estimated time before starting anything slower.
2. **Staged scanning.** Start fast and cheap. Go deeper only where the preflight points.
3. **Categorize, don't just list.** Raw `du` output is overwhelming. Group findings into categories (Developer caches, Media, Downloads, App data, System snapshots, Duplicates, Hidden files) with estimated reclaim per category.
4. **Risk tiers on every suggestion.**
   - 🟢 **Safe**: regenerable caches, build artifacts, trash, old downloads the user can clearly identify
   - 🟡 **Review**: large files the user should eyeball first (personal media, project folders)
   - 🔴 **Don't touch**: system files, anything inside `/System`, `/private`, active app containers with user data
5. **Use `trash` over `rm` when available.** Falls back to `rm -rf` only with explicit confirmation. Check with `command -v trash`; suggest `brew install trash` if missing and the user has Homebrew.
6. **Cover hidden files.** `du`/`find` skip dotfiles by default unless you tell them not to. Always include hidden dirs in scans (`~/Library`, `~/.cache`, `~/.npm`, `~/.cargo`, `~/.rustup`, `~/.gradle`, `~/Library/Caches`, etc.).

## Workflow

### Phase 1 — Preflight (target: under 30 seconds)

Run these first, in order, and report results to the user:

```bash
# 1. Overall disk usage
df -h /

# 2. Top-level breakdown of home directory (one level deep, includes hidden)
du -sh -d 1 ~/.[!.]* ~/* 2>/dev/null | sort -rh | head -20

# 3. Count files in home to estimate full scan time
find ~ -type f 2>/dev/null | wc -l
```

Use the file count to estimate full scan time: roughly **1 minute per 500k files** on an SSD, more on spinning disks or iCloud-synced dirs. You'll reference this estimate when offering Phase 2 options.

### Phase 2 — Recommended first step: scan developer hotspots

**After preflight, default recommendation is the developer-hotspots scan.** Present it to the user like this, then wait for their response:

> Based on the preflight, I'd suggest starting with a quick scan of known developer hotspots — this checks ~20 specific locations (Xcode caches, `node_modules`, package manager caches, APFS snapshots, etc.) that are responsible for the vast majority of "System Data" bloat on dev laptops. It's read-only, finishes in 30 seconds to 2 minutes, and usually surfaces 80% of the easy wins without having to walk the whole disk.
>
> Alternatives if you'd rather:
> - **Full largest-files scan** (~X minutes based on your file count) — useful if you've got weird non-dev files eating space (huge media, old VM images, etc.)
> - **Stale large files scan** (~X minutes) — finds big files and project dirs you haven't touched in 6+ months, highest confidence for "safe to delete"
>
> Want me to start with the hotspots scan?

Why hotspots is the default first step:
- **Deterministic and fast.** Checks specific paths instead of walking the whole disk.
- **High signal-to-noise.** Every path it checks is a known disk hog, so every result is actionable — no sifting through your personal photos.
- **Read-only and safe.** No deletions, no surprises.
- **Often sufficient.** For a developer laptop, this one scan typically accounts for most of the reclaimable space. You can go deeper afterward if needed.

Only skip to a different scan type if the user explicitly asks, or if the preflight reveals something odd (e.g., `~/Movies` or `~/Pictures` is the top consumer, in which case the hotspots scan won't help much and a large-files scan makes more sense).

#### Option A — Developer hotspots (recommended default, ~30s–2 min)

```bash
bash scripts/scan_dev_hotspots.sh
```

Checks the known-hog locations directly:
- `~/Library/Developer/Xcode/DerivedData`
- `~/Library/Developer/Xcode/iOS DeviceSupport`
- `~/Library/Developer/CoreSimulator`
- `~/Library/Android/sdk`, `~/.gradle`, `~/.android`
- `~/Library/Caches/*`
- `~/.npm`, `~/.yarn`, `~/.pnpm-store`, `~/.cache`, `~/.cargo`, `~/.rustup`
- All `node_modules` directories in home
- All Rust `target/` dirs
- Docker (`~/Library/Containers/com.docker.docker`) — skip if user says no Docker
- Homebrew cache (`$(brew --cache)` if brew installed)
- `~/Library/Application Support` heavy hitters
- APFS local snapshots

#### Option B — Largest files anywhere in home (1–5 min)

Useful when preflight suggests the issue isn't dev-related, or after hotspots if more reclaim is needed.

```bash
python3 scripts/find_large_files.py ~ --top 50 --min-size 100M
```

#### Option C — Large + stale files/dirs (1–5 min, best signal for "safe to delete")

Files that are both big AND haven't been touched in months are the highest-confidence cleanup candidates — the user clearly isn't using them. Use `mtime` (modification time), not `atime`, because APFS mounts with `noatime` on modern macOS so access time is effectively meaningless.

```bash
# Files >100 MB not modified in 6+ months
python3 scripts/find_stale_large.py ~ --mode files --min-size 100M --min-age 6m

# Project-like directories (node_modules, target/, .venv, build/, dist/, etc.)
# that are large and haven't been touched in a year — the classic "I forgot
# that repo existed" find.
python3 scripts/find_stale_large.py ~ --mode dirs --min-size 500M --min-age 1y

# Both reports in one pass
python3 scripts/find_stale_large.py ~ --mode both --min-size 500M --min-age 9m
```

Suggested starting thresholds:
- **Developer laptop in daily use**: `--min-age 6m --min-size 100M` for files, `--min-age 1y --min-size 500M` for dirs
- **Very full disk, be aggressive**: `--min-age 3m --min-size 50M`
- **Conservative / shared machine**: `--min-age 1y --min-size 500M`

For directories, the script uses the **newest mtime of any file inside** to judge staleness, not the directory's own mtime. A directory's mtime only updates when entries are added/removed, so it's not a good proxy for whether anything in there is still being used.

#### Option D — Full disk scan (5–30+ min, warn user explicitly)

Only if the user explicitly wants the most exhaustive option. Warn them first:
> A full scan of everything under your home dir will take approximately X minutes based on the preflight. You can keep using your laptop during the scan. Proceed?

### Typical recommended sequence

For a dev laptop with low disk space, a good default flow is:

1. **Preflight** — always
2. **Hotspots scan** — offered as the first recommended step
3. **Categorize hotspots findings and act on the 🟢 safe wins first** (Xcode DerivedData, package manager caches, Trash, APFS snapshots) — often frees 10–30 GB without risk
4. **If more reclaim needed**, run the stale-files scan (Option C) to find old personal files and forgotten project dirs
5. **Full disk scan (Option D)** only if still not enough

Communicate this sequence to the user so they understand why you're doing what you're doing, rather than jumping between scans arbitrarily.

### Phase 3 — Analyze and categorize

After scans finish, present findings grouped by category. For each category, give:
- Total size
- Top items inside
- Risk tier
- Concrete suggested action

**Use staleness to boost confidence in the "safe" tier.** A large file the user hasn't touched in a year is much higher-confidence "safe to delete" than one they modified last week. When presenting findings, always show the age alongside the size — it's the strongest signal for whether the user still cares about the file.

Example categorization:

> **🟢 Safe to clean (est. 18 GB)**
> - Xcode DerivedData: 12 GB — regenerated on next build
> - npm cache: 3 GB — `npm cache clean --force`
> - Homebrew cache: 2 GB — `brew cleanup -s`
> - Trash: 1 GB
>
> **🟡 Review first (est. 45 GB)**
> - `~/Downloads/old-project-archive.zip`: 8 GB — last modified 2 years ago
> - 12 stale `node_modules` dirs (untouched 1y+): 22 GB — safe to delete; recreate with `npm install` if you return
> - 3 Rust `target/` dirs (untouched 8m+): 9 GB — `cargo clean` or delete
> - iOS Simulator runtimes: 15 GB — keep the one matching your phone
>
> **🔴 Don't touch**
> - `~/Library/Application Support/Messages`: 6 GB (your Messages history — clean via Messages app, not manually)

### Phase 4 — Confirmed cleanup

For each category the user wants to act on:
1. Show exact commands before running
2. Prefer `trash` over `rm` for anything reversible
3. Run commands one category at a time
4. Report bytes reclaimed after each

**Never chain destructive commands without confirmation. Never use `rm -rf` on user data without saying what will be deleted and getting an explicit "yes".**

## Special case: git worktrees

If the scan finds multiple `node_modules` under git worktrees, check whether they're already shared before suggesting cleanup:

```bash
# For each worktree's node_modules, check if it's a symlink
for d in <worktree_paths>; do
  if [ -L "$d/node_modules" ]; then echo "SYMLINK: $d"; else echo "REAL: $d"; fi
done
```

- If they're **real directories** (not symlinks), they genuinely duplicate space. Suggest either (a) deleting `node_modules` in stale worktrees, or (b) using pnpm with `enableGlobalVirtualStore`, or (c) manually symlinking to a shared one (with caveat: some tools like Vite/Vitest have had issues with symlinked `node_modules`).
- If they're **symlinks** or using pnpm's content-addressable store, they're already sharing and deleting won't free much — tell the user.

## macOS-specific gotchas

- **`atime` is unreliable on APFS.** macOS mounts with `noatime` by default, so access time doesn't update on read and is effectively useless for "when was this last used". Use `mtime` (modification time) instead. For directories, aggregate by max mtime of contents — the directory's own mtime only changes when entries are added/removed.
- **APFS snapshots** (especially Time Machine local snapshots) can eat huge space and show up as "System Data". Check with `tmutil listlocalsnapshots /`. User can delete with `tmutil deletelocalsnapshots <snapshot>`.
- **iCloud-optimized files** appear to take space locally but may be stubs. Don't panic if sizes look weird in `~/Library/Mobile Documents`.
- **`/System`, `/private/var`, `/Volumes`**: never suggest touching these.
- **Full Disk Access**: if scans show zero results in common system dirs, Terminal may lack Full Disk Access. Tell the user to grant it in System Settings → Privacy & Security → Full Disk Access.
- **`du` reports allocated blocks**, not file sizes. Fine for relative comparison, but don't quote exact bytes as authoritative.

## Common disk hogs on macOS (reference checklist)

**Developer**
- Xcode DerivedData, iOS DeviceSupport, CoreSimulator devices (can be 20–100+ GB)
- Android SDK old platforms, AVDs, `.gradle` caches
- `node_modules`, `.next`, `.nuxt`, `dist`, `build` folders across projects
- Package manager caches: npm, yarn, pnpm, pip, cargo, go mod, Homebrew
- Docker images/volumes (if Docker installed)
- Rust `target/` directories — often huge

**General**
- `~/Downloads` — ancient DMGs, installers, zips
- `~/Movies`, `~/Pictures` — unsorted media
- `~/Library/Mail` — years of cached attachments
- `~/Library/Messages` — cached media from iMessage
- `~/Library/Containers/<app>` — orphaned app data after uninstall
- `~/Library/Application Support/<app>` — Slack, Discord, Teams, Spotify caches often multi-GB
- Browser caches (Chrome, Safari, Firefox, Arc)
- Photos library (check size, not individual files — it's a bundle)
- Trash (`~/.Trash`)
- APFS local snapshots

## Communication style

- Give time estimates **before** long operations, not after.
- If something takes longer than expected, note it and show what's currently scanning.
- Present findings in categories with running totals, not as one giant list.
- Always show the exact command that will delete something before running it.
- Celebrate reclaimed bytes after each step ("🎉 Freed 12.4 GB from Xcode DerivedData").
