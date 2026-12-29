# Ubuntu Network Client – DHCP Configuration

## 1. Overview

This document describes how to configure an Ubuntu Linux laptop as a DHCP client connected to an Ubuntu DHCP/NAT network server.

The client obtains its IP address, subnet configuration, gateway, and DNS settings automatically from the network server.

No static IP configuration is required.

> **Quick start:** the companion script [`network-client-setup.sh`](network-client-setup.sh) automates sections 3–8 of this document:
>
> ```bash
> sudo ./network-client-setup.sh setup
> ./network-client-setup.sh test
> ```
>
> Run `./network-client-setup.sh --help` for all options.

## 2. Network Architecture

The client connects to the Ethernet LAN provided by the Ubuntu network server (see [README-NETWORK-SERVER.md](README-NETWORK-SERVER.md)).

| Parameter                 | Value              |
|---------------------------|--------------------|
| Network server            | Ubuntu Laptop 1    |
| Server Ethernet interface | `eno2`             |
| Server LAN IP             | `10.42.0.1`        |
| LAN subnet                | `10.42.0.0/24`     |
| Client Ethernet interface | `enp2s0`           |
| Client addressing         | DHCP               |
| Client gateway            | `10.42.0.1`        |

Example:

```text
Ubuntu Network Server
       10.42.0.1
            |
         Ethernet
            |
      Ethernet Switch
            |
         Ethernet
            |
     Ubuntu Network Client
       10.42.0.130
```

## 3. Identify Network Interfaces

Run:

```bash
nmcli device status
```

Example:

```text
DEVICE      TYPE      STATE
wlp3s0      wifi      connected
enp2s0      ethernet  disconnected
lo          loopback  connected
```

In this example:

- `wlp3s0` is the client's Wi-Fi interface.
- `enp2s0` is the Ethernet interface connected to the network server.

The Ethernet interface name may differ on other computers.

## 4. Create a DHCP Client Connection

Create a NetworkManager Ethernet connection:

```bash
sudo nmcli connection add \
  type ethernet \
  ifname enp2s0 \
  con-name DHCP-LAN \
  ipv4.method auto \
  ipv6.method disabled \
  connection.autoconnect yes
```

This configures Ethernet to obtain its IPv4 configuration automatically.

## 5. Activate the DHCP Connection

```bash
sudo nmcli connection up DHCP-LAN
```

If the Ethernet cable is disconnected, NetworkManager may report:

```text
No suitable device found for this connection
device has no carrier
```

Connect the Ethernet cable and try again.

## 6. Verify DHCP Address Assignment

Run:

```bash
ip -4 addr show enp2s0
```

Expected output:

```text
inet 10.42.0.130/24
```

The address will vary depending on the DHCP lease assigned by the server.

Other possible addresses:

```text
10.42.0.100
10.42.0.101
10.42.0.102
```

The client should receive an address in:

```text
10.42.0.0/24
```

## 7. Verify Default Gateway

Run:

```bash
ip route
```

Expected LAN routing:

```text
10.42.0.0/24 dev enp2s0
default via 10.42.0.1 dev enp2s0
```

If Wi-Fi is also connected, the client may have another default route through Wi-Fi.

Linux selects routes based on routing metrics and other routing rules.

If the intention is to use the Ethernet network server for Internet access, Ethernet should have the preferred default route.

To prefer Ethernet:

```bash
sudo nmcli connection modify DHCP-LAN \
  ipv4.route-metric 100
```

To give Wi-Fi a higher metric, inspect its connection name first:

```bash
nmcli connection show
```

Then configure its metric as appropriate:

```bash
sudo nmcli connection modify "spec2017-5G" \
  ipv4.route-metric 600
```

Reactivate the affected connections if necessary.

## 8. Test Network Connectivity

### Test the network server

```bash
ping -c 4 10.42.0.1
```

The server should respond.

### Test Internet connectivity

```bash
ping -c 4 8.8.8.8
```

This tests IP connectivity through NAT.

### Test DNS resolution

```bash
ping -c 4 google.com
```

This tests DNS resolution.

Expected result:

- Server responds.
- Internet IP is reachable.
- DNS resolves hostnames.

## 9. Troubleshooting

### Check Ethernet link status

```bash
sudo ethtool enp2s0
```

Expected:

```text
Link detected: yes
```

Also check:

```bash
ip link show enp2s0
```

The interface should show:

```text
UP,LOWER_UP
```

If there is no carrier:

- Check the Ethernet cable.
- Check the switch.
- Check the server Ethernet connection.
- Check the physical Ethernet port.

### Restart DHCP

```bash
sudo nmcli connection down DHCP-LAN
sudo nmcli connection up DHCP-LAN
```

### Check assigned address

```bash
ip -4 addr show enp2s0
```

### Check routes

```bash
ip route
```

### Check NetworkManager logs

```bash
journalctl -u NetworkManager -n 100 --no-pager
```

### Check the network server

On the server, verify:

```bash
ip -4 addr show eno2
```

It should show:

```text
10.42.0.1/24
```

Also verify that the shared connection is active:

```bash
nmcli connection show --active
```

## 10. Automatic Startup

The connection was created with:

```text
connection.autoconnect yes
```

NetworkManager will automatically activate the DHCP client profile when the Ethernet connection becomes available.

Verify:

```bash
nmcli connection show DHCP-LAN
```

## 11. Useful Commands

| Purpose              | Command                                      |
|----------------------|----------------------------------------------|
| Show interfaces      | `nmcli device status`                        |
| Show connections     | `nmcli connection show`                      |
| Activate DHCP        | `sudo nmcli connection up DHCP-LAN`          |
| Deactivate DHCP      | `sudo nmcli connection down DHCP-LAN`        |
| Show IP address      | `ip -4 addr show enp2s0`                     |
| Show routes          | `ip route`                                   |
| Check Ethernet link  | `sudo ethtool enp2s0`                        |
| Test server          | `ping 10.42.0.1`                             |
| Test Internet        | `ping 8.8.8.8`                               |
| Test DNS             | `ping google.com`                            |

## 12. Expected Final Configuration

```text
Interface:
  enp2s0

Connection:
  DHCP-LAN

IPv4 method:
  Automatic (DHCP)

Expected subnet:
  10.42.0.0/24

Example assigned IP:
  10.42.0.130

Default gateway:
  10.42.0.1

DNS:
  Provided through DHCP
```

The Ubuntu laptop is now configured as a DHCP client and can communicate with the network server and access the Internet through its NAT connection.
