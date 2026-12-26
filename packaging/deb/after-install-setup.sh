
# CFAB: set up the account that ran the install, as that account, without a terminal.
# Appended to electron-builder's after-install template, so it keeps that part's exit status,
# changes no shell option, and never uses a letters-only brace expansion (the macro expander rejects it).
CSD_STATUS=$?
CSD_CLI=/usr/bin/cfab
CSD_LOG=/var/log/cfab-desktop-setup.log

# /var/log is group-writable and not sticky, so root must not follow a link planted at the log path.
csd_log() {
  printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" | perl -e '
    use Fcntl;
    sysopen(my $h, $ARGV[0], O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW, 0644) or exit 1;
    my @st = stat($h);
    exit 1 unless -f _ && $st[3] == 1;
    chmod 0644, $h;
    local $/;
    my $text = <STDIN>;
    syswrite($h, $text) if defined $text;
  ' "$CSD_LOG" 2>/dev/null
}

csd_setup() {
  [ "${1:-}" = configure ] || return 0
  csd_account=""
  if [ -n "${SUDO_USER:-}" ]; then
    csd_account=$SUDO_USER
  elif [ -n "${PKEXEC_UID:-}" ]; then
    csd_account=$(getent passwd "$PKEXEC_UID" 2>/dev/null | cut -d: -f1)
  fi
  csd_entry=""
  if [ -n "$csd_account" ] && [ "$csd_account" != root ]; then
    csd_entry=$(getent passwd "$csd_account" 2>/dev/null)
  fi
  csd_uid=$(printf '%s' "$csd_entry" | cut -d: -f3)
  csd_home=$(printf '%s' "$csd_entry" | cut -d: -f6)
  if [ -z "$csd_entry" ] || [ "$csd_uid" = 0 ] || [ -z "$csd_home" ] || [ ! -d "$csd_home" ]; then
    csd_log "no invoking account identified; CFAB Desktop sets the account up at its first launch"
    return 0
  fi

  if [ -x "$CSD_CLI" ]; then
    csd_path="$csd_home/.local/bin:$csd_home/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin"
    # Only the readable summary on stderr is kept; the JSON envelope on stdout is discarded.
    csd_summary=$(cd / && timeout 300 runuser -u "$csd_account" -- env -i HOME="$csd_home" USER="$csd_account" \
      LOGNAME="$csd_account" LANG=C.UTF-8 PATH="$csd_path" "$CSD_CLI" setup 2>&1 >/dev/null </dev/null)
    csd_rc=$?
  else
    csd_summary="$CSD_CLI is missing"
    csd_rc=127
  fi
  csd_log "setup for $csd_account exited with status $csd_rc
$(printf '%s\n' "$csd_summary" | sed 's/^/    /')"
  if [ "$csd_rc" -ne 0 ]; then
    echo "CFAB Desktop is installed, but setting up CFAB for $csd_account failed (status $csd_rc): open CFAB Desktop or run 'cfab setup' as $csd_account; details are in $CSD_LOG" >&2
  fi
  return 0
}

csd_setup "$@"
exit $CSD_STATUS
