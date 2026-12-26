# Product version rules, sourced by the packaging scripts and their tests.
# Every function that reads git takes the repository explicitly and calls `git -C`,
# so a caller's current directory can never decide which tags are read.

VERSION_SERIES_RE='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'
VERSION_FULL_RE='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'

# version_series_valid VALUE: true when VALUE is MAJOR.MINOR without leading zeros.
version_series_valid() {
  [[ "${1-}" =~ $VERSION_SERIES_RE ]]
}

# version_check VALUE: validates a --version override; makes no git call.
version_check() {
  if [[ "${1-}" =~ $VERSION_FULL_RE ]]; then
    return 0
  fi
  echo "error: --version must be MAJOR.MINOR.BUILD, three decimal integers without leading zeros (got '${1-}')" >&2
  return 2
}

# version_series REPO COMMIT: prints the series committed in VERSION at COMMIT.
version_series() {
  local repo="$1" commit="$2" series
  if ! series="$(git -C "$repo" show "$commit:VERSION" 2>/dev/null)"; then
    echo "error: VERSION is missing at commit $commit" >&2
    return 1
  fi
  if ! version_series_valid "$series"; then
    echo "error: VERSION at commit $commit must hold MAJOR.MINOR (got '$series')" >&2
    return 1
  fi
  printf '%s\n' "$series"
}

# version_build_numbers REPO SERIES [COMMIT]: prints N of every v<SERIES>.<N> tag,
# only those on COMMIT when it is given.
version_build_numbers() {
  local repo="$1" series="$2" commit="${3-}" tag re
  re="^v${series//./\\.}\\.(0|[1-9][0-9]*)$"
  local -a list
  if [[ -n "$commit" ]]; then
    mapfile -t list < <(git -C "$repo" tag --points-at "$commit")
  else
    mapfile -t list < <(git -C "$repo" tag -l "v$series.*")
  fi
  for tag in "${list[@]}"; do
    [[ "$tag" =~ $re ]] && printf '%s\n' "${BASH_REMATCH[1]}"
  done
  return 0
}

# version_resolve REPO COMMIT: prints the product version for COMMIT; reads only.
version_resolve() {
  local repo="$1" commit="$2" series highest
  series="$(version_series "$repo" "$commit")" || return 1
  highest="$(version_build_numbers "$repo" "$series" "$commit" | sort -n | tail -1)"
  if [[ -n "$highest" ]]; then
    printf '%s.%s\n' "$series" "$highest"
    return 0
  fi
  highest="$(version_build_numbers "$repo" "$series" | sort -n | tail -1)"
  if [[ -n "$highest" ]]; then
    printf '%s.%s\n' "$series" "$((highest + 1))"
  else
    printf '%s.0\n' "$series"
  fi
}

# version_tag REPO COMMIT VERSION: the only writer; a lightweight local tag, never pushed.
version_tag() {
  local repo="$1" commit="$2" version="$3" tag existing target
  tag="v$version"
  target="$(git -C "$repo" rev-parse --verify "$commit^{commit}")" || return 1
  if existing="$(git -C "$repo" rev-parse -q --verify "refs/tags/$tag^{commit}")"; then
    if [[ "$existing" == "$target" ]]; then
      return 0
    fi
    echo "error: tag $tag already exists on another commit ($existing)" >&2
    return 1
  fi
  git -C "$repo" tag "$tag" "$target"
}
