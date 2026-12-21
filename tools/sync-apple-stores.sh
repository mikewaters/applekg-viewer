#!/bin/bash
# sync-apple-stores.sh: copy Apple's on-device knowledge stores into this
# project so they can be parsed without Full Disk Access.
#
# Run it from a terminal app that has Full Disk Access
# (System Settings > Privacy & Security > Full Disk Access).
#
# Safety:
#   * Sources are only ever read. Files are copied with `ditto`; nothing here
#     opens an Apple database with sqlite, so no -wal/-shm file is touched.
#   * A SQLite database is copied together with its -wal and -shm sidecars,
#     in one pass, so the copy can be checkpointed later (on the copy only).
#   * The copy holds personal data. It is created mode 700 and lives under
#     data/, which is git-ignored.
#   * There is ONE live copy, <dest>/current. Every run replaces just the
#     groups it syncs, as a whole (so files Apple deleted disappear too), and
#     leaves every other group as it was. Running the script again, with any
#     flags, never makes a second copy of a store. A group that cannot be read
#     this time (no Full Disk Access, not run with sudo) keeps its last copy.
#   * Point-in-time copies are made only on request, with --backup.
#
# Usage:
#   tools/sync-apple-stores.sh [--dry-run] [--groups a,b,c] [--all]
#                              [--system] [--max-mb N] [--dest DIR]
#   tools/sync-apple-stores.sh --backup
#
#   --dry-run    list what would be copied, with sizes, and copy nothing
#   --groups     comma-separated groups to copy (default: the default set)
#   --all        add the optional groups (contacts, calendar)
#   --system     add root-only stores under /private/var/db (run with sudo)
#   --max-mb     skip files larger than this many MiB (default 4096)
#   --dest       parent folder of the live copy (default: <project>/data/snapshots)
#   --backup     copy the live copy to <dest>/../backups/<UTC timestamp>
#                and exit (reads nothing from Apple's stores)
#   --list       print the groups and exit
#
# Output: <dest>/current/<group>/<path relative to the group root>, plus
#         manifest.tsv (every group), snapshot.txt (when each group was last
#         synced) and errors.log (this run) in <dest>/current.
set -u

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# When run under sudo, read the invoking user's home, and hand files back to them.
if [ -n "${SUDO_USER:-}" ] && [ "$(id -u)" = "0" ]; then
  USER_HOME="$(dscl . -read "/Users/$SUDO_USER" NFSHomeDirectory | awk '{print $2}')"
  OWNER="$SUDO_USER"
else
  USER_HOME="$HOME"
  OWNER=""
fi
USER_TMP="$(getconf DARWIN_USER_DIR 2>/dev/null || true)"

DEFAULT_GROUPS="intelligence_platform biome knowledge suggestions portrait siri screentime photos"
OPTIONAL_GROUPS="contacts calendar"
SYSTEM_GROUPS="coreduet_system biome_system"

# group -> "root<TAB>find name pattern (or *)<TAB>description"
# A root may contain a shell glob; every match becomes its own sub-folder.
group_spec() {
  case "$1" in
    intelligence_platform) printf '%s\t%s\t%s\n' "$USER_HOME/Library/IntelligencePlatform" '*' 'Knowledge graph (graph.db, ontology.db) and Artifacts/*.db' ;;
    biome)                 printf '%s\t%s\t%s\n' "$USER_HOME/Library/Biome" '*' 'Biome SEGB event streams and sync.db' ;;
    knowledge)             printf '%s\t%s\t%s\n' "$USER_HOME/Library/Application Support/Knowledge" '*' 'CoreDuet knowledgeC.db (per-user)' ;;
    suggestions)           printf '%s\t%s\t%s\n' "$USER_HOME/Library/Suggestions" '*' 'Siri Suggestions (snippets, entities)' ;;
    portrait)              printf '%s\t%s\t%s\n' "$USER_HOME/Library/PersonalizationPortrait" '*' 'PersonalizationPortrait topics and named entities' ;;
    siri)                  printf '%s\t%s\t%s\n' "$USER_HOME/Library/Assistant" '*' 'Siri analytics and vocabulary' ;;
    screentime)            printf '%s\t%s\t%s\n' "$USER_HOME/Library/Group Containers/group.com.apple.ScreenTime" '*' 'Screen Time group container' ;;
    screentime_agent)      printf '%s\t%s\t%s\n' "${USER_TMP%/}/com.apple.ScreenTimeAgent" '*' 'ScreenTimeAgent store (RMAdminStore)' ;;
    photos)                printf '%s\t%s\t%s\n' "$USER_HOME/Pictures/*.photoslibrary/database" 'Photos.sqlite*' 'Photos library database (people, faces)' ;;
    contacts)              printf '%s\t%s\t%s\n' "$USER_HOME/Library/Application Support/AddressBook" '*.abcddb*' 'Contacts (AddressBook) databases' ;;
    calendar)              printf '%s\t%s\t%s\n' "$USER_HOME/Library/Group Containers/group.com.apple.calendar" 'Calendar.sqlitedb*' 'Calendar database' ;;
    coreduet_system)       printf '%s\t%s\t%s\n' "/private/var/db/CoreDuet" '*' 'System CoreDuet: knowledgeC, People/interactionC (root only)' ;;
    biome_system)          printf '%s\t%s\t%s\n' "/private/var/db/biome" '*' 'System Biome streams (root only)' ;;
    *) return 1 ;;
  esac
}
DEFAULT_GROUPS="$DEFAULT_GROUPS screentime_agent"

DRY_RUN=0
BACKUP=0
GROUPS_ARG=""
WITH_ALL=0
WITH_SYSTEM=0
MAX_MB=4096
DEST="$PROJECT_ROOT/data/snapshots"

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --backup) BACKUP=1 ;;
    --groups) GROUPS_ARG="${2:-}"; shift ;;
    --all) WITH_ALL=1 ;;
    --system) WITH_SYSTEM=1 ;;
    --max-mb) MAX_MB="${2:-}"; shift ;;
    --dest) DEST="${2:-}"; shift ;;
    --list)
      for g in $DEFAULT_GROUPS $OPTIONAL_GROUPS $SYSTEM_GROUPS; do
        printf '%-22s %s\n' "$g" "$(group_spec "$g" | cut -f3)"
      done
      exit 0 ;;
    -h|--help) sed -n '2,42p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LIVE="$DEST/current"
BACKUPS="$(dirname "$DEST")/backups"   # data/backups by default

if [ "$BACKUP" = 1 ]; then
  [ -d "$LIVE" ] || { echo "nothing to back up: $LIVE does not exist" >&2; exit 1; }
  umask 077
  mkdir -p "$BACKUPS"
  ditto "$LIVE" "$BACKUPS/$STAMP" || { echo "backup failed" >&2; exit 1; }
  [ -n "$OWNER" ] && chown -R "$OWNER" "$BACKUPS"
  echo "Backup: $BACKUPS/$STAMP ($(du -sh "$BACKUPS/$STAMP" | cut -f1))"
  exit 0
fi

if [ -n "$GROUPS_ARG" ]; then
  GROUPS_LIST="$(echo "$GROUPS_ARG" | tr ',' ' ')"
else
  GROUPS_LIST="$DEFAULT_GROUPS"
  [ "$WITH_ALL" = 1 ] && GROUPS_LIST="$GROUPS_LIST $OPTIONAL_GROUPS"
  [ "$WITH_SYSTEM" = 1 ] && GROUPS_LIST="$GROUPS_LIST $SYSTEM_GROUPS"
fi

# Probe access: IntelligencePlatform is TCC-protected, so it is a good canary.
if ! /bin/ls "$USER_HOME/Library/IntelligencePlatform" >/dev/null 2>&1; then
  echo "warning: cannot read ~/Library/IntelligencePlatform." >&2
  echo "         Give this terminal app Full Disk Access, restart it, and run again." >&2
  echo "         Continuing; protected groups will be logged as errors." >&2
fi

MAX_BYTES=$((MAX_MB * 1024 * 1024))
# Each group is copied into a staging folder first and swapped in only when
# its copy is complete, so an interrupted run never leaves half a group.
STAGE="$LIVE/.incoming-$STAMP"
GROUPS_META="$LIVE/.groups"

if [ "$DRY_RUN" = 0 ]; then
  umask 077
  mkdir -p "$STAGE" "$GROUPS_META" || { echo "cannot create $STAGE" >&2; exit 1; }
  trap 'rm -rf "$STAGE"' EXIT
  ERRORS="$LIVE/errors.log"
  : > "$ERRORS"
fi

total_files=0
total_bytes=0
skipped=0
failed=0

human() { awk -v b="$1" 'BEGIN{ split("B KiB MiB GiB TiB",u," "); i=1; while (b>=1024 && i<5){b/=1024;i++}; printf "%.1f %s", b, u[i] }'; }

copy_root() {  # group root_dir pattern sub
  local group="$1" root="$2" pattern="$3" sub="$4"
  local gbytes=0 gfiles=0
  if [ ! -e "$root" ]; then
    echo "  $group: not present (or hidden by privacy controls): $root"
    [ "$DRY_RUN" = 0 ] && echo "$group	missing	$root" >> "$ERRORS"
    return
  fi
  if ! /bin/ls "$root" >/dev/null 2>&1; then
    echo "  $group: permission denied: $root"
    [ "$DRY_RUN" = 0 ] && echo "$group	denied	$root" >> "$ERRORS"
    failed=$((failed + 1))
    return
  fi
  readable=1
  # -type f only: symlinks and sockets are not followed or copied.
  while IFS= read -r -d '' f; do
    local rel="${f#"$root"/}"
    local size mtime
    size=$(stat -f %z "$f" 2>/dev/null || echo 0)
    mtime=$(stat -f %m "$f" 2>/dev/null || echo 0)
    if [ "$size" -gt "$MAX_BYTES" ]; then
      skipped=$((skipped + 1))
      [ "$DRY_RUN" = 1 ] && echo "    skip (>${MAX_MB} MiB) $rel ($(human "$size"))"
      [ "$DRY_RUN" = 0 ] && printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$group" "$sub$rel" "$size" "$mtime" "skipped_too_large" "$f" >> "$STAGE/$group.tsv"
      continue
    fi
    gfiles=$((gfiles + 1)); gbytes=$((gbytes + size))
    if [ "$DRY_RUN" = 0 ]; then
      local out="$STAGE/$group/$sub$rel"
      mkdir -p "$(dirname "$out")"
      if ditto --norsrc --noextattr --noacl "$f" "$out" 2>>"$ERRORS"; then
        printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$group" "$sub$rel" "$size" "$mtime" "copied" "$f" >> "$STAGE/$group.tsv"
      else
        failed=$((failed + 1))
        printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$group" "$sub$rel" "$size" "$mtime" "failed" "$f" >> "$STAGE/$group.tsv"
      fi
    fi
  done < <(find "$root" -type f -name "$pattern" -print0 2>>"${ERRORS:-/dev/null}")
  total_files=$((total_files + gfiles)); total_bytes=$((total_bytes + gbytes))
  echo "  $group: $gfiles files, $(human "$gbytes")  <- $root"
}

# Swap a fully staged group into the live copy, replacing its previous copy.
commit_group() {  # group
  local g="$1"
  case "$g" in ''|*[!a-z_]*) echo "bad group name: $g" >&2; return 1 ;; esac
  mkdir -p "$STAGE/$g"
  [ -f "$STAGE/$g.tsv" ] || : > "$STAGE/$g.tsv"
  rm -rf "${LIVE:?}/$g"
  mv "$STAGE/$g" "$LIVE/$g"
  mv "$STAGE/$g.tsv" "$GROUPS_META/$g.tsv"
  echo "$STAMP" > "$GROUPS_META/$g.synced"
}

echo "Apple store sync: $([ "$DRY_RUN" = 1 ] && echo 'DRY RUN, nothing copied' || echo "updating $LIVE")"
for g in $GROUPS_LIST; do
  spec="$(group_spec "$g")" || { echo "unknown group: $g (see --list)" >&2; continue; }
  readable=0
  root_glob="$(printf '%s' "$spec" | cut -f1)"
  pattern="$(printf '%s' "$spec" | cut -f2)"
  case "$root_glob" in
    *'*'*)
      # Expand the glob; each match is copied under its own folder name.
      matched=0
      for r in $root_glob; do
        [ -e "$r" ] || continue
        matched=1
        parent="$(basename "$(dirname "$r")")"
        copy_root "$g" "$r" "$pattern" "$parent/"
      done 2>/dev/null
      [ "$matched" = 0 ] && echo "  $g: no match for $root_glob"
      ;;
    *) copy_root "$g" "$root_glob" "$pattern" "" ;;
  esac
  if [ "$DRY_RUN" = 0 ]; then
    if [ "$readable" = 1 ]; then
      commit_group "$g" && echo "    replaced the live copy of $g"
    elif [ -d "$LIVE/$g" ]; then
      echo "    could not read $g this time; kept the copy from $(cat "$GROUPS_META/$g.synced" 2>/dev/null || echo 'an earlier run')"
    fi
  fi
done

echo "Total: $total_files files, $(human "$total_bytes"); skipped $skipped too large; $failed failures."

if [ "$DRY_RUN" = 0 ]; then
  # Rebuild the combined manifest and snapshot.txt from every group present.
  MANIFEST="$LIVE/manifest.tsv"
  printf 'group\trelpath\tbytes\tmtime_epoch\tstatus\tsource\n' > "$MANIFEST"
  present=""
  for m in "$GROUPS_META"/*.tsv; do
    [ -e "$m" ] || continue
    g="$(basename "$m" .tsv)"
    [ -d "$LIVE/$g" ] || continue
    cat "$m" >> "$MANIFEST"
    present="$present $g"
  done
  {
    echo "created_utc=$STAMP"
    echo "host_os=$(sw_vers -productVersion) ($(sw_vers -buildVersion))"
    echo "hardware=$(sysctl -n hw.model 2>/dev/null)"
    echo "groups=${present# }"
    echo "max_mb=$MAX_MB"
    echo "user_home=$USER_HOME"
    for g in $present; do echo "synced.$g=$(cat "$GROUPS_META/$g.synced")"; done
  } > "$LIVE/snapshot.txt"
  rm -rf "$STAGE"
  [ -n "$OWNER" ] && chown -R "$OWNER" "$LIVE"
  ln -sfn current "$DEST/latest"
  [ -n "$OWNER" ] && chown -h "$OWNER" "$DEST/latest"
  echo "Live copy: $LIVE"
  echo "Manifest:  $MANIFEST"
  [ -s "$ERRORS" ] && echo "Errors:    $ERRORS ($(wc -l < "$ERRORS" | tr -d ' ') lines)"
  old="$(cd "$DEST" && ls -d *T*Z 2>/dev/null | tr '\n' ' ')"
  if [ -n "$old" ]; then
    echo "Note: older timestamped snapshots are still in $DEST: $old"
    echo "      They copy the same stores again. Move them to $BACKUPS, or delete them."
  fi
fi
