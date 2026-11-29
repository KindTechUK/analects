# Shared plumbing for the demos. Each demo builds a fresh graph in a temporary
# directory from the sources captured in tests/golden/sources/, so running one
# never touches your own graph.db and never makes a network request. The
# directory is removed when the demo ends, unless ANALECTS_DEMO_DIR names one
# to keep.

set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCES="$ROOT/tests/golden/sources"
DEMOS="$ROOT/examples"
ANALECTS="${ANALECTS:-uv run --project $ROOT --quiet analects}"

if [ -n "${ANALECTS_DEMO_DIR:-}" ]; then
    WORK="$ANALECTS_DEMO_DIR"
else
    WORK="$(mktemp -d)"
    trap 'rm -rf "$WORK"' EXIT
fi
mkdir -p "$WORK"
export ANALECTS_DB="$WORK/graph.db"
export ANALECTS_CONFIG="$WORK/analects.yaml"
printf 'write_policy: auto\n' > "$ANALECTS_CONFIG"

BOLD=$'\033[1m'; DIM=$'\033[2m'; OFF=$'\033[0m'
[ -t 1 ] || { BOLD=""; DIM=""; OFF=""; }

# A numbered beat of the story: a heading, then the reason it matters.
step() {
    printf '\n%s━━ %s%s\n' "$BOLD" "$1" "$OFF"
    shift
    for line in "$@"; do printf '%s   %s%s\n' "$DIM" "$line" "$OFF"; done
}

# Show the command, then run it. A command that is meant to be refused is run
# with `expect_refusal`, so the demo carries on and the refusal is the point.
analects() {
    local shown="$*"
    shown="${shown//$SOURCES/sources}"
    shown="${shown//$DEMOS/examples}"
    shown="${shown//$WORK/\$WORK}"
    printf '\n  $ analects %s\n' "$shown"
    $ANALECTS "$@" 2>&1 | grep -v '^warning: `VIRTUAL_ENV' | sed 's/^/  /'
    return "${PIPESTATUS[0]}"
}
# Run a query but show only how many matched: the count is the point.
analects_count() {
    analects "$@" | grep -E '^  \$ analects|matches\)'
}
expect_refusal() {
    if analects "$@"; then
        printf '  !! expected a refusal and got none\n'
        exit 1
    fi
}
