#!/usr/bin/env bash
# PixelHub installer for Raspberry Pi OS Lite (Bookworm or Trixie, 32- or 64-bit)
# and, with --browser-only, any Debian-based Linux with systemd.
#
# Re-running it upgrades PixelHub in place and keeps all settings.
# Run `sudo scripts/install.sh --help` for the options; docs/raspberry-pi.md
# walks through a complete install.
set -euo pipefail

# -- Fixed locations ---------------------------------------------------------------
readonly SERVICE_USER=pixelhub
readonly PREFIX=/opt/pixelhub
readonly VENV="${PREFIX}/venv"
readonly DATA_DIR=/var/lib/pixelhub
readonly UNIT_FILE=/etc/systemd/system/pixelhub.service
readonly DROPIN_DIR=/etc/systemd/system/pixelhub.service.d
readonly DROPIN_FILE="${DROPIN_DIR}/10-install.conf"
readonly SYSCTL_FILE=/etc/sysctl.d/90-pixelhub.conf
readonly BLACKLIST_FILE=/etc/modprobe.d/blacklist-pixelhub-audio.conf
readonly BUILD_DIR=/var/tmp/pixelhub-build
readonly SWAP_FILE=/var/tmp/pixelhub-build.swap
readonly MATRIX_STAMP="${PREFIX}/rgbmatrix-commit"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "${SCRIPT_DIR}")"
readonly SCRIPT_DIR REPO_DIR

# -- The LED matrix driver ---------------------------------------------------------
# hzeller/rpi-rgb-led-matrix (GPL-2.0-or-later) is built from source into the venv;
# it is not on PyPI and PixelHub never bundles it. Pinned to a commit so every
# install builds the same code. To move to a newer one: pick a commit from
# https://github.com/hzeller/rpi-rgb-led-matrix/commits/master, test it on a
# panel, update this value (or pass --matrix-commit) and re-run the installer.
MATRIX_REPO="https://github.com/hzeller/rpi-rgb-led-matrix"
MATRIX_COMMIT="a8dd6854580b7e2b18d0f697cec94415dd8824cd" # master on 2026-11-16
readonly ISOLCPUS_ARGS="isolcpus=domain,managed_irq,3 nohz_full=3 rcu_nocbs=3 irqaffinity=0,1,2"

# -- Options -----------------------------------------------------------------------
MODE=""         # matrix | browser
SOURCE=""       # wheel file, wheel URL or source checkout
WITH_TLS=no
WITH_MQTT=no
WITH_BROKER=no
AUDIO=""        # disable | keep
ISOLCPUS="no"
HOST="0.0.0.0"
PORT="8080"
ASSUME_YES="no"
ACTION="install" # install | uninstall
PURGE="no"
REBOOT_NEEDED="no"
SWAP_ADDED="no"

usage() {
  cat <<'EOF'
Usage: sudo scripts/install.sh [options]

Installs (or upgrades) PixelHub as a systemd service in /opt/pixelhub, with its
settings in /var/lib/pixelhub, running as the 'pixelhub' system user.

What to install
  --with-matrix         Drive a HUB75 LED panel: builds the rpi-rgb-led-matrix
                        driver (takes a while on a Pi Zero 2 W). Default on a Pi.
  --browser-only        No LED panel: browser, HDMI kiosk or any Linux box.
                        The service then runs unprivileged from the start.
  --with-tls            Install HTTPS certificate support.
  --with-mqtt           Install the MQTT client for an external broker.
  --with-broker         Install the bundled MQTT broker and client.
                        These flags install packages only. Enable features in Settings.
  --source PATH|URL     A PixelHub wheel (.whl file or URL), or a source checkout
                        whose web UI is already built. Default: this checkout.
  --matrix-commit SHA   Build this driver commit instead of the pinned one.

Raspberry Pi settings (LED panel installs only)
  --disable-audio       Turn off on-board audio (the driver needs it off for the
                        flicker-mod wiring). Backs up config.txt. Needs a reboot.
  --keep-audio          Leave audio alone.
  --isolcpus            Reserve CPU core 3 for the panel refresh (4-core Pis).
                        Backs up cmdline.txt. Needs a reboot. Off by default.

Network
  --host ADDR           Address to listen on (default 0.0.0.0: the whole LAN).
  --port N              Port (default 8080).

Other
  -y, --yes             Do not ask; take the defaults for anything not given.
  --uninstall           Remove PixelHub; keeps /var/lib/pixelhub and the user.
  --purge               With --uninstall: also delete the data and the user.
  -h, --help            Show this help.
EOF
}

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die() {
  printf '\033[31merror:\033[0m %s\n' "$*" >&2
  exit 1
}

# ask "question" default(y|n) -> 0 for yes. Non-interactive runs take the default.
ask() {
  local question=$1 default=$2 reply hint="[y/N]"
  [[ ${default} == y ]] && hint="[Y/n]"
  if [[ ${ASSUME_YES} == yes || ! -t 0 ]]; then
    [[ ${default} == y ]]
    return
  fi
  read -r -p "${question} ${hint} " reply
  reply=${reply:-${default}}
  [[ ${reply} == [yY]* ]]
}

parse_args() {
  while (($#)); do
    case $1 in
      --with-matrix) MODE=matrix ;;
      --browser-only) MODE=browser ;;
      --with-tls) WITH_TLS=yes ;;
      --with-mqtt) WITH_MQTT=yes ;;
      --with-broker) WITH_BROKER=yes ;;
      --source)
        SOURCE=${2:?--source needs a value}
        shift
        ;;
      --matrix-commit)
        MATRIX_COMMIT=${2:?--matrix-commit needs a value}
        shift
        ;;
      --disable-audio) AUDIO=disable ;;
      --keep-audio) AUDIO=keep ;;
      --isolcpus) ISOLCPUS=yes ;;
      --host)
        HOST=${2:?--host needs a value}
        shift
        ;;
      --port)
        PORT=${2:?--port needs a value}
        shift
        ;;
      -y | --yes) ASSUME_YES=yes ;;
      --uninstall) ACTION=uninstall ;;
      --purge) PURGE=yes ;;
      -h | --help)
        usage
        exit 0
        ;;
      *) die "unknown option: $1 (see --help)" ;;
    esac
    shift
  done
  if ! [[ ${PORT} =~ ^[0-9]+$ ]] || ((PORT < 1 || PORT > 65535)); then
    die "--port must be 1-65535"
  fi
  [[ ${PURGE} == no || ${ACTION} == uninstall ]] || die "--purge only goes with --uninstall"
  [[ ${MATRIX_COMMIT} =~ ^[0-9a-f]{7,40}$ ]] || die "--matrix-commit must be a commit hash"
}

# -- Facts about this machine -----------------------------------------------------

board_model() { tr -d '\0' </proc/device-tree/model 2>/dev/null || true; }
is_pi() { [[ $(board_model) == Raspberry\ Pi* ]]; }
is_pi5() { [[ $(board_model) =~ Raspberry\ Pi\ (5|500) ]]; }
boot_file() {
  # Bookworm and later mount the boot partition at /boot/firmware.
  if [[ -f /boot/firmware/$1 ]]; then
    echo "/boot/firmware/$1"
  elif [[ -f /boot/$1 ]]; then
    echo "/boot/$1"
  fi
}
mem_total_kb() { awk '/^MemTotal:/ {print $2}' /proc/meminfo; }
swap_total_kb() { awk '/^SwapTotal:/ {print $2}' /proc/meminfo; }
primary_ip() { hostname -I 2>/dev/null | awk '{print $1}'; }

check_platform() {
  [[ ${EUID} -eq 0 ]] || die "run as root: sudo $0 $*"
  command -v systemctl >/dev/null || die "systemd is required"
  command -v apt-get >/dev/null || die "this installer needs apt (Debian, Raspberry Pi OS, Ubuntu)"
  local codename=""
  # shellcheck disable=SC1091 # provided by the OS
  codename=$(. /etc/os-release && echo "${VERSION_CODENAME:-}")
  case ${codename} in
    bookworm | trixie) ;;
    *) warn "tested for Raspberry Pi OS Bookworm and Trixie; this is '${codename:-unknown}'" ;;
  esac
}

choose_mode() {
  if [[ -z ${MODE} ]]; then
    if is_pi && ask "Drive a HUB75 LED panel from this $(board_model)?" y; then
      MODE=matrix
    else
      MODE=browser
    fi
  fi
  if [[ ${MODE} == matrix ]]; then
    is_pi || die "--with-matrix needs a Raspberry Pi; use --browser-only here"
    is_pi5 && warn "Raspberry Pi 5 support in the LED matrix driver is experimental upstream"
  fi
  say "Installing for: $([[ ${MODE} == matrix ]] && echo "LED panel (${MATRIX_COMMIT:0:7})" || echo "browser displays only")"
}

# -- Steps -------------------------------------------------------------------------

install_packages() {
  local packages=(python3 python3-venv python3-pip ca-certificates curl)
  # Pillow on 32-bit Pi OS comes from piwheels and links these system libraries.
  packages+=(libjpeg62-turbo zlib1g libopenjp2-7 libtiff6)
  # Pillow loads FriBidi at runtime for RAQM text shaping.
  packages+=(libfribidi0)
  if [[ ${MODE} == matrix ]]; then
    packages+=(git build-essential cmake python3-dev cython3)
  fi
  say "Installing system packages"
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "${packages[@]}"
  local version
  version=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' ||
    die "PixelHub needs Python 3.11 or newer; this system has ${version}"
}

create_user() {
  if id -u "${SERVICE_USER}" >/dev/null 2>&1; then
    say "User ${SERVICE_USER} exists"
  else
    say "Creating system user ${SERVICE_USER}"
    useradd --system --user-group --home-dir "${DATA_DIR}" --no-create-home \
      --shell /usr/sbin/nologin --comment "PixelHub display service" "${SERVICE_USER}"
  fi
  install -d -m 0700 -o "${SERVICE_USER}" -g "${SERVICE_USER}" "${DATA_DIR}"
  # Re-assert on upgrades too: settings and credentials live here.
  chown "${SERVICE_USER}:${SERVICE_USER}" "${DATA_DIR}"
  chmod 0700 "${DATA_DIR}"
}

resolve_source() {
  if [[ -z ${SOURCE} ]]; then
    [[ -f ${REPO_DIR}/pyproject.toml ]] ||
      die "no --source given and ${REPO_DIR} is not a PixelHub checkout"
    SOURCE=${REPO_DIR}
  fi
  case ${SOURCE} in
    http://* | https://*)
      [[ ${SOURCE} == *.whl ]] || die "--source URLs must point at a .whl file"
      ;;
    *.whl)
      [[ -f ${SOURCE} ]] || die "no such wheel: ${SOURCE}"
      SOURCE=$(realpath "${SOURCE}")
      ;;
    *)
      [[ -f ${SOURCE}/pyproject.toml ]] || die "${SOURCE} is not a PixelHub checkout or wheel"
      SOURCE=$(realpath "${SOURCE}")
      # Devices never need Node.js: the web UI must already be built.
      [[ -f ${SOURCE}/src/pixelhub/web/static/index.html ]] || die "the web UI is not built in ${SOURCE}.
       Build it on a machine with Node.js ('make frontend-install frontend-build') and
       copy src/pixelhub/web/static here, or install a release wheel with --source."
      ;;
  esac
}

# Keep the selected checkout or wheel as the package source, including its extras.
# Remote wheels use a named direct reference so the URL itself stays unchanged.
pixelhub_requirement() {
  local extras=""
  if [[ ${WITH_TLS} == yes ]]; then
    extras=tls
  fi
  if [[ ${WITH_BROKER} == yes ]]; then
    # The broker extra already supplies the MQTT client.
    extras="${extras:+${extras},}broker"
  elif [[ ${WITH_MQTT} == yes ]]; then
    extras="${extras:+${extras},}mqtt"
  fi
  if [[ -z ${extras} ]]; then
    printf '%s\n' "${SOURCE}"
  elif [[ ${SOURCE} == http://* || ${SOURCE} == https://* ]]; then
    printf 'pixelhub[%s] @ %s\n' "${extras}" "${SOURCE}"
  else
    printf '%s[%s]\n' "${SOURCE}" "${extras}"
  fi
}

install_pixelhub() {
  if [[ ! -x ${VENV}/bin/python ]]; then
    say "Creating ${VENV}"
    install -d -m 0755 "${PREFIX}"
    python3 -m venv "${VENV}"
  fi
  "${VENV}/bin/python" -m pip install --quiet --upgrade pip
  local requirement
  requirement=$(pixelhub_requirement)
  say "Installing PixelHub from ${requirement}"
  "${VENV}/bin/python" -m pip install --quiet --upgrade "${requirement}"
  # Same version number from a checkout would otherwise be skipped as "already satisfied".
  "${VENV}/bin/python" -m pip install --quiet --force-reinstall --no-deps "${SOURCE}"
  local version
  version=$("${VENV}/bin/pixelhub" --version) || die "the installed PixelHub does not start"
  say "Installed ${version}"
}

cleanup_build() {
  if [[ ${SWAP_ADDED} == yes ]]; then
    swapoff "${SWAP_FILE}" 2>/dev/null || true
    SWAP_ADDED=no
  fi
  rm -f "${SWAP_FILE}"
  rm -rf "${BUILD_DIR}"
}

add_temporary_swap() {
  # A Pi Zero 2 W (512 MB) can run out of memory compiling the driver.
  local wanted_kb=$((1024 * 1024))
  if (($(mem_total_kb) + $(swap_total_kb) >= wanted_kb)); then
    return
  fi
  say "Adding 1 GB of temporary swap for the build (removed afterwards)"
  rm -f "${SWAP_FILE}"
  dd if=/dev/zero of="${SWAP_FILE}" bs=1M count=1024 status=none
  chmod 0600 "${SWAP_FILE}"
  mkswap "${SWAP_FILE}" >/dev/null
  swapon "${SWAP_FILE}"
  SWAP_ADDED=yes
}

install_matrix_driver() {
  if [[ -f ${MATRIX_STAMP} && $(<"${MATRIX_STAMP}") == "${MATRIX_COMMIT}" ]] &&
    "${VENV}/bin/python" -c 'import rgbmatrix' 2>/dev/null; then
    say "LED matrix driver ${MATRIX_COMMIT:0:7} already installed"
  else
    say "Building the LED matrix driver ${MATRIX_COMMIT:0:7} (on a Pi Zero 2 W this can take 15+ minutes)"
    trap cleanup_build EXIT
    install -d -m 0700 "${BUILD_DIR}"
    add_temporary_swap
    # tmpfs /tmp is small on a Zero: build on disk, one compile job at a time.
    TMPDIR=${BUILD_DIR} MAX_JOBS=1 CMAKE_BUILD_PARALLEL_LEVEL=1 \
      "${VENV}/bin/python" -m pip install --upgrade --no-cache-dir \
      "rgbmatrix @ git+${MATRIX_REPO}@${MATRIX_COMMIT}"
    cleanup_build
    trap - EXIT
    echo "${MATRIX_COMMIT}" >"${MATRIX_STAMP}"
  fi
  # The driver tries to write this itself; the service's sandbox keeps /proc/sys
  # read-only, so set it here (less realtime throttling: less periodic flicker).
  printf '%s\n' "# Installed by PixelHub for the LED matrix refresh thread" \
    "kernel.sched_rt_runtime_us = 990000" >"${SYSCTL_FILE}"
  sysctl -q -p "${SYSCTL_FILE}" || warn "could not apply ${SYSCTL_FILE} now; it applies at boot"
}

backup_once() {
  local file=$1 backup
  backup="${file}.pixelhub-backup"
  if [[ ! -f ${backup} ]]; then
    cp -p "${file}" "${backup}"
    say "Backed up ${file} to ${backup}"
  fi
}

disable_audio() {
  if [[ -z ${AUDIO} ]]; then
    echo
    echo "The LED driver cannot use its PWM pulse generator while the Pi's on-board"
    echo "audio (snd_bcm2835) is loaded. HDMI and USB audio are not affected."
    if ask "Turn off on-board audio (needs a reboot)?" y; then AUDIO=disable; else AUDIO=keep; fi
  fi
  [[ ${AUDIO} == disable ]] || return 0
  local config
  config=$(boot_file config.txt)
  [[ -n ${config} ]] || die "cannot find config.txt in /boot/firmware or /boot"
  if grep -Eq '^\s*dtparam=audio=off\s*$' "${config}" && [[ -f ${BLACKLIST_FILE} ]]; then
    say "On-board audio is already off"
    return
  fi
  backup_once "${config}"
  if grep -Eq '^\s*dtparam=audio=' "${config}"; then
    sed -i -E 's/^\s*dtparam=audio=.*/dtparam=audio=off/' "${config}"
  else
    printf '\n# PixelHub: the LED matrix driver needs on-board audio off\ndtparam=audio=off\n' >>"${config}"
  fi
  printf '%s\n' "# Installed by PixelHub: the LED matrix driver needs on-board audio off" \
    "blacklist snd_bcm2835" >"${BLACKLIST_FILE}"
  if command -v update-initramfs >/dev/null && [[ -d /etc/initramfs-tools ]]; then
    update-initramfs -u >/dev/null 2>&1 || warn "update-initramfs failed; the blacklist still applies"
  fi
  say "On-board audio turned off in ${config} and ${BLACKLIST_FILE}"
  REBOOT_NEEDED=yes
}

reserve_core() {
  [[ ${ISOLCPUS} == yes ]] || return 0
  if (($(nproc --all) < 4)); then
    warn "--isolcpus needs a 4-core Pi; skipped"
    return
  fi
  local cmdline
  cmdline=$(boot_file cmdline.txt)
  [[ -n ${cmdline} ]] || die "cannot find cmdline.txt in /boot/firmware or /boot"
  if grep -q 'isolcpus=' "${cmdline}"; then
    say "isolcpus already set in ${cmdline}"
    return
  fi
  backup_once "${cmdline}"
  # cmdline.txt must stay a single line.
  sed -i "1 s/\$/ ${ISOLCPUS_ARGS}/" "${cmdline}"
  say "Reserved core 3 for the panel in ${cmdline}"
  REBOOT_NEEDED=yes
}

install_service() {
  local unit=${REPO_DIR}/deploy/pixelhub.service
  [[ ${MODE} == browser ]] && unit=${REPO_DIR}/deploy/pixelhub-browser.service
  [[ -f ${unit} ]] || die "missing ${unit}: run the installer from a checkout or release bundle"
  say "Installing the systemd service ($(basename "${unit}"))"
  install -m 0644 "${unit}" "${UNIT_FILE}"
  install -d -m 0755 "${DROPIN_DIR}"
  printf '%s\n' "# Written by scripts/install.sh; re-run it with --host/--port to change." \
    "[Service]" "Environment=PIXELHUB_HOST=${HOST}" "Environment=PIXELHUB_PORT=${PORT}" \
    >"${DROPIN_FILE}"
  systemctl daemon-reload
  systemctl enable --quiet pixelhub.service
  systemctl restart pixelhub.service
}

report() {
  local address=${HOST} probe=${HOST} tries=0 up=no
  if [[ ${HOST} == 0.0.0.0 ]]; then
    address=$(primary_ip || true)
    probe=127.0.0.1
  fi
  while ((tries < 60)); do
    if curl -fsS -o /dev/null "http://${probe}:${PORT}/api/health"; then
      up=yes
      break
    fi
    tries=$((tries + 1))
    sleep 1
  done
  echo
  if [[ ${up} == yes ]]; then
    say "PixelHub is running: http://${address:-<this machine>}:${PORT}/"
  else
    warn "PixelHub did not answer within a minute; see: journalctl -u pixelhub -e"
  fi
  echo "    Keep PixelHub on a trusted network. Anyone who can reach it can change its settings."
  echo "    Open the web interface to choose your location and time zone."
  if [[ ${MODE} == matrix ]]; then
    echo "    Turn on the LED panel in the web UI: Main display → LED panel, then restart PixelHub."
  fi
  if [[ ${REBOOT_NEEDED} == yes ]]; then
    warn "reboot to apply the boot settings changed above: sudo reboot"
  fi
}

uninstall() {
  say "Removing the PixelHub service"
  systemctl disable --now pixelhub.service 2>/dev/null || true
  rm -f "${UNIT_FILE}" "${SYSCTL_FILE}"
  rm -rf "${DROPIN_DIR}" "${PREFIX}"
  systemctl daemon-reload || warn "systemctl daemon-reload failed; the unit file is gone anyway"
  if [[ ${PURGE} == yes ]]; then
    say "Deleting ${DATA_DIR} and the ${SERVICE_USER} user"
    rm -rf "${DATA_DIR}"
    userdel "${SERVICE_USER}" 2>/dev/null || true
  else
    say "Kept your settings in ${DATA_DIR} (use --uninstall --purge to delete them)"
  fi
  local file
  for file in /boot/firmware/config.txt /boot/config.txt /boot/firmware/cmdline.txt /boot/cmdline.txt; do
    if [[ -f ${file}.pixelhub-backup ]]; then
      echo "    ${file} was changed for the LED panel; the original is ${file}.pixelhub-backup"
    fi
  done
  if [[ -f ${BLACKLIST_FILE} ]]; then
    echo "    On-board audio stays off; delete ${BLACKLIST_FILE} and restore config.txt to undo"
  fi
}

main() {
  parse_args "$@"
  check_platform "$@"
  if [[ ${ACTION} == uninstall ]]; then
    uninstall
    return
  fi
  choose_mode
  resolve_source
  install_packages
  create_user
  install_pixelhub
  if [[ ${MODE} == matrix ]]; then
    install_matrix_driver
    disable_audio
    reserve_core
  fi
  install_service
  report
}

# Sourcing the file (for testing single steps) defines the functions without running.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
