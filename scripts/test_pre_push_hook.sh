#!/usr/bin/env bash
# test_pre_push_hook.sh — prove .githooks/pre-push blocks exactly what it should.
#
# Builds a throwaway repo + bare remote and feeds the hook the same stdin
# git would. Asserts:
#   1. a new tag on an already-published commit is allowed, even though
#      older published history contains a fixup! commit (regression: the
#      hook used to scan the last 200 commits and refused every new tag);
#   2. a new branch carrying an unpublished fixup! commit is refused;
#   3. an ordinary push of new, clean commits to an existing branch passes;
#   4. a push that adds a fixup! commit to an existing branch is refused.
#
# Usage: bash scripts/test_pre_push_hook.sh   (exit 0 = all cases pass)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HOOK="${HOOK:-$(cd "$HERE/.." && pwd)/.githooks/pre-push}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
Z40=0000000000000000000000000000000000000000

git init -q --bare "$TMP/remote.git"
git init -q "$TMP/work"
cd "$TMP/work"
git config user.email test@example.com
git config user.name test
git remote add origin "$TMP/remote.git"

commit() { git commit -q --allow-empty -m "$1"; git rev-parse HEAD; }

commit "feat: first" >/dev/null
commit "fixup! feat: first" >/dev/null   # published history, like main's
git push -q origin HEAD:refs/heads/main
git fetch -q origin

PASS=0
FAIL=0
expect() {  # expect <0|1> <description> <stdin line>
  local want="$1" what="$2" line="$3" rc=0
  printf '%s\n' "$line" | bash "$HOOK" origin "$TMP/remote.git" >/dev/null 2>&1 || rc=$?
  if { [ "$want" = 0 ] && [ "$rc" = 0 ]; } || { [ "$want" = 1 ] && [ "$rc" != 0 ]; }; then
    echo "  PASS: $what"
    PASS=$((PASS + 1))
  else
    echo "  FAIL: $what (exit $rc)"
    FAIL=$((FAIL + 1))
  fi
}

head_oid="$(git rev-parse HEAD)"
git tag -a v9.9.9 -m release
tag_oid="$(git rev-parse v9.9.9)"
expect 0 "new tag on a published commit" \
  "refs/tags/v9.9.9 $tag_oid refs/tags/v9.9.9 $Z40"

git switch -q -c topic
bad_oid="$(commit "fixup! feat: first")"
expect 1 "new branch with an unpublished fixup! commit" \
  "refs/heads/topic $bad_oid refs/heads/topic $Z40"

git switch -q main 2>/dev/null || git switch -q -c main "$head_oid"
clean_oid="$(commit "fix: something real")"
expect 0 "clean commits to an existing branch" \
  "refs/heads/main $clean_oid refs/heads/main $head_oid"

squash_oid="$(commit "squash! fix: something real")"
expect 1 "squash! commit added to an existing branch" \
  "refs/heads/main $squash_oid refs/heads/main $head_oid"

echo "[summary] $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
