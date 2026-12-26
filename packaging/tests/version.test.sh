#!/usr/bin/env bash
# Harness for packaging/lib/version.sh and packaging/set-version.sh.
#
# Every case runs in a throwaway repository under mktemp -d, so no case can read
# or change the tags of the repository this file lives in; the worktree's tag list
# is compared before the first case and after the last.
#
# Usage: bash packaging/tests/version.test.sh    (exit 0 = all passed)

set -uo pipefail

TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
PKG_DIR="$(cd "$TEST_DIR/.." && pwd)"
REPO_ROOT="$(cd "$PKG_DIR/.." && pwd)"

PASS=0; FAIL=0
CURRENT=""
SANDBOXES=()
cleanup() { [[ ${#SANDBOXES[@]} -gt 0 ]] && rm -rf "${SANDBOXES[@]}"; }
trap cleanup EXIT INT TERM

pass()   { PASS=$((PASS + 1)); echo "  [ok]   $1"; }
fail()   { FAIL=$((FAIL + 1)); echo "  [FAIL] $CURRENT: $1" >&2; }
case_hdr() { CURRENT="$1"; echo; echo "--- $1"; }
assert_eq() { [[ "$1" == "$2" ]] && pass "$3 == '$1'" || fail "$3: expected '$1', got '$2'"; }
assert_ne0() { [[ "$1" -ne 0 ]] && pass "$2 exits non-zero ($1)" || fail "$2: expected a non-zero exit"; }
assert_contains() { [[ "$2" == *"$1"* ]] && pass "$3 contains '$1'" || fail "$3: '$1' not in: $2"; }

unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
WORKTREE_TAGS_BEFORE="$(git -C "$REPO_ROOT" tag -l)"

# shellcheck source=../lib/version.sh
. "$PKG_DIR/lib/version.sh"

GIT_ID=(-c user.name=harness -c user.email=harness@example.invalid -c commit.gpgsign=false -c tag.gpgsign=false)

new_repo() {
  local d; d="$(mktemp -d)"; SANDBOXES+=("$d")
  git -C "$d" init -q -b main
  printf '%s' "$d"
}
# commit_version REPO CONTENT|-: commits VERSION with CONTENT (- removes it), prints the commit.
commit_version() {
  local repo="$1" content="$2"
  if [[ "$content" == "-" ]]; then
    git -C "$repo" rm -q --cached VERSION >/dev/null 2>&1; rm -f "$repo/VERSION"
  else
    printf '%s' "$content" > "$repo/VERSION"; git -C "$repo" add VERSION
  fi
  git -C "$repo" "${GIT_ID[@]}" commit -q --allow-empty -m "c $RANDOM"
  git -C "$repo" rev-parse HEAD
}
tags_of() { git -C "$1" tag -l | sort | tr '\n' ' '; }

case_hdr "[R1-T1] a series with no tag resolves to build number 0"
R="$(new_repo)"; C="$(commit_version "$R" $'0.2\n')"
out="$(version_resolve "$R" "$C")"; rc=$?
assert_eq "0.2.0" "$out" "resolved version"
assert_eq "0" "$rc" "resolve exit"

case_hdr "[R1-T2] resolving a new number creates no tag"
assert_eq "" "$(git -C "$R" tag -l)" "tag list before"
version_resolve "$R" "$C" >/dev/null
assert_eq "" "$(git -C "$R" tag -l)" "tag list after"

case_hdr "[R1-T3] the next number follows the highest existing one, compared as integers"
R="$(new_repo)"
A="$(commit_version "$R" $'0.2\n')"; git -C "$R" tag v0.2.9 "$A"
B="$(commit_version "$R" $'0.2\n')"; git -C "$R" tag v0.2.10 "$B"
C="$(commit_version "$R" $'0.2\n')"
assert_eq "0.2.11" "$(version_resolve "$R" "$C")" "resolved version"

case_hdr "[R1-T4] a commit that already carries tags of its series reuses the highest"
R="$(new_repo)"
C="$(commit_version "$R" $'0.2\n')"; git -C "$R" tag v0.2.4 "$C"; git -C "$R" tag v0.2.6 "$C"
D="$(commit_version "$R" $'0.2\n')"; git -C "$R" tag v0.2.7 "$D"
assert_eq "0.2.6" "$(version_resolve "$R" "$C")" "resolved version"
assert_eq "v0.2.4 v0.2.6 v0.2.7 " "$(tags_of "$R")" "tag list"

case_hdr "[R1-T5] tags of another series and tags not exactly three integers are ignored"
R="$(new_repo)"
O="$(commit_version "$R" $'0.2\n')"
for t in factory-v1 v0.2 v0.2.x v0.2.01 v0.3.5 v1.2.3; do git -C "$R" tag "$t" "$O"; done
C="$(commit_version "$R" $'0.2\n')"
assert_eq "0.2.0" "$(version_resolve "$R" "$C")" "resolved version"

case_hdr "[R1-T6] VERSION missing at the commit is refused"
R="$(new_repo)"; C="$(commit_version "$R" -)"
before="$(tags_of "$R")"
msg="$(version_resolve "$R" "$C" 2>&1)"; rc=$?
assert_ne0 "$rc" "resolve"
assert_contains "VERSION" "$msg" "message"
assert_eq "$before" "$(tags_of "$R")" "tag list"

case_hdr "[R1-T7] a malformed VERSION at the commit is refused"
R="$(new_repo)"; before="$(tags_of "$R")"
for bad in $'0.2.1\n' $'02.3\n' $'0.x\n' $'abc\n' ''; do
  C="$(commit_version "$R" "$bad")"
  msg="$(version_resolve "$R" "$C" 2>&1)"; rc=$?
  assert_ne0 "$rc" "resolve of '${bad%$'\n'}'"
  assert_contains "VERSION" "$msg" "message for '${bad%$'\n'}'"
done
assert_eq "$before" "$(tags_of "$R")" "tag list after all five"

case_hdr "[R1-T8] the series is read from the commit, not the working tree"
R="$(new_repo)"; C="$(commit_version "$R" $'0.2\n')"
printf '0.5\n' > "$R/VERSION"
assert_eq "0.2.0" "$(version_resolve "$R" "$C")" "resolved version"

case_hdr "[R1-T9] the library uses the repository it is given, not the current directory"
RA="$(new_repo)"; CA="$(commit_version "$RA" $'0.2\n')"
RB="$(new_repo)"; CB="$(commit_version "$RB" $'0.9\n')"; git -C "$RB" tag v0.9.4 "$CB"
out="$(cd "$RB" && version_resolve "$RA" "$CA")"
assert_eq "0.2.0" "$out" "resolved version"

case_hdr "[R1-T10] the tag step creates a lightweight tag on the commit"
R="$(new_repo)"; C="$(commit_version "$R" $'0.2\n')"
version_tag "$R" "$C" "0.2.0"; rc=$?
assert_eq "0" "$rc" "tag exit"
assert_eq "v0.2.0" "$(git -C "$R" tag -l)" "tag list"
assert_eq "commit" "$(git -C "$R" cat-file -t v0.2.0)" "tag object type"
assert_eq "$C" "$(git -C "$R" rev-list -n1 v0.2.0)" "tagged commit"

case_hdr "[R1-T11] the tag step fails when the tag already exists on another commit"
R="$(new_repo)"; D="$(commit_version "$R" $'0.2\n')"; git -C "$R" tag v0.2.3 "$D"
C="$(commit_version "$R" $'0.2\n')"
msg="$(version_tag "$R" "$C" "0.2.3" 2>&1)"; rc=$?
assert_ne0 "$rc" "tag"
assert_contains "v0.2.3" "$msg" "message"
assert_eq "$D" "$(git -C "$R" rev-list -n1 v0.2.3)" "v0.2.3 target"

case_hdr "[R1-T12] the tag step never pushes"
R="$(new_repo)"; BARE="$(mktemp -d)"; SANDBOXES+=("$BARE")
git -C "$BARE" init -q --bare
git -C "$R" remote add origin "$BARE"
C="$(commit_version "$R" $'0.2\n')"
version_tag "$R" "$C" "0.2.0"
assert_eq "" "$(git -C "$R" ls-remote --tags origin)" "remote tags"

case_hdr "[R1-T13] a well-formed --version value is accepted without any git call"
STUB="$(mktemp -d)"; SANDBOXES+=("$STUB"); GITLOG="$STUB/git.log"; : > "$GITLOG"
printf '#!/usr/bin/env bash\necho "git $*" >> "%s"\nexit 0\n' "$GITLOG" > "$STUB/git"; chmod +x "$STUB/git"
R="$(new_repo)"; commit_version "$R" $'0.2\n' >/dev/null
rc1=0; rc2=0
( PATH="$STUB:$PATH"; hash -r; cd "$R"; version_check "0.2.9000" ) || rc1=$?
( PATH="$STUB:$PATH"; hash -r; cd "$R"; version_check "7.1.0" ) || rc2=$?
assert_eq "0" "$rc1" "check of 0.2.9000"
assert_eq "0" "$rc2" "check of 7.1.0"
assert_eq "" "$(cat "$GITLOG")" "git stub calls"

case_hdr "[R1-T14] a malformed --version value is refused"
R="$(new_repo)"; commit_version "$R" $'0.2\n' >/dev/null
for bad in "0.2" "0.2.09" "v0.2.1" "a.b.c" "0.2.1.4" ""; do
  version_check "$bad" 2>/dev/null; rc=$?
  assert_ne0 "$rc" "check of '$bad'"
done
assert_eq "" "$(git -C "$R" tag -l)" "tag list"

# set_version_repo: a throwaway repository with a copy of set-version.sh and VERSION "0.2".
set_version_repo() {
  local d; d="$(new_repo)"
  mkdir -p "$d/packaging/lib"
  cp "$PKG_DIR/set-version.sh" "$d/packaging/"; cp "$PKG_DIR/lib/version.sh" "$d/packaging/lib/"
  printf '0.2\n' > "$d/VERSION"
  git -C "$d" add -A; git -C "$d" "${GIT_ID[@]}" commit -q -m init
  printf '%s' "$d"
}

case_hdr "[R1-T15] set-version writes a valid series and prints old and new"
R="$(set_version_repo)"
out="$(bash "$R/packaging/set-version.sh" 0.3 2>&1)"; rc=$?
assert_eq "0" "$rc" "exit"
assert_eq "0.3" "$(cat "$R/VERSION")" "VERSION"
assert_eq "1" "$(wc -l < "$R/VERSION" | tr -d ' ')" "VERSION line count"
assert_contains "0.2" "$out" "output"
assert_contains "0.3" "$out" "output"

case_hdr "[R1-T16] set-version creates no tag and no commit"
R="$(set_version_repo)"; C="$(git -C "$R" rev-parse HEAD)"
bash "$R/packaging/set-version.sh" 0.3 >/dev/null 2>&1
assert_eq "$C" "$(git -C "$R" rev-parse HEAD)" "HEAD"
assert_eq "" "$(git -C "$R" tag -l)" "tag list"

case_hdr "[R1-T17] set-version refuses malformed input with exit 2 and leaves the file alone"
R="$(set_version_repo)"
for bad in "1" "0.2.1" "01.2" "0.02" "a.b" ""; do
  bash "$R/packaging/set-version.sh" "$bad" >/dev/null 2>&1; rc=$?
  assert_eq "2" "$rc" "exit for '$bad'"
  assert_eq "$(printf '0.2\n' | od -c)" "$(od -c < "$R/VERSION")" "VERSION bytes after '$bad'"
done

case_hdr "the worktree's tag list is unchanged by the harness"
assert_eq "$WORKTREE_TAGS_BEFORE" "$(git -C "$REPO_ROOT" tag -l)" "worktree tags"

echo
echo "passed: $PASS  failed: $FAIL"
[[ $FAIL -eq 0 ]]
