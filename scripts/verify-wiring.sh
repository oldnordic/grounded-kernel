#!/usr/bin/env bash
# verify-wiring.sh — pre-commit-class gate against the "Disconnected Island"
# trap: a src/**/*.rs file that exists, even compiles standalone, but is
# never `mod`-declared (directly or transitively) from a production entry
# point, so it never actually ships.
#
# For every NEW (staged, added) src/**/*.rs file, walks `mod X;`
# declarations from the repo's production entry points and fails, listing
# orphans, if any new file isn't reachable.
#
# Usage:   scripts/verify-wiring.sh [repo_root]
# Config:  VERIFY_WIRING_ENTRY_POINTS="src/lib.rs src/bin/foo.rs" (space
#          separated, relative to repo_root) overrides the default entry
#          points: src/lib.rs, src/main.rs, src/bin/*.rs
set -euo pipefail

REPO_ROOT="${1:-$(git rev-parse --show-toplevel)}"
cd "$REPO_ROOT"

if [[ -n "${VERIFY_WIRING_ENTRY_POINTS:-}" ]]; then
    read -r -a ROOTS <<< "$VERIFY_WIRING_ENTRY_POINTS"
else
    ROOTS=()
    [[ -f src/lib.rs ]] && ROOTS+=("src/lib.rs")
    [[ -f src/main.rs ]] && ROOTS+=("src/main.rs")
    if [[ -d src/bin ]]; then
        for f in src/bin/*.rs; do
            [[ -f "$f" ]] && ROOTS+=("$f")
        done
    fi
fi

mapfile -t NEW_FILES < <(git diff --cached --diff-filter=A --name-only -- src/ 2>/dev/null | grep '\.rs$' || true)

if [[ ${#NEW_FILES[@]} -eq 0 ]]; then
    echo "verify-wiring: no new src/**/*.rs files staged. Nothing to check."
    exit 0
fi

if [[ ${#ROOTS[@]} -eq 0 ]]; then
    echo "verify-wiring: FAIL — new src/**/*.rs file(s) staged but no production entry point found (src/lib.rs, src/main.rs, src/bin/*.rs)." >&2
    printf '  - %s\n' "${NEW_FILES[@]}" >&2
    exit 1
fi

# BFS over `mod X;` declarations, starting from the entry points. Each entry
# point is itself a crate root (a src/bin/*.rs file is its own binary crate
# root in real Cargo), so its submodules resolve as siblings; any other
# file's submodules nest under parent_dir/stem/, matching real Rust module
# resolution.
declare -A REACHABLE
QUEUE=("${ROOTS[@]}")
while [[ ${#QUEUE[@]} -gt 0 ]]; do
    current="${QUEUE[0]}"
    QUEUE=("${QUEUE[@]:1}")
    [[ -n "${REACHABLE[$current]:-}" ]] && continue
    REACHABLE[$current]=1
    [[ -f "$current" ]] || continue

    base_name="$(basename "$current")"
    is_root=0
    if [[ "$base_name" == "lib.rs" || "$base_name" == "main.rs" || "$base_name" == "mod.rs" ]]; then
        is_root=1
    else
        for r in "${ROOTS[@]}"; do
            [[ "$r" == "$current" ]] && is_root=1 && break
        done
    fi

    parent_dir="$(dirname "$current")"
    if [[ "$is_root" -eq 1 ]]; then
        mod_dir="$parent_dir"
    else
        mod_dir="$parent_dir/${base_name%.rs}"
    fi

    while IFS= read -r mod_name; do
        [[ -z "$mod_name" ]] && continue
        for cand in "$mod_dir/$mod_name.rs" "$mod_dir/$mod_name/mod.rs"; do
            if [[ -f "$cand" && -z "${REACHABLE[$cand]:-}" ]]; then
                QUEUE+=("$cand")
            fi
        done
    done < <(grep -oE '^[[:space:]]*(pub(\([^)]*\))?[[:space:]]+)?mod[[:space:]]+[A-Za-z_][A-Za-z0-9_]*[[:space:]]*;' "$current" 2>/dev/null \
        | sed -E 's/^[[:space:]]*(pub(\([^)]*\))?[[:space:]]+)?mod[[:space:]]+([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*;/\3/')
done

ORPHANS=()
for f in "${NEW_FILES[@]}"; do
    [[ -z "${REACHABLE[$f]:-}" ]] && ORPHANS+=("$f")
done

if [[ ${#ORPHANS[@]} -gt 0 ]]; then
    echo "verify-wiring: FAIL — orphan module(s) not reachable from any production entry point:" >&2
    printf '  - %s\n' "${ORPHANS[@]}" >&2
    echo "Entry points checked: ${ROOTS[*]}" >&2
    echo "Wire them in via 'mod <name>;' from a reachable file, or remove them." >&2
    exit 1
fi

echo "verify-wiring: OK — ${#NEW_FILES[@]} new module(s) all reachable from production entry points."
exit 0
