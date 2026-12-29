#!/usr/bin/env bash
#
# network-client-setup.sh
#
# Configure and test an Ubuntu laptop as a DHCP client of the Ubuntu
# DHCP/NAT network server (see network-server-setup.sh). The client gets its
# IP address, gateway and DNS from the server over Ethernet.
# Companion to README-NETWORK-CLIENT.md.
#
# Usage:
#   sudo ./network-client-setup.sh setup              # create + activate the DHCP connection, then verify
#   sudo ./network-client-setup.sh setup --prefer-ethernet
#                                                     # ...and make Ethernet the preferred Internet route
#   ./network-client-setup.sh verify                  # check carrier, DHCP address, gateway, DNS
#   ./network-client-setup.sh test                    # ping server, ping 8.8.8.8, ping google.com
#   ./network-client-setup.sh status                  # short overview (interfaces, connections, routes)
#   sudo ./network-client-setup.sh restart            # down + up the DHCP connection (renew lease)
#   sudo ./network-client-setup.sh down               # deactivate the DHCP connection
#   sudo ./network-client-setup.sh remove             # delete the DHCP connection profile only
#   sudo ./network-client-setup.sh restore            # remove + reset Wi-Fi metric + verify Wi-Fi Internet
#                                                     # (README-NETWORK-CLIENT-DELETE.md steps 1-5)
#   ./network-client-setup.sh logs                    # last 100 NetworkManager log lines
#
# Options (all optional; the Ethernet interface is auto-detected when omitted):
#   --lan <iface>       Ethernet interface            (default: first ethernet device, e.g. enp2s0)
#   --wan <iface>       Wi-Fi interface, used by 'restore' (default: first wifi device, e.g. wlp3s0)
#   --con <name>        NetworkManager profile name   (default: DHCP-LAN)
#   --server <ip>       Network server LAN address    (default: 10.42.0.1)
#   --subnet <cidr>     Expected LAN subnet           (default: 10.42.0.0/24)
#   --prefer-ethernet   With 'setup': set ipv4.route-metric 100 on the DHCP profile and 600 on the
#                       active Wi-Fi profile so Internet traffic goes through the server
#   -h, --help          Show this help
#
set -euo pipefail

CON_NAME="DHCP-LAN"
SERVER_IP="10.42.0.1"
SUBNET="10.42.0.0/24"
LAN_IF=""
WAN_IF=""
PREFER_ETH=0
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
    setup|verify|test|status|restart|down|remove|restore|logs) ACTION="$1" ;;
    --lan)    LAN_IF="${2:-}";    shift ;;
    --wan)    WAN_IF="${2:-}";    shift ;;
    --con)    CON_NAME="${2:-}";  shift ;;
    --server) SERVER_IP="${2:-}"; shift ;;
    --subnet) SUBNET="${2:-}";    shift ;;
    --prefer-ethernet) PREFER_ETH=1 ;;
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
  if [[ -z "$LAN_IF" ]]; then
    LAN_IF="$(nmcli -t -f DEVICE,TYPE device status | awk -F: '$2=="ethernet"{print $1; exit}')"
  fi
  [[ -n "$LAN_IF" ]] || die "No Ethernet interface found. Pass one with --lan <iface>."
  info "Ethernet interface  : $LAN_IF"
  info "Connection profile  : $CON_NAME"
  info "Network server      : $SERVER_IP"
  info "Expected subnet     : $SUBNET"
}

con_exists() { nmcli -t -f NAME connection show | grep -qx -- "$CON_NAME"; }
con_active() { nmcli -t -f NAME connection show --active | grep -qx -- "$CON_NAME"; }

# Returns 0 if dotted-quad $1 lies inside CIDR $2 (IPv4 only).
ip_in_subnet() {
  local ip="$1" cidr="$2" net prefix a b c d n1 n2 mask
  net="${cidr%%/*}"; prefix="${cidr##*/}"
  IFS=. read -r a b c d <<<"$ip";  n1=$(( (a<<24) | (b<<16) | (c<<8) | d ))
  IFS=. read -r a b c d <<<"$net"; n2=$(( (a<<24) | (b<<16) | (c<<8) | d ))
  mask=$(( prefix == 0 ? 0 : (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF ))
  [[ $(( n1 & mask )) -eq $(( n2 & mask )) ]]
}

client_ip() { ip -4 -o addr show "$LAN_IF" 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1; }

# ---------- actions -----------------------------------------------------------
do_setup() {
  need_root
  detect_ifaces

  section "Create / update DHCP connection"
  if con_exists; then
    info "Profile '$CON_NAME' already exists; updating its settings."
    nmcli connection modify "$CON_NAME" \
      connection.interface-name "$LAN_IF" \
      ipv4.method auto \
      ipv6.method disabled \
      connection.autoconnect yes
  else
    nmcli connection add \
      type ethernet \
      ifname "$LAN_IF" \
      con-name "$CON_NAME" \
      ipv4.method auto \
      ipv6.method disabled \
      connection.autoconnect yes
  fi
  ok "Profile '$CON_NAME' configured."

  if [[ $PREFER_ETH -eq 1 ]]; then
    section "Route preference"
    nmcli connection modify "$CON_NAME" ipv4.route-metric 100
    ok "$CON_NAME: ipv4.route-metric = 100"
    local wifi_con
    wifi_con="$(nmcli -t -f NAME,TYPE connection show --active | awk -F: '$2=="802-11-wireless"{print $1; exit}')"
    if [[ -n "$wifi_con" ]]; then
      nmcli connection modify "$wifi_con" ipv4.route-metric 600
      ok "Wi-Fi profile '$wifi_con': ipv4.route-metric = 600"
      nmcli connection up "$wifi_con" >/dev/null 2>&1 || warn "Could not reactivate '$wifi_con'; reconnect Wi-Fi to apply the metric."
    else
      warn "No active Wi-Fi connection found; only the Ethernet metric was set."
    fi
  fi

  section "Activate"
  if ip link show "$LAN_IF" | grep -q "LOWER_UP"; then
    nmcli connection up "$CON_NAME"
    ok "Connection '$CON_NAME' is up."
  else
    warn "No carrier on $LAN_IF (cable unplugged?). Autoconnect is set, so the profile activates"
    warn "automatically once the cable is connected. Then run: $0 verify"
    return 0
  fi

  do_verify
}

do_verify() {
  detect_ifaces
  FAILURES=0

  section "Connection profile"
  if con_exists; then ok "Profile '$CON_NAME' exists."; else fail "Profile '$CON_NAME' not found. Run: sudo $0 setup"; fi
  if con_active; then ok "Profile '$CON_NAME' is active."; else fail "Profile '$CON_NAME' is not active."; fi

  section "Ethernet link ($LAN_IF)"
  if ip link show "$LAN_IF" 2>/dev/null | grep -q "LOWER_UP"; then
    ok "Carrier detected on $LAN_IF."
  else
    fail "No carrier on $LAN_IF. Check cable, switch, server port (sudo ethtool $LAN_IF)."
  fi

  section "DHCP address"
  local myip
  myip="$(client_ip)"
  if [[ -z "$myip" ]]; then
    fail "$LAN_IF has no IPv4 address. DHCP lease not received."
  elif ip_in_subnet "$myip" "$SUBNET"; then
    ok "$LAN_IF has $myip (inside $SUBNET)."
  else
    fail "$LAN_IF has $myip, which is outside $SUBNET. Is it plugged into the right network?"
  fi

  section "Routing"
  if ip route show | grep -q "dev $LAN_IF"; then
    ok "LAN route: $(ip route show | grep "dev $LAN_IF" | grep -v default | head -1)"
  else
    fail "No route for the LAN subnet on $LAN_IF."
  fi
  if ip route show default | grep -q "via $SERVER_IP dev $LAN_IF"; then
    ok "Default route via $SERVER_IP on $LAN_IF."
  else
    fail "No default route via $SERVER_IP on $LAN_IF."
  fi
  local best
  best="$(ip route show default | head -1)"
  if [[ "$best" == *"dev $LAN_IF"* ]]; then
    ok "Preferred default route is Ethernet: $best"
  else
    warn "Preferred default route is NOT Ethernet: $best"
    warn "Internet traffic will not go through the server. Use: sudo $0 setup --prefer-ethernet"
  fi

  section "DNS"
  if command -v resolvectl >/dev/null 2>&1; then
    local dns
    dns="$(resolvectl dns "$LAN_IF" 2>/dev/null | sed 's/^[^:]*: *//')"
    if [[ -n "$dns" ]]; then ok "DNS for $LAN_IF: $dns"; else fail "No DNS server configured on $LAN_IF."; fi
  else
    grep -E '^nameserver' /etc/resolv.conf || warn "No nameserver in /etc/resolv.conf"
  fi

  section "Result"
  if [[ $FAILURES -eq 0 ]]; then
    ok "Client verification passed. Run '$0 test' to check connectivity."
  else
    fail "$FAILURES check(s) failed. See README-NETWORK-CLIENT.md section 9 (Troubleshooting)."
    return 1
  fi
}

do_test() {
  detect_ifaces
  FAILURES=0
  local ping_opts="-c 4 -W 2"

  section "1/3 Network server ($SERVER_IP)"
  if ping $ping_opts "$SERVER_IP" >/dev/null 2>&1; then
    ok "Server $SERVER_IP responds."
  else
    fail "Server $SERVER_IP does not respond. Check the cable and that the server's shared connection is up."
  fi

  section "2/3 Internet via NAT (8.8.8.8)"
  if ping $ping_opts 8.8.8.8 >/dev/null 2>&1; then
    ok "8.8.8.8 reachable (NAT works)."
  else
    fail "8.8.8.8 unreachable. On the server check Wi-Fi Internet, ip_forward and masquerade rules."
  fi

  section "3/3 DNS resolution (google.com)"
  if ping $ping_opts google.com >/dev/null 2>&1; then
    ok "google.com resolves and responds (DNS works)."
  else
    fail "google.com failed. If 8.8.8.8 worked, DNS forwarding on the server is the problem."
  fi

  section "Route actually used for Internet"
  local via
  via="$(ip route get 8.8.8.8 2>/dev/null | head -1 || true)"
  info "${via:-unknown}"
  if [[ "$via" == *"dev $LAN_IF"* ]]; then
    ok "Internet traffic goes through the server on $LAN_IF."
  else
    warn "Internet traffic does NOT go through $LAN_IF (probably Wi-Fi). Use: sudo $0 setup --prefer-ethernet"
  fi

  section "Result"
  if [[ $FAILURES -eq 0 ]]; then
    ok "All connectivity tests passed."
  else
    fail "$FAILURES test(s) failed."
    return 1
  fi
}

do_status() {
  detect_ifaces
  section "Devices";        nmcli device status
  section "Connections";    nmcli connection show
  section "IPv4 addresses"; ip -4 -brief addr
  section "Routes";         ip route
}

do_restart() {
  need_root
  detect_ifaces
  nmcli connection down "$CON_NAME" || true
  nmcli connection up "$CON_NAME"
  ok "Connection '$CON_NAME' restarted; new lease: $(client_ip)"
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

do_restore() {
  need_root
  detect_ifaces
  FAILURES=0
  if [[ -z "$WAN_IF" ]]; then
    WAN_IF="$(nmcli -t -f DEVICE,TYPE device status | awk -F: '$2=="wifi"{print $1; exit}')"
  fi
  info "Wi-Fi interface     : ${WAN_IF:-<none>}"

  section "Step 1 - Existing connections"
  nmcli connection show
  if con_exists; then
    ok "Profile '$CON_NAME' exists and will be removed."
  else
    warn "Profile '$CON_NAME' does not exist; nothing to remove, continuing with verification."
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

  # Undo the Wi-Fi metric change made by 'setup --prefer-ethernet', if any.
  # Only a metric of exactly 600 (the value this script sets) is reset.
  section "Wi-Fi route metric"
  local wifi_con metric
  wifi_con="$(nmcli -t -f NAME,TYPE connection show --active | awk -F: '$2=="802-11-wireless"{print $1; exit}')"
  if [[ -n "$wifi_con" ]]; then
    metric="$(nmcli -t -f ipv4.route-metric connection show "$wifi_con" 2>/dev/null | cut -d: -f2)"
    if [[ "$metric" == "600" ]]; then
      nmcli connection modify "$wifi_con" ipv4.route-metric -1
      nmcli connection up "$wifi_con" >/dev/null 2>&1 || warn "Could not reactivate '$wifi_con'; reconnect Wi-Fi to apply."
      ok "Wi-Fi profile '$wifi_con': ipv4.route-metric reset from 600 to default (-1)."
    else
      info "Wi-Fi profile '$wifi_con' metric is '${metric:--1}'; left unchanged."
    fi
  else
    info "No active Wi-Fi connection."
  fi

  section "Step 4 - Verify restored configuration"
  nmcli device status
  echo
  ip -4 -brief addr
  echo
  ip route
  echo
  if con_exists; then fail "Profile '$CON_NAME' still exists."; else ok "Profile '$CON_NAME' no longer exists."; fi
  if con_active; then fail "Profile '$CON_NAME' is still active."; else ok "No '$CON_NAME' connection is active."; fi
  local myip
  myip="$(client_ip)"
  if [[ -n "$myip" ]] && ip_in_subnet "$myip" "$SUBNET"; then
    fail "$LAN_IF still has $myip from the exercise subnet $SUBNET."
  else
    ok "$LAN_IF has no address from $SUBNET (current: ${myip:-none})."
  fi

  section "Step 5 - Verify Wi-Fi connectivity"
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
    if ping -c 4 -W 2 8.8.8.8 >/dev/null 2>&1; then ok "8.8.8.8 reachable over Wi-Fi."; else fail "8.8.8.8 unreachable over Wi-Fi."; fi
    if ping -c 4 -W 2 google.com >/dev/null 2>&1; then ok "google.com resolves and responds."; else fail "google.com failed over Wi-Fi."; fi
  else
    warn "No Wi-Fi interface found; skipping Wi-Fi connectivity checks (pass --wan <iface>)."
  fi

  section "Result"
  if [[ $FAILURES -eq 0 ]]; then
    ok "Restoration complete. The laptop is ready to repeat the exercise: sudo $0 setup"
  else
    fail "$FAILURES check(s) failed. See README-NETWORK-CLIENT-DELETE.md."
    return 1
  fi
}

do_logs() {
  journalctl -u NetworkManager -n 100 --no-pager
}

case "$ACTION" in
  setup)   do_setup ;;
  verify)  do_verify ;;
  test)    do_test ;;
  status)  do_status ;;
  restart) do_restart ;;
  down)    do_down ;;
  remove)  do_remove ;;
  restore) do_restore ;;
  logs)    do_logs ;;
esac
