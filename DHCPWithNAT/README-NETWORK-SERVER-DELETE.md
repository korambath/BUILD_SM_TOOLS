# Ubuntu Network Server – Restore Original Configuration

## Purpose

This document describes how to remove the DHCP/NAT server configuration and restore the original Ethernet configuration.

The instructions apply to **Laptop 1**.

> **Quick start:** the companion script [`network-server-setup.sh`](network-server-setup.sh) automates steps 1–5 of this document:
>
> ```bash
> sudo ./network-server-setup.sh restore
> ```
>
> It deactivates and deletes `LAN-Shared`, reactivates the original Ethernet profile (auto-detected, or given with `--orig netplan-eno2`), and verifies the result. Use `remove` instead if you only want the profile deleted without reactivating the original one.

## Original Network Configuration

| Item | Value |
|------|-------|
| Wi-Fi interface | `wlo1` |
| Wi-Fi connection | `spec2017-5G` |
| Wi-Fi address | DHCP from existing Wi-Fi network |
| Ethernet interface | `eno2` |
| Original Ethernet connection | `netplan-eno2` |
| Original Ethernet configuration | Netplan / NetworkManager managed |
| Additional interfaces | Docker bridges are left untouched |

## Configuration Created for DHCP/NAT

| Item | Value |
|------|-------|
| Connection name | `LAN-Shared` |
| Ethernet interface | `eno2` |
| LAN address | `10.42.0.1/24` |
| IPv4 method | `shared` |
| IPv6 method | `disabled` |
| Autoconnect | `yes` |

## Step 1 – Check Existing Connections

Run:

```bash
nmcli connection show
```

Confirm that these connections exist:

```text
spec2017-5G
netplan-eno2
LAN-Shared
```

## Step 2 – Stop the DHCP/NAT Connection

Run:

```bash
sudo nmcli connection down LAN-Shared
```

This deactivates the shared Ethernet connection.

## Step 3 – Delete the DHCP/NAT Profile

Run:

```bash
sudo nmcli connection delete LAN-Shared
```

This removes the NetworkManager profile created for DHCP/NAT.

It does **not** delete the original Netplan configuration.

## Step 4 – Restore the Original Ethernet Profile

Run:

```bash
sudo nmcli connection up netplan-eno2
```

This restores the original Ethernet connection profile.

## Step 5 – Verify the Restored Configuration

Check NetworkManager:

```bash
nmcli device status
```

Check Ethernet address:

```bash
ip -4 addr show eno2
```

Check routing:

```bash
ip route
```

Check remaining connections:

```bash
nmcli connection show
```

The following should be true:

- Wi-Fi remains connected.
- Ethernet uses `netplan-eno2`.
- `LAN-Shared` no longer exists.
- Docker bridges remain unchanged.
- The `10.42.0.1/24` shared-network configuration is no longer active.

### Note about the original Ethernet address

Before configuring DHCP/NAT, `eno2` had:

```text
169.254.216.150/16
```

This was an automatically assigned link-local address.

After restoration, the address may be different depending on the physical Ethernet connection and network configuration.

If the Ethernet cable is disconnected, the interface may have no IPv4 address.

## Step 6 – Verify Automatic Startup Settings

The `LAN-Shared` profile has been deleted, so it cannot start automatically after reboot.

The original Wi-Fi and Netplan configurations remain in place.

## Step 7 – Optional Reboot Test

Reboot the server:

```bash
sudo reboot
```

After reboot, check:

```bash
nmcli device status
ip -4 addr show wlo1
ip -4 addr show eno2
ip route
```

The original Wi-Fi Internet connection should work as before.

## Important

Do **not** delete or modify:

- `spec2017-5G`
- `netplan-eno2`
- Docker bridge connections
- Netplan YAML configuration

These are part of the original system configuration.

## Restoration Complete

Laptop 1 is now ready to repeat the DHCP/NAT configuration exercise from the beginning (see [README-NETWORK-REPEAT-EXERCISE.md](README-NETWORK-REPEAT-EXERCISE.md)).
