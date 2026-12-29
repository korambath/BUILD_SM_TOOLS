#!/usr/bin/env bash
#
# network-server-setup.sh
#
# Configure and test an Ubuntu laptop as a DHCP server + NAT router using
# NetworkManager "shared" mode. Wi-Fi is the upstream (WAN) link, Ethernet is
# the downstream (LAN) link. Companion to README-NETWORK-SERVER.md.
#
# Usage:
#   sudo ./network-server-setup.sh setup     # create + activate the shared LAN connection, then verify
#   sudo ./network-server-setup.sh verify    # check address, routes, DHCP/DNS listeners, NAT rules
#   sudo ./network-server-setup.sh status    # short overview (interfaces, connections, routes, clients)
#   sudo ./network-server-setup.sh clients   # list devices seen on the LAN
#   sudo ./network-server-setup.sh restart   # down + up the shared connection
#   sudo ./network-server-setup.sh down      # deactivate the shared connection
#   sudo ./network-server-setup.sh remove    # delete the shared connection profile only
#   sudo ./network-server-setup.sh restore   # remove + reactivate the original Ethernet profile + verify
#                                            # (README-NETWORK-SERVER-DELETE.md steps 1-5)
#   sudo ./network-server-setup.sh logs      # last 100 NetworkManager log lines
#
# Options (all optional; interfaces are auto-detected when omitted):
#   --wan <iface>     Wi-Fi / upstream interface   (default: first wifi device, e.g. wlo1)
#   --lan <iface>     Ethernet / LAN interface      (default: first ethernet device, e.g. eno2)
#   --con <name>      NetworkManager profile name   (default: LAN-Shared)
#   --addr <cidr>     Server LAN address            (default: 10.42.0.1/24)
#   --orig <name>     Original Ethernet profile to reactivate on 'restore'
#                     (default: netplan-<lan iface>, else any other Ethernet profile bound to it)
#   -h, --help        Show this help
#
set -euo pipefail

CON_NAME="LAN-Shared"
LAN_ADDR="10.42.0.1/24"
WAN_IF=""
LAN_IF=""
ORIG_CON=""
ACTION=""

# ---------- output helpers ----------------------------------------------------
if [[ -t 1 ]]; then
  C_GREEN=$'\e[32m'; C_RED=$'\e[31m'; C_YEL=$'\e[33m'; C_BOLD=$'\e[1m'; C_OFF=$'\e[0m'
else
  C_GREEN=""; C_RED=""; C_YEL=""; C_BOLD=""; C_OFF=""
fi
FAILURES=0
ok()      { printf '%s[ OK ]%s %s\n'   "$C_GREEN" "$C_OFF" "$*"; }
fail()    { printf '%s[FAIL]%s %s\n'   "$C_RED"   "$C_OFF" "$*"; FAILURES=$((FAILURES + 1)); }
warn()    { printf '%s[WARN]%s %s\n'   "$C_YEL"   "$C_OFF" "$*"; }
info()    { printf '%s[INFO]%s %s\n'   "$C_BOLD"  "$C_OFF" "$*"; }
section() { printf '\n%s== %s ==%s\n'  "$C_BOLD"  "$*" "$C_OFF"; }
die()     { printf '%s[ERROR]%s %s\n'  "$C_RED"   "$C_OFF" "$*" >&2; exit 1; }

usage() { sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; }

# ---------- argument parsing --------------------------------------------------
while [[ $# -gt 0 ]]; do
  case "$1" in
    setup|verify|status|clients|restart|down|remove|restore|logs) ACTION="$1" ;;
    --wan)  WAN_IF="${2:-}";   shift ;;
    --lan)  LAN_IF="${2:-}";   shift ;;
    --con)  CON_NAME="${2:-}"; shift ;;
    --addr) LAN_ADDR="${2:-}"; shift ;;
    --orig) ORIG_CON="${2:-}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown argument: $1 (try --help)" ;;
  esac
  shift
done
[[ -n "$ACTION" ]] || { usage; exit 1; }

# ---------- prerequisites -----------------------------------------------------
command -v nmcli >/dev/null 2>&1 || die "nmcli not found. Install NetworkManager: sudo apt install network-manager"
command -v ip    >/dev/null 2>&1 || die "ip (iproute2) not found."

need_root() {
  [[ $EUID -eq 0 ]] || die "'$ACTION' must run as root: sudo $0 $ACTION"
}

# ---------- interface detection ----------------------------------------------
detect_ifaces() {
  if [[ -z "$WAN_IF" ]]; then
    WAN_IF="$(nmcli -t -f DEVICE,TYPE device status | awk -F: '$2=="wifi"{print $1; exit}')"
  fi
  if [[ -z "$LAN_IF" ]]; then
    LAN_IF="$(nmcli -t -f DEVICE,TYPE device status | awk -F: '$2=="ethernet"{print $1; exit}')"
  fi
  [[ -n "$LAN_IF" ]] || die "No Ethernet interface found. Pass one with --lan <iface>."
  [[ -n "$WAN_IF" ]] || warn "No Wi-Fi interface found; upstream checks will be skipped. Pass one with --wan <iface>."
  LAN_IP="${LAN_ADDR%%/*}"
  LAN_PREFIX="${LAN_ADDR##*/}"
  info "WAN (Wi-Fi) interface : ${WAN_IF:-<none>}"
  info "LAN (Ethernet) iface  : $LAN_IF"
  info "Connection profile    : $CON_NAME"
  info "LAN address           : $LAN_ADDR"
}

con_exists() { nmcli -t -f NAME connection show | grep -qx -- "$CON_NAME"; }
con_active() { nmcli -t -f NAME connection show --active | grep -qx -- "$CON_NAME"; }

# ---------- actions -----------------------------------------------------------
do_setup() {
  need_root
  detect_ifaces

  section "Pre-flight"
  if [[ -n "$WAN_IF" ]]; then
    if ip route show default | grep -q "dev $WAN_IF"; then
      ok "Default route goes via $WAN_IF: $(ip route show default | grep "dev $WAN_IF" | head -1)"
    else
      warn "No default route via $WAN_IF. Connect Wi-Fi first or clients will have no Internet."
    fi
  fi

  # Warn about other active profiles on the LAN interface (e.g. netplan-eno2).
  local other
  other="$(nmcli -t -f NAME,DEVICE connection show --active | awk -F: -v d="$LAN_IF" -v c="$CON_NAME" '$2==d && $1!=c {print $1}')"
  if [[ -n "$other" ]]; then
    warn "Another profile is active on $LAN_IF: $other. Deactivating it so both are not active at once."
    while IFS= read -r p; do nmcli connection down "$p" >/dev/null || true; done <<<"$other"
  fi

  section "Create / update shared connection"
  if con_exists; then
    info "Profile '$CON_NAME' already exists; updating its settings."
    nmcli connection modify "$CON_NAME" \
      connection.interface-name "$LAN_IF" \
      ipv4.method shared \
      ipv4.addresses "$LAN_ADDR" \
      ipv6.method disabled \
      connection.autoconnect yes
  else
    nmcli connection add \
      type ethernet \
      ifname "$LAN_IF" \
      con-name "$CON_NAME" \
      ipv4.method shared \
      ipv4.addresses "$LAN_ADDR" \
      ipv6.method disabled \
      connection.autoconnect yes
  fi
  ok "Profile '$CON_NAME' configured."

  section "Activate"
  if nmcli connection up "$CON_NAME"; then
    ok "Connection '$CON_NAME' is up."
  else
    warn "Activation failed. If the Ethernet cable is unplugged, NetworkManager cannot bring it up yet;"
    warn "autoconnect is set, so it will come up automatically once a client or switch is connected."
  fi

  do_verify
}

do_verify() {
  detect_ifaces
  FAILURES=0

  section "Connection profile"
  if con_exists; then ok "Profile '$CON_NAME' exists."; else fail "Profile '$CON_NAME' not found. Run: sudo $0 setup"; fi
  if con_active; then ok "Profile '$CON_NAME' is active."; else fail "Profile '$CON_NAME' is not active."; fi
  local method
  method="$(nmcli -t -f ipv4.method connection show "$CON_NAME" 2>/dev/null | cut -d: -f2 || true)"
  if [[ "$method" == "shared" ]]; then ok "ipv4.method = shared"; else fail "ipv4.method = '${method:-?}' (expected shared)"; fi

  section "Ethernet link ($LAN_IF)"
  if ip link show "$LAN_IF" 2>/dev/null | grep -q "LOWER_UP"; then
    ok "Carrier detected on $LAN_IF."
  else
    warn "No carrier on $LAN_IF. Plug in a client or switch (check with: sudo ethtool $LAN_IF)."
  fi

  section "LAN address"
  if ip -4 addr show "$LAN_IF" 2>/dev/null | grep -q "inet $LAN_ADDR"; then
    ok "$LAN_IF has $LAN_ADDR"
  else
    fail "$LAN_IF does not have $LAN_ADDR. Current: $(ip -4 -brief addr show "$LAN_IF" 2>/dev/null || echo none)"
  fi

  section "Routing"
  if [[ -n "$WAN_IF" ]]; then
    if ip route show default | grep -q "dev $WAN_IF"; then
      ok "Default route via $WAN_IF (upstream Internet)."
    else
      fail "No default route via $WAN_IF. Upstream Internet is missing."
    fi
  fi
  if ip route show | grep -q "dev $LAN_IF"; then
    ok "LAN route present: $(ip route show | grep "dev $LAN_IF" | head -1)"
  else
    fail "No route for the LAN subnet on $LAN_IF."
  fi
  if ip route show default | grep -q "dev $LAN_IF"; then
    fail "A default route exists via $LAN_IF. The LAN interface must NOT have a default gateway."
  fi

  section "IPv4 forwarding"
  if [[ "$(cat /proc/sys/net/ipv4/ip_forward 2>/dev/null)" == "1" ]]; then
    ok "net.ipv4.ip_forward = 1"
  else
    fail "net.ipv4.ip_forward = 0 (NetworkManager enables this when the shared connection is active)."
  fi

  section "DHCP / DNS listeners (ports 67 and 53)"
  if [[ $EUID -eq 0 ]] && command -v ss >/dev/null; then
    local listeners
    listeners="$(ss -ulpn 2>/dev/null | grep -E ':67 |:53 ' || true)"
    if [[ -n "$listeners" ]]; then
      ok "Listeners found:"; printf '%s\n' "$listeners" | sed 's/^/       /'
    else
      fail "Nothing listening on UDP 67/53. Is '$CON_NAME' active with a carrier?"
    fi
  else
    warn "Skipping listener check (needs root and ss)."
  fi

  section "NAT / masquerade rules"
  if [[ $EUID -eq 0 ]] && command -v nft >/dev/null; then
    if nft list ruleset 2>/dev/null | grep -qi "masquerade"; then
      ok "nftables masquerade rule present."
    elif command -v iptables >/dev/null && iptables -t nat -S 2>/dev/null | grep -qi "MASQUERADE"; then
      ok "iptables MASQUERADE rule present."
    else
      fail "No masquerade rule found (nft list ruleset / iptables -t nat -S)."
    fi
  else
    warn "Skipping firewall check (needs root and nft)."
  fi

  section "Result"
  if [[ $FAILURES -eq 0 ]]; then
    ok "Server verification passed. Clients on $LAN_IF should get ${LAN_IP%.*}.x addresses via DHCP."
  else
    fail "$FAILURES check(s) failed. See README-NETWORK-SERVER.md section 8 (Troubleshooting)."
    return 1
  fi
}

do_status() {
  detect_ifaces
  section "Devices";      nmcli device status
  section "Connections";  nmcli connection show
  section "IPv4 addresses"; ip -4 -brief addr
  section "Routes";       ip route
  do_clients
}

do_clients() {
  detect_ifaces
  section "Devices seen on $LAN_IF (ARP neighbours)"
  ip neigh show dev "$LAN_IF" || true
  local leases
  for leases in /var/lib/NetworkManager/dnsmasq-"$LAN_IF".leases /var/lib/misc/dnsmasq.leases; do
    if [[ -r "$leases" ]]; then
      section "DHCP leases ($leases)"
      cat "$leases"
    fi
  done
}

do_restart() {
  need_root
  detect_ifaces
  nmcli connection down "$CON_NAME" || true
  nmcli connection up "$CON_NAME"
  ok "Connection '$CON_NAME' restarted."
}

do_down() {
  need_root
  nmcli connection down "$CON_NAME" && ok "Connection '$CON_NAME' deactivated."
}

do_remove() {
  need_root
  if con_exists; then
    nmcli connection down "$CON_NAME" >/dev/null 2>&1 || true
    nmcli connection delete "$CON_NAME"
    ok "Profile '$CON_NAME' deleted."
  else
    warn "Profile '$CON_NAME' does not exist; nothing to remove."
  fi
}

# Find the original Ethernet profile for LAN_IF: --orig, else netplan-<iface>,
# else any other 802-3-ethernet profile whose interface-name is LAN_IF.
detect_orig_con() {
  [[ -n "$ORIG_CON" ]] && return 0
  if nmcli -t -f NAME connection show | grep -qx -- "netplan-$LAN_IF"; then
    ORIG_CON="netplan-$LAN_IF"
    return 0
  fi
  local name
  while IFS= read -r name; do
    [[ "$name" == "$CON_NAME" ]] && continue
    if [[ "$(nmcli -t -f connection.interface-name connection show "$name" 2>/dev/null | cut -d: -f2)" == "$LAN_IF" ]]; then
      ORIG_CON="$name"
      return 0
    fi
  done < <(nmcli -t -f NAME,TYPE connection show | awk -F: '$2=="802-3-ethernet"{print $1}')
}

do_restore() {
  need_root
  detect_ifaces
  FAILURES=0

  section "Step 1 - Existing connections"
  nmcli connection show
  if con_exists; then
    ok "Profile '$CON_NAME' exists and will be removed."
  else
    warn "Profile '$CON_NAME' does not exist; nothing to remove, continuing with verification."
  fi
  detect_orig_con
  if [[ -n "$ORIG_CON" ]]; then
    info "Original Ethernet profile: $ORIG_CON"
  else
    warn "No original Ethernet profile found for $LAN_IF (pass one with --orig <name>). Step 4 will be skipped."
  fi

  section "Step 2 - Deactivate $CON_NAME"
  if con_active; then
    nmcli connection down "$CON_NAME" && ok "Connection '$CON_NAME' deactivated."
  else
    info "'$CON_NAME' is not active."
  fi

  section "Step 3 - Delete $CON_NAME profile"
  if con_exists; then
    nmcli connection delete "$CON_NAME" && ok "Profile '$CON_NAME' deleted."
  else
    info "Nothing to delete."
  fi

  section "Step 4 - Reactivate original Ethernet profile"
  if [[ -n "$ORIG_CON" ]]; then
    if nmcli connection up "$ORIG_CON"; then
      ok "Connection '$ORIG_CON' is up."
    else
      warn "Could not activate '$ORIG_CON' (no carrier on $LAN_IF?). It will activate when a cable is connected."
    fi
  else
    info "Skipped."
  fi

  section "Step 5 - Verify restored configuration"
  nmcli device status
  echo
  ip -4 -brief addr
  echo
  ip route
  echo
  if con_exists; then fail "Profile '$CON_NAME' still exists."; else ok "Profile '$CON_NAME' no longer exists."; fi
  if ip -4 addr show "$LAN_IF" 2>/dev/null | grep -q "inet $LAN_ADDR"; then
    fail "$LAN_IF still has $LAN_ADDR."
  else
    local cur
    cur="$(ip -4 -o addr show "$LAN_IF" 2>/dev/null | awk '{print $4}' | tr '\n' ' ')"
    ok "$LAN_IF no longer has $LAN_ADDR (current: ${cur:-none})"
  fi
  if [[ -n "$ORIG_CON" ]]; then
    if nmcli -t -f NAME connection show --active | grep -qx -- "$ORIG_CON"; then
      ok "$LAN_IF uses '$ORIG_CON'."
    else
      warn "'$ORIG_CON' is not active (usually because $LAN_IF has no carrier)."
    fi
  fi
  if [[ -n "$WAN_IF" ]]; then
    if ip -4 addr show "$WAN_IF" 2>/dev/null | grep -q "inet "; then
      ok "Wi-Fi $WAN_IF has $(ip -4 -brief addr show "$WAN_IF" | awk '{print $3}')"
    else
      fail "Wi-Fi $WAN_IF has no IPv4 address."
    fi
    if ip route show default | grep -q "dev $WAN_IF"; then
      ok "Default route via $WAN_IF."
    else
      fail "No default route via $WAN_IF."
    fi
    if ping -c 2 -W 2 8.8.8.8 >/dev/null 2>&1; then
      ok "Internet reachable over Wi-Fi (8.8.8.8)."
    else
      fail "8.8.8.8 unreachable over Wi-Fi."
    fi
  fi
  local bridges
  bridges="$(ip -brief link show type bridge 2>/dev/null | awk '{print $1}' | tr '\n' ' ')"
  [[ -n "$bridges" ]] && info "Bridges left untouched: $bridges"

  section "Result"
  if [[ $FAILURES -eq 0 ]]; then
    ok "Restoration complete. The laptop is ready to repeat the exercise: sudo $0 setup"
  else
    fail "$FAILURES check(s) failed. See README-NETWORK-SERVER-DELETE.md."
    return 1
  fi
}

do_logs() {
  journalctl -u NetworkManager -n 100 --no-pager
}

case "$ACTION" in
  setup)   do_setup ;;
  verify)  do_verify ;;
  status)  do_status ;;
  clients) do_clients ;;
  restart) do_restart ;;
  down)    do_down ;;
  remove)  do_remove ;;
  restore) do_restore ;;
  logs)    do_logs ;;
esac
