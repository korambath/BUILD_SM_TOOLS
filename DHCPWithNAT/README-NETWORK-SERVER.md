# Ubuntu Network Server – DHCP and NAT

## 1. Overview

This document describes how to configure an Ubuntu Linux laptop as a DHCP server and NAT router.

The Ubuntu laptop shares its Wi-Fi Internet connection with other computers connected through its Ethernet interface.

The configuration uses NetworkManager **shared connection mode**. NetworkManager automatically manages:

- DHCP address assignment.
- DNS forwarding.
- IPv4 forwarding.
- NAT (IP masquerading).
- Firewall rules required for connection sharing.

No separate DHCP server installation or manually maintained NAT scripts are required.

> **Quick start:** the companion script [`network-server-setup.sh`](network-server-setup.sh) automates sections 3–6 of this document:
>
> ```bash
> sudo ./network-server-setup.sh setup
> sudo ./network-server-setup.sh verify
> ```
>
> Run `./network-server-setup.sh --help` for all options.

## 2. Network Architecture

### Physical connections

| Interface | Device   | Role                  |
|-----------|----------|-----------------------|
| `wlo1`    | Wi-Fi    | Internet / WAN        |
| `eno2`    | Ethernet | Local network / LAN   |

### IP addressing

| Parameter          | Value                          |
|--------------------|--------------------------------|
| LAN network        | `10.42.0.0/24`                 |
| Server LAN address | `10.42.0.1`                    |
| Subnet mask        | `255.255.255.0`                |
| DHCP               | NetworkManager                 |
| DNS                | NetworkManager DNS forwarding  |
| NAT                | Enabled                        |
| Upstream gateway   | Provided by Wi-Fi DHCP         |

The downstream DHCP clients receive addresses from the `10.42.0.0/24` subnet.

Example:

```text
10.42.0.1     Ubuntu network server
10.42.0.100   DHCP client
10.42.0.101   DHCP client
10.42.0.102   DHCP client
```

The exact DHCP address range is managed by NetworkManager.

## 3. Initial Network Configuration

Check the network interfaces:

```bash
nmcli device status
```

Expected interfaces:

```text
wlo1    wifi       connected
eno2    ethernet   connected or disconnected
```

Check the current IP configuration:

```bash
ip -4 addr
ip route
```

Confirm that Wi-Fi provides the default Internet route.

For example:

```text
default via 192.168.1.1 dev wlo1
```

## 4. Configure Ethernet as a Shared Network

Create a NetworkManager shared connection:

```bash
sudo nmcli connection add \
  type ethernet \
  ifname eno2 \
  con-name LAN-Shared \
  ipv4.method shared \
  ipv4.addresses 10.42.0.1/24 \
  ipv6.method disabled \
  connection.autoconnect yes
```

This creates the LAN connection profile.

### Activate the connection

```bash
sudo nmcli connection up LAN-Shared
```

The Ethernet interface should now have:

```text
10.42.0.1/24
```

Verify:

```bash
ip -4 addr show eno2
```

## 5. Configure Automatic Startup

Make sure the connection automatically activates when Ethernet is available:

```bash
sudo nmcli connection modify LAN-Shared \
  connection.autoconnect yes
```

Check the configuration:

```bash
nmcli connection show LAN-Shared
```

The existing `netplan-eno2` profile can remain installed but inactive.

**Do not activate both Ethernet profiles simultaneously.**

## 6. Verify DHCP and NAT

### Check the Ethernet address

```bash
ip -4 addr show eno2
```

Expected:

```text
inet 10.42.0.1/24
```

### Check routing

```bash
ip route
```

Expected routes include:

```text
default via 192.168.1.1 dev wlo1
10.42.0.0/24 dev eno2
```

### Check DHCP and DNS services

```bash
sudo ss -ulpn | grep -E ':67|:53'
```

NetworkManager may use its internal shared-network helper or DNS-related service depending on the Ubuntu version.

### Inspect firewall rules

```bash
sudo nft list ruleset
```

NetworkManager should create the necessary forwarding and masquerading rules for the shared connection.

## 7. Connect Client Computers

Connect client computers to the server's Ethernet interface.

This can be done using:

- A direct Ethernet cable.
- An Ethernet switch connected to the server.

Multiple clients can connect through the switch.

Client computers should be configured to obtain their IPv4 addresses automatically using DHCP (see [README-NETWORK-CLIENT.md](README-NETWORK-CLIENT.md)).

Example network:

```text
                  Internet
                     |
                  Wi-Fi
                     |
              Ubuntu Server
               DHCP + NAT
               10.42.0.1
                     |
                  Ethernet
                     |
                 Ethernet
                   Switch
                /    |    \
               /     |     \
          Client  Client  Client
```

## 8. Troubleshooting

### Check the Ethernet connection

```bash
sudo ethtool eno2
```

Look for:

```text
Link detected: yes
```

If the result is `no`, check the Ethernet cable, switch, and physical port.

### Restart the shared connection

```bash
sudo nmcli connection down LAN-Shared
sudo nmcli connection up LAN-Shared
```

### Inspect NetworkManager logs

```bash
journalctl -u NetworkManager -n 100 --no-pager
```

### Check connected clients

```bash
ip neigh show dev eno2
```

This shows neighboring devices that have communicated with the server.

### Check for subnet conflicts

The server uses:

```text
10.42.0.0/24
```

Avoid using this subnet for another network interface or Docker network on the same host.

## 9. Important Configuration Notes

- Wi-Fi is the upstream Internet connection.
- Ethernet is the downstream LAN connection.
- Do not configure a default gateway manually on the LAN interface.
- Do not install another DHCP server on the same LAN unless NetworkManager's DHCP service is disabled.
- Keep the LAN subnet consistent across all clients.
- Docker bridge networks should remain separate from the LAN subnet.

## 10. Useful Commands

| Purpose                    | Command                                        |
|----------------------------|------------------------------------------------|
| Show interfaces            | `nmcli device status`                          |
| Show connections           | `nmcli connection show`                        |
| Show IP addresses          | `ip -4 addr`                                   |
| Show routes                | `ip route`                                     |
| Activate LAN               | `sudo nmcli connection up LAN-Shared`          |
| Deactivate LAN             | `sudo nmcli connection down LAN-Shared`        |
| Check Ethernet link        | `sudo ethtool eno2`                            |
| Check neighbors            | `ip neigh show dev eno2`                       |
| Check NetworkManager logs  | `journalctl -u NetworkManager -n 100`          |

## 11. Expected Final Configuration

```text
Upstream Wi-Fi:
  Interface: wlo1
  Address:   DHCP from existing Wi-Fi network

Downstream Ethernet:
  Interface: eno2
  Address:   10.42.0.1/24
  DHCP:      Enabled
  DNS:       Enabled
  NAT:       Enabled

LAN subnet:
  10.42.0.0/24
```

The Ubuntu laptop now acts as a small DHCP server and NAT router for all computers connected to its Ethernet LAN.
