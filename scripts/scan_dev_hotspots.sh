#!/usr/bin/env bash
# scan_dev_hotspots.sh — check the known big-ticket dev caches and report sizes.
# Fast: only checks specific paths, doesn't walk the whole disk.
# Safe: read-only, never deletes anything.

set -u

HOME_DIR="${HOME}"

# Report a path with its size if it exists. Size 0 rows are omitted.
report() {
  local label="$1"
  local path="$2"
  if [ -e "$path" ]; then
    # -s: total, -h: human-readable. stderr swallowed to hide permission noise.
    local size
    size=$(du -sh "$path" 2>/dev/null | awk '{print $1}')
    if [ -n "$size" ] && [ "$size" != "0B" ] && [ "$size" != "4.0K" ]; then
      printf "  %-10s  %s\n" "$size" "$label ($path)"
    fi
  fi
}

# Sum a glob pattern and report total + count
report_glob() {
  local label="$1"
  local pattern="$2"
  # shellcheck disable=SC2086
  local matches
  matches=$(eval "ls -d $pattern 2>/dev/null" || true)
  if [ -z "$matches" ]; then return; fi
  local count
  count=$(echo "$matches" | wc -l | tr -d ' ')
  local total
  total=$(echo "$matches" | xargs du -sh 2>/dev/null | awk '{sum+=$1; unit=$2} END {print sum}')
  # Fallback to summed bytes if above is unreliable
  local bytes
  bytes=$(echo "$matches" | xargs du -sk 2>/dev/null | awk '{sum+=$1} END {print sum}')
  if [ -n "$bytes" ] && [ "$bytes" -gt 0 ]; then
    local gb
    gb=$(awk "BEGIN {printf \"%.1f\", $bytes/1024/1024}")
    printf "  %-10s  %s (%d locations)\n" "${gb}G" "$label" "$count"
  fi
}

echo
echo "=== Disk overview ==="
df -h / 2>/dev/null | awk 'NR==1 || NR==2'

echo
echo "=== Top-level home breakdown (incl. hidden) ==="
du -sh -d 1 "$HOME_DIR"/.[!.]* "$HOME_DIR"/* 2>/dev/null | sort -rh | head -15

echo
echo "=== Xcode / iOS dev ==="
report "Xcode DerivedData"        "$HOME_DIR/Library/Developer/Xcode/DerivedData"
report "Xcode Archives"           "$HOME_DIR/Library/Developer/Xcode/Archives"
report "iOS DeviceSupport"        "$HOME_DIR/Library/Developer/Xcode/iOS DeviceSupport"
report "watchOS DeviceSupport"    "$HOME_DIR/Library/Developer/Xcode/watchOS DeviceSupport"
report "CoreSimulator devices"    "$HOME_DIR/Library/Developer/CoreSimulator/Devices"
report "CoreSimulator caches"     "$HOME_DIR/Library/Developer/CoreSimulator/Caches"
report "Xcode caches"             "$HOME_DIR/Library/Caches/com.apple.dt.Xcode"

echo
echo "=== Android dev ==="
report "Android SDK"              "$HOME_DIR/Library/Android/sdk"
report "Android AVDs"             "$HOME_DIR/.android/avd"
report "Gradle cache"             "$HOME_DIR/.gradle"
report "Android Studio caches"    "$HOME_DIR/Library/Caches/Google/AndroidStudio"*

echo
echo "=== Package manager caches ==="
report "npm cache"                "$HOME_DIR/.npm"
report "yarn cache"               "$HOME_DIR/.yarn"
report "pnpm store"               "$HOME_DIR/.pnpm-store"
report "Homebrew cache"           "$HOME_DIR/Library/Caches/Homebrew"
report "pip cache"                "$HOME_DIR/Library/Caches/pip"
report "pip cache (XDG)"          "$HOME_DIR/.cache/pip"
report "cargo registry"           "$HOME_DIR/.cargo/registry"
report "cargo git"                "$HOME_DIR/.cargo/git"
report "rustup toolchains"        "$HOME_DIR/.rustup"
report "go mod cache"             "$HOME_DIR/go/pkg/mod"
report "Ruby gems"                "$HOME_DIR/.gem"

echo
echo "=== node_modules across home (this may take a moment) ==="
# Use -prune to not descend into a node_modules once found
# stderr suppressed for permission errors
nm_total_kb=0
nm_count=0
while IFS= read -r dir; do
  sz=$(du -sk "$dir" 2>/dev/null | awk '{print $1}')
  if [ -n "$sz" ]; then
    nm_total_kb=$((nm_total_kb + sz))
    nm_count=$((nm_count + 1))
  fi
done < <(find "$HOME_DIR" -type d -name node_modules -prune 2>/dev/null)
if [ "$nm_count" -gt 0 ]; then
  gb=$(awk "BEGIN {printf \"%.1f\", $nm_total_kb/1024/1024}")
  printf "  %-10s  %d node_modules directories totaling\n" "${gb}G" "$nm_count"
  echo "  (run: find \"$HOME_DIR\" -type d -name node_modules -prune -exec du -sh {} + | sort -rh | head -10)"
  echo "  to see the biggest individually"
fi

echo
echo "=== Rust target/ dirs ==="
rust_total_kb=0
rust_count=0
while IFS= read -r dir; do
  parent=$(dirname "$dir")
  # Only count target/ dirs that look like Rust projects (have Cargo.toml)
  if [ -f "$parent/Cargo.toml" ]; then
    sz=$(du -sk "$dir" 2>/dev/null | awk '{print $1}')
    if [ -n "$sz" ]; then
      rust_total_kb=$((rust_total_kb + sz))
      rust_count=$((rust_count + 1))
    fi
  fi
done < <(find "$HOME_DIR" -type d -name target -prune 2>/dev/null)
if [ "$rust_count" -gt 0 ]; then
  gb=$(awk "BEGIN {printf \"%.1f\", $rust_total_kb/1024/1024}")
  printf "  %-10s  %d Rust target/ directories totaling\n" "${gb}G" "$rust_count"
fi

echo
echo "=== Big app caches & containers ==="
report "Docker"                   "$HOME_DIR/Library/Containers/com.docker.docker"
report "Slack"                    "$HOME_DIR/Library/Application Support/Slack"
report "Discord"                  "$HOME_DIR/Library/Application Support/discord"
report "Spotify"                  "$HOME_DIR/Library/Application Support/Spotify"
report "Chrome profile"           "$HOME_DIR/Library/Application Support/Google/Chrome"
report "Arc"                      "$HOME_DIR/Library/Application Support/Arc"
report "VSCode"                   "$HOME_DIR/Library/Application Support/Code"
report "Cursor"                   "$HOME_DIR/Library/Application Support/Cursor"
report "Zoom"                     "$HOME_DIR/Library/Application Support/zoom.us"
report "General caches"           "$HOME_DIR/Library/Caches"
report "Mail"                     "$HOME_DIR/Library/Mail"
report "Messages"                 "$HOME_DIR/Library/Messages"

echo
echo "=== Downloads, Trash, iOS backups ==="
report "Downloads"                "$HOME_DIR/Downloads"
report "Trash"                    "$HOME_DIR/.Trash"
report "iOS device backups"       "$HOME_DIR/Library/Application Support/MobileSync/Backup"

echo
echo "=== APFS local snapshots ==="
# These can eat tens of GB and aren't visible in Finder
if command -v tmutil >/dev/null 2>&1; then
  snapshots=$(tmutil listlocalsnapshots / 2>/dev/null | grep -c "com.apple" || true)
  if [ "${snapshots:-0}" -gt 0 ]; then
    echo "  Found $snapshots local Time Machine snapshot(s):"
    tmutil listlocalsnapshots / 2>/dev/null | sed 's/^/    /'
    echo "  (delete with: tmutil deletelocalsnapshots <name>)"
  else
    echo "  No local snapshots"
  fi
fi

echo
echo "=== Tool availability ==="
if command -v trash >/dev/null 2>&1; then
  echo "  ✓ 'trash' installed (safer than rm — sends to Trash)"
else
  echo "  ✗ 'trash' not installed. Install with: brew install trash"
fi
if command -v brew >/dev/null 2>&1; then
  echo "  ✓ Homebrew available"
fi
if command -v docker >/dev/null 2>&1; then
  echo "  ✓ Docker CLI available (can run: docker system prune -a)"
fi

echo
echo "Scan complete."
