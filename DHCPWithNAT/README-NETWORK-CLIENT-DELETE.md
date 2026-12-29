# Ubuntu Network Client – Restore Original Configuration

## Purpose

This document describes how to remove the DHCP client profile created for the Ethernet interface and restore the original client configuration.

The instructions apply to **Laptop 2** (`ubuntu26dt`).

> **Quick start:** the companion script [`network-client-setup.sh`](network-client-setup.sh) automates steps 1–5 of this document:
>
> ```bash
> sudo ./network-client-setup.sh restore
> ```
>
> It deactivates and deletes `DHCP-LAN`, resets the Wi-Fi route metric if `setup --prefer-ethernet` had changed it, and verifies that Wi-Fi Internet works. Use `remove` instead if you only want the profile deleted.

## Original Network Configuration

| Item | Value |
|------|-------|
| Wi-Fi interface | `wlp3s0` |
| Wi-Fi connection | `spec2017-5G` |
| Wi-Fi address | DHCP from existing Wi-Fi network |
| Ethernet interface | `enp2s0` |
| Original Ethernet configuration | No `DHCP-LAN` profile |

## Configuration Created for DHCP Client

| Item | Value |
|------|-------|
| Connection name | `DHCP-LAN` |
| Ethernet interface | `enp2s0` |
| IPv4 method | `auto` |
| IPv6 method | `disabled` |
| Autoconnect | `yes` |

## Step 1 – Check Existing Connections

Run:

```bash
nmcli connection show
```

Confirm that `DHCP-LAN` exists.

## Step 2 – Deactivate the DHCP Connection

Run:

```bash
sudo nmcli connection down DHCP-LAN
```

This disconnects the Ethernet DHCP client profile.

## Step 3 – Delete the DHCP Connection Profile

Run:

```bash
sudo nmcli connection delete DHCP-LAN
```

This removes the NetworkManager profile created for the DHCP client.

## Step 4 – Verify the Restored Configuration

Check NetworkManager:

```bash
nmcli device status
```

Check Ethernet address:

```bash
ip -4 addr show enp2s0
```

Check connections:

```bash
nmcli connection show
```

The following should be true:

- Wi-Fi remains connected.
- `DHCP-LAN` no longer exists.
- No `DHCP-LAN` connection is active.
- The original Wi-Fi configuration remains unchanged.

The Ethernet interface may remain `UP` without an IPv4 address.

## Step 5 – Verify Wi-Fi Connectivity

Run:

```bash
ip -4 addr show wlp3s0
```

Check routing:

```bash
ip route
```

Test Internet access:

```bash
ping -c 4 8.8.8.8
ping -c 4 google.com
```

Wi-Fi Internet access should work as it did before the exercise.

## Step 6 – Optional Reboot Test

Reboot the client:

```bash
sudo reboot
```

After reboot, check:

```bash
nmcli device status
ip -4 addr show wlp3s0
ip -4 addr show enp2s0
ip route
```

The original Wi-Fi connection should automatically reconnect.

## Important

Do **not** delete or modify:

- `spec2017-5G`
- Original Wi-Fi configuration
- Netplan YAML configuration
- Other NetworkManager profiles

Only the `DHCP-LAN` profile created during this exercise should be removed.

## Restoration Complete

Laptop 2 is now ready to repeat the DHCP client configuration exercise from the beginning (see [README-NETWORK-REPEAT-EXERCISE.md](README-NETWORK-REPEAT-EXERCISE.md)).
