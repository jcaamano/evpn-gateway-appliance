#!/usr/bin/env python3
"""Render the real IPsec pair and exercise uplink discovery without target or AWS access."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import yaml


def main():
    if Path(sys.argv[0]).name == "ip":
        # IPsec uplinks are inventory-derived; no route probe may run, before or after deploy.
        sys.exit("unexpected uplink probe: " + " ".join(sys.argv[1:]))
    if Path(sys.argv[0]).name == "ping":
        sys.exit("gateway probes must originate in a simulated host namespace")
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="ega-ipsec-pair-") as tmp:
        Path(tmp, "ip").symlink_to(Path(__file__).resolve())
        env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                   ANSIBLE_ROLES_PATH=str(root / "ansible/roles"))
        failed = 0

        def check(name, args, want, success=False):
            nonlocal failed
            result = subprocess.run(["ansible-playbook", *args], env=env, capture_output=True, text=True)
            ok = (result.returncode == 0) == success and want in result.stdout + result.stderr
            print(("ok  " if ok else "FAIL") + " " + name)
            if not ok:
                print((result.stdout + result.stderr)[-4000:])
                failed += 1

        check("IPsec pair uses both tunnel uplinks without probing routes",
              ["-i", str(root / "test/e2e/inventory/ipsec/hosts.yml"), str(root / "test/ipsec/render.yml")],
              "failed=0", success=True)
        inventory = yaml.safe_load((root / "ansible/extensions/molecule/deploy/validation/inventory-ipsec.yml").read_text())
        inventory["all"]["vars"]["evpn_transport_network_cidr"] = "10.44.44.0/24"
        appliances = inventory["all"]["children"]["onprem"]["hosts"]
        local = appliances["appliance-valid"]
        peer = appliances["appliance-peer"]
        inv = Path(tmp, "hosts.yml")
        for limit in ("relay-valid", "appliance-valid"):
            for local_network, address, network, want in (
                    ("10.44.44.1/32", "10.44.44.5", "10.44.44.5/32", "UNREACHABLE!"),
                    ("10.44.44.0/30", "10.44.44.5", "10.44.44.4/30", "UNREACHABLE!"),
                    ("10.44.44.1/32", "10.55.55.5", "10.55.55.5/32", "shared provisioning evpn_transport_network_cidr"),
                    ("10.44.44.1/32", "10.44.44.5", "10.44.44.128/25", "inside its own network"),
                    ("10.44.44.1/32", "10.44.44.5", "10.0.0.0/8", "inside the shared provisioning network"),
                    (None, "10.44.44.5", None, "disjoint VTEP networks"),
                    ("10.44.44.1/32", "10.44.44.5", "10.44.44.0/25", "disjoint VTEP networks"),
                    ("10.44.44.0/25", "10.44.44.5", "10.44.44.5/32", "disjoint VTEP networks")):
                peer["evpn_bgp_ip"] = address
                for target, cidr in ((local, local_network), (peer, network)):
                    if cidr is None:
                        target.pop("evpn_transport_network_cidr", None)
                    else:
                        target["evpn_transport_network_cidr"] = cidr
                inv.write_text(yaml.safe_dump(inventory))
                check("shared VTEP validation under --limit " + limit + ": " + address + " in " + str(network),
                      ["-i", str(inv), str(root / "ansible/playbooks/deploy.yml"), "--limit", limit], want)
        inventory["all"]["vars"]["evpn_transport_network_cidr"] = "0.0.0.0/0"
        inv.write_text(yaml.safe_dump(inventory))
        check("IPsec rejects a shared default route", ["-i", str(inv), str(root / "ansible/playbooks/deploy.yml"),
              "--limit", "relay-valid"], "must not be the default route")
        # Namespace ping remains a real, failing check, and runs on the edge when present.
        inv.write_text(yaml.safe_dump({"all": {"vars": {"ansible_connection": "local"}, "children": {
            "onprem": {"hosts": {"appliance-a": {}, "appliance-b": {}}},
            "edge_hosts": {"hosts": {"edge": {}}}}}}))
        Path(tmp, "ping").symlink_to(Path(__file__).resolve())
        # A separate stub rejects appliance-originated ping and checks the exact namespace command.
        Path(tmp, "ip").unlink()
        Path(tmp, "ip").write_text("#!/bin/sh\n"
                                  '[ "$*" = "netns exec vm-production ping -c 2 -W 3 10.42.1.2" ] || exit 99\n'
                                  'echo namespace-probe\nexit "${PROBE_RC:-0}"\n')
        Path(tmp, "ip").chmod(0o755)
        for rc in (0, 1):
            env["PROBE_RC"] = str(rc)
            check("simulated-host gateway probe rc=" + str(rc),
                  ["-v", "-i", str(inv), str(root / "test/ipsec/healthcheck.yml")],
                  "appliance-b -> edge", success=rc == 0)
        return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
