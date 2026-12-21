#!/bin/bash
# PreToolUse hook (Bash): keep Claude from reading personal data directly.
#
# Mike's rule: whole Apple data stores must not pass through the model API.
# Claude may see schema and small, masked samples, only via the capped
# applekg commands (see src/applekg/redact.py). This hook denies any shell
# command that touches the snapshot/working data, the DuckDB store, Apple's
# original store folders, or the applekg library from inline code, unless the
# command is exactly one of the allowed applekg/just commands, with no
# pipes, redirects, substitutions or chaining.
#
# Input: hook JSON on stdin. Output: a deny decision as JSON, or nothing.
set -u

cmd="$(/opt/homebrew/bin/jq -r '.tool_input.command // ""' 2>/dev/null || true)"
[ -z "$cmd" ] && exit 0

sensitive_re='(^|[^A-Za-z0-9_.-])data(/|$|[[:space:]"'"'"'])|\.duckdb|/snapshots(/|$)|Library/(IntelligencePlatform|Biome|Suggestions|PersonalizationPortrait|Assistant|Application Support/Knowledge|Application Support/AddressBook|Group Containers/group\.com\.apple\.(ScreenTime|calendar))|\.photoslibrary|CoreDuet|/var/db/biome|ScreenTimeAgent|(import|from)[[:space:]]+applekg|applekg\.(snapshot|store|graph|segb|redact|inventory|protobuf|sqlite_introspect)'

if ! printf '%s' "$cmd" | grep -Eq "$sensitive_re"; then
  exit 0
fi

# Allowed: one plain command, no shell metacharacters.
allowed_re='^[[:space:]]*(uv run applekg (snapshots|inventory|ingest|graph|peek|peek-stream|peek-set|schema|stats|segb)|just (inventory|ingest|graph|test|sync-dry-run|peek|peek-stream|peek-set|schema|stats)|tools/sync-apple-stores\.sh|uv run pytest)([[:space:]]|$)'
if printf '%s' "$cmd" | grep -Eq "$allowed_re" && ! printf '%s' "$cmd" | grep -q '[;&|<>`$]'; then
  exit 0
fi

reason="Blocked by tools/guard-data-access.sh: this command touches personal data (data/, the DuckDB store, Apple's store folders, or applekg internals). Use the capped, masked commands instead: uv run applekg inventory | peek DB [TABLE] | peek-stream STREAM | segb FILE | graph | ingest, as one plain command with no pipes or redirects. Mike can run anything else himself."
/opt/homebrew/bin/jq -n --arg r "$reason" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $r}}'
exit 0
