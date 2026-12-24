"""Fails if this container has a connection to an address outside the home (Linux only).
Run inside the voice and the ears by compose-smoke.sh: both must work offline."""

import ipaddress
import sys


def address(there: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """An address as /proc/net writes it: hex, each group of 4 bytes backwards."""
    groups = [bytes.fromhex(there[i : i + 8])[::-1] for i in range(0, len(there), 8)]
    ip = ipaddress.ip_address(b"".join(groups))
    return getattr(ip, "ipv4_mapped", None) or ip


found = set()
for table in ("tcp", "tcp6"):
    with open(f"/proc/net/{table}") as f:
        found |= {address(line.split()[2].split(":")[0]) for line in f.readlines()[1:]}
if outside := sorted(str(ip) for ip in found if ip.is_global):
    print("connected to the outside:", *outside)
    sys.exit(1)
