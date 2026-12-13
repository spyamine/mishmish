#!/bin/sh
# mishmish installer for macOS, Linux and WSL.
#
#   curl -fsSL https://raw.githubusercontent.com/spyamine/mishmish/main/install.sh | sh
#
# What it does (in your home folder, no sudo):
#   1. installs uv (https://docs.astral.sh/uv) if you don't have it; uv fetches Python 3.10+ if needed
#   2. installs mishmish as an isolated tool (its own environment, nothing touches your system Python)
#   3. puts the `mishmish` command on your PATH
#   4. asks which project your first mishmish should live in and runs `mishmish init` there
# Later, `mishmish update` fetches new versions (running this installer again works too).
#
# Options (environment variables):
#   MISHMISH_REF=<tag|branch|commit>   install a specific version, e.g. v0.2.0 (default: the newest release)
#   MISHMISH_CHANNEL=main              install the newest code on main instead of the newest release (for testers)
#   MISHMISH_SOURCE=<path|url>         install from a local checkout or any pip-style URL instead of GitHub
#   MISHMISH_NO_INIT=1                 install only, don't ask questions or plant a mishmish
#   MISHMISH_NO_MODIFY_PATH=1          don't touch your shell startup files
#   NO_COLOR=1                       plain output
#
# Uninstall:  uv tool uninstall mishmish
#
# Everything lives in main(), called on the last line, so a half-downloaded script never runs.

set -eu

REPO="spyamine/mishmish"
PACKAGE="mishmish"
LEGACY_PACKAGE="minion-monster"  # what versions before 0.2.0 were installed as
PYTHON_REQUEST=">=3.10"

# The old names (from when this was called minion) still work.
for _v in REF SOURCE NO_INIT NO_MODIFY_PATH; do
  eval "[ -n \"\${MISHMISH_$_v:-}\" ] || { [ -z \"\${MINION_$_v:-}\" ] || MISHMISH_$_v=\"\$MINION_$_v\"; }"
done

if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  GREEN=$(printf '\033[32m'); YELLOW=$(printf '\033[33m'); RED=$(printf '\033[31m')
  BOLD=$(printf '\033[1m'); DIM=$(printf '\033[2m'); RESET=$(printf '\033[0m')
else
  GREEN=""; YELLOW=""; RED=""; BOLD=""; DIM=""; RESET=""
fi

say()  { printf '%s\n' "$*"; }
step() { printf '%s✾%s %s\n' "$GREEN" "$RESET" "$*"; }
ok()   { printf '  %s✓%s %s\n' "$GREEN" "$RESET" "$*"; }
warn() { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$*"; }
die()  { printf '%s✗ %s%s\n' "$RED" "$*" "$RESET" >&2; exit 1; }
has()  { command -v "$1" >/dev/null 2>&1; }

check_platform() {
  case "$(uname -s)" in
    Darwin|Linux) ;;
    MINGW*|MSYS*|CYGWIN*)
      die "This is the macOS/Linux installer. On Windows, run in PowerShell:
  irm https://raw.githubusercontent.com/$REPO/main/install.ps1 | iex" ;;
    *) die "Unsupported system: $(uname -s). mishmish runs on macOS, Linux, WSL and Windows." ;;
  esac
}

# Print the path of a working uv, or nothing.
find_uv() {
  if has uv; then command -v uv; return; fi
  for candidate in "${XDG_BIN_HOME:-}/uv" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
    if [ -x "$candidate" ]; then printf '%s\n' "$candidate"; return; fi
  done
}

ensure_uv() {
  UV=$(find_uv)
  if [ -n "$UV" ]; then
    ok "uv found ${DIM}($("$UV" --version 2>/dev/null || echo "$UV"))${RESET}"
    return
  fi
  step "Installing uv (a fast Python tool manager)…"
  if has curl; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
  elif has wget; then
    wget -qO- https://astral.sh/uv/install.sh | sh
  else
    die "Neither curl nor wget is available. Install one of them and run this again."
  fi
  UV=$(find_uv)
  [ -n "$UV" ] || die "uv was installed but can't be found. Open a new terminal and run this installer again."
  ok "uv installed"
}

# Decide where to install mishmish from; sets SPEC (what uv installs).
# The newest release is the highest tag named vX.Y.Z. Prints it, or nothing when there is none yet.
latest_release() {
  if has git; then
    GIT_TERMINAL_PROMPT=0 git ls-remote --tags --refs "https://github.com/$REPO.git" 'v*' 2>/dev/null \
      | sed 's|.*refs/tags/||' | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -t. -k1.2,1n -k2,2n -k3,3n | tail -n 1
  elif has curl; then
    curl -fsIL -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest" 2>/dev/null \
      | sed -n 's|.*/releases/tag/\(v[0-9.]*\)$|\1|p'
  fi
}

resolve_source() {
  ref="${MISHMISH_REF:-}"
  if [ -z "$ref" ] && [ "${MISHMISH_CHANNEL:-stable}" = "main" ]; then
    ref="main"
  elif [ -z "$ref" ] && [ -z "${MISHMISH_SOURCE:-}" ]; then
    ref=$(latest_release)
    if [ -z "$ref" ]; then
      ref="main"
      warn "no release found yet, so installing the newest code on main"
    fi
  fi

  if [ -n "${MISHMISH_SOURCE:-}" ]; then
    SPEC="$MISHMISH_SOURCE"
    ok "installing from $SPEC"
    return
  fi

  if has git; then
    SPEC="git+https://github.com/$REPO.git@$ref"
    ok "installing $ref from GitHub"
    return
  fi

  # No git: GitHub can still hand over the archive of a branch or tag.
  archive="https://github.com/$REPO/archive/$ref.tar.gz"
  if has curl && curl -fsIL "$archive" >/dev/null 2>&1; then
    SPEC="$archive"
    ok "downloading the $ref archive"
    return
  fi

  die "Can't reach https://github.com/$REPO (is '$ref' a real branch or tag, and are you online?)."
}

install_mishmish() {
  # An install from before the rename owns the same commands: take it out first (your mishmishes are not touched).
  if "$UV" tool list 2>/dev/null | grep -q "^$LEGACY_PACKAGE "; then
    step "Moving over from the old install name ($LEGACY_PACKAGE)…"
    "$UV" tool uninstall "$LEGACY_PACKAGE" >/dev/null 2>&1 || warn "couldn't remove the old $LEGACY_PACKAGE tool; run: uv tool uninstall $LEGACY_PACKAGE"
  fi
  step "Installing mishmish…"
  "$UV" tool install --reinstall --quiet --python "$PYTHON_REQUEST" "$SPEC" \
    || die "Installation failed (see the messages above)."
  BIN_DIR=$("$UV" tool dir --bin)
  [ -x "$BIN_DIR/mishmish" ] || die "mishmish was installed but $BIN_DIR/mishmish is missing."
  "$BIN_DIR/mishmish" --help >/dev/null 2>&1 || die "mishmish was installed but doesn't start. Try: $BIN_DIR/mishmish --help"
  ok "mishmish installed in $BIN_DIR"
}

ensure_path() {
  case ":$PATH:" in
    *":$BIN_DIR:"*) PATH_READY=1 ;;
    *) PATH_READY=0 ;;
  esac
  # Adds BIN_DIR to your shell's startup file (bash, zsh, fish…) if it isn't there yet. Safe to repeat.
  if [ -z "${MISHMISH_NO_MODIFY_PATH:-}" ]; then
    "$UV" tool update-shell >/dev/null 2>&1 || warn "couldn't update your shell startup file; add $BIN_DIR to PATH yourself"
  fi

  found=$(command -v mishmish 2>/dev/null || true)
  if [ "$PATH_READY" = 1 ] && [ -n "$found" ] && [ "$found" != "$BIN_DIR/mishmish" ]; then
    warn "another mishmish comes first on your PATH: $found"
    warn "remove it (or deactivate its virtual environment) so the new one is used"
  fi
}

# `curl … | sh` feeds this script through stdin, so questions are read from the terminal itself.
can_ask() { [ -z "${MISHMISH_NO_INIT:-}" ] && { : </dev/tty; } 2>/dev/null; }
ask() { printf '%s' "$1" >/dev/tty; IFS= read -r REPLY </dev/tty || REPLY=""; }

# Ask where the first mishmish should live, then hand over to `mishmish init`
# (which asks the rest: git, which brain, sign-in, and wakes the mishmish up).
plant_first_mishmish() {
  PLANTED=0
  can_ask || return 0

  here=$(pwd)
  if [ "$here" = "$HOME" ] || [ "$here" = "/" ]; then
    say ""
    say "  A mishmish lives inside a project folder (it creates a ${BOLD}.mishmish/${RESET} folder there)."
    ask "  Which project should it live in? (folder path, Enter to skip) › "
    target=$REPLY
  else
    say ""
    ask "  Plant your first mishmish in ${BOLD}$here${RESET}? [Y/n, or type another folder] › "
    case "$REPLY" in
      ""|y|Y|yes|Yes) target=$here ;;
      n|N|no|No) target="" ;;
      *) target=$REPLY ;;
    esac
  fi
  [ -n "$target" ] || return 0

  case "$target" in "~"*) target="$HOME${target#\~}" ;; esac
  if [ ! -d "$target" ]; then
    ask "  $target doesn't exist. Create it? [Y/n] › "
    case "$REPLY" in n|N|no|No) return 0 ;; esac
    mkdir -p "$target" || { warn "couldn't create $target"; return 0; }
  fi

  say ""
  if [ -d "$target/.mishmish" ]; then
    ok "a mishmish already lives in $target, waking it up"
    (cd "$target" && "$BIN_DIR/mishmish" chat </dev/tty) || true
  else
    if (cd "$target" && "$BIN_DIR/mishmish" init </dev/tty); then PLANTED=1; else PLANTED=2; fi
    return 0
  fi
  PLANTED=1
}

main() {
  say ""
  say "${BOLD}👾 Planting mishmish…${RESET}"
  check_platform
  ensure_uv
  # Work from the home folder: git would otherwise obey the current folder's .git/config.
  # (A relative MISHMISH_SOURCE is your own choice, so stay put for that.)
  START_DIR=$(pwd)
  [ -n "${MISHMISH_SOURCE:-}" ] || cd "$HOME"
  resolve_source
  install_mishmish
  ensure_path
  cd "$START_DIR"

  say ""
  say "${GREEN}     ✿${RESET}"
  say "${GREEN}  ❀  │  ✾${RESET}   ${BOLD}mishmish is installed${RESET}"
  say "${GREEN}   ╲ │ ╱${RESET}"
  say "${GREEN}  ◥◣╲│╱◢◤${RESET}"

  # Something to double-click, so nobody needs this terminal again. A computer with no Desktop just goes without.
  LAUNCHER=0
  if "$BIN_DIR/mishmish" launcher >/dev/null 2>&1; then LAUNCHER=1; fi
  if [ "$LAUNCHER" = 1 ]; then
    say "  ${BOLD}No terminal needed from here:${RESET} double-click ${BOLD}Mishmish${RESET} on your Desktop."
    say ""
  fi

  plant_first_mishmish

  say ""
  if [ "$PATH_READY" = 0 ]; then
    say "  ${BOLD}Open a new terminal${RESET} so the \`mishmish\` command is found"
    say "  ${DIM}(or right now: export PATH=\"$BIN_DIR:\$PATH\")${RESET}"
  fi
  if [ "$PLANTED" = 0 ]; then
    say "  Next:  ${BOLD}cd your-project && mishmish init${RESET}   ${DIM}# pick a brain and meet your mishmish${RESET}"
  elif [ "$PLANTED" = 2 ]; then
    say "  Almost there:  ${BOLD}cd \"$target\" && mishmish auth${RESET}   ${DIM}# give your mishmish a brain, then: mishmish chat${RESET}"
  else
    say "  Next time:  ${BOLD}cd your-project && mishmish chat${RESET}"
  fi
  say "  ${DIM}Get new versions: mishmish update · Uninstall: uv tool uninstall $PACKAGE${RESET}"
  say ""
}

main "$@"
