# Recommended Exercise Sequence

You now have four documents:

| Document | Purpose |
|----------|---------|
| [README-NETWORK-SERVER.md](README-NETWORK-SERVER.md) | Configure DHCP/NAT server |
| [README-NETWORK-CLIENT.md](README-NETWORK-CLIENT.md) | Configure DHCP client |
| [README-NETWORK-SERVER-DELETE.md](README-NETWORK-SERVER-DELETE.md) | Restore server |
| [README-NETWORK-CLIENT-DELETE.md](README-NETWORK-CLIENT-DELETE.md) | Restore client |

I recommend following this sequence when repeating the exercise:

1. Run the server DELETE instructions.
2. Run the client DELETE instructions.
3. Verify that both laptops have returned to normal Wi-Fi operation.
4. Follow the server README to enable DHCP/NAT.
5. Follow the client README to enable DHCP.
6. Connect Ethernet and test DHCP, DNS, and Internet access.

**One precaution:** the original Ethernet configuration on Laptop 1 used a link-local address rather than a normal DHCP address. The restoration procedure preserves that original behavior; it does not turn Ethernet into a DHCP client.

This gives you a repeatable exercise with a clean starting point and a documented rollback procedure.

## Running the Sequence with the Scripts

The same six steps, using the two companion scripts. The exercise spans two laptops, so there is no single script for it; run each command on the laptop named.

| Step | Laptop | Command |
|------|--------|---------|
| 1. Restore server | Laptop 1 (server) | `sudo ./network-server-setup.sh restore` |
| 2. Restore client | Laptop 2 (client) | `sudo ./network-client-setup.sh restore` |
| 3. Verify Wi-Fi operation | Both | `./network-server-setup.sh status` / `./network-client-setup.sh status` (the `restore` actions already ping the Internet over Wi-Fi) |
| 4. Enable DHCP/NAT | Laptop 1 (server) | `sudo ./network-server-setup.sh setup` |
| 5. Enable DHCP client | Laptop 2 (client) | `sudo ./network-client-setup.sh setup` (add `--prefer-ethernet` to route Internet through the server) |
| 6. Connect Ethernet and test | Laptop 2 (client) | `./network-client-setup.sh verify` then `./network-client-setup.sh test` |

On the server, `sudo ./network-server-setup.sh clients` lists the devices that obtained a lease.
