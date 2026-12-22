#!/usr/bin/env python3
"""Transport preflight and ping-baseline cases against canned inputs: run.py plays play.yml, deploy.yml,
provision_aws.yml or baseline.yml per case. The `ping` symlink it creates runs this file as a fake iputils ping that
prints the case's canned output, and the `aws` symlink as an AWS CLI that must not be reached. A fake
kubernetes.core.k8s_info serves the case's cluster objects (FAKE_K8S), or fails as if no cluster were reachable.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ANSIBLE = os.path.join(HERE, "..", "..", "ansible")
ACK = {"evpn_preflight_accept_internet_mode_limits": True}
OK = "20 packets transmitted, 20 received, 0% packet loss, time 3805ms\nrtt min/avg/max/mdev = 0.512/1.234/2.001/0.300 ms"
PART = ("20 packets transmitted, 15 received, +2 duplicates, +3 errors, 25% packet loss, time 3805ms\n"
        "rtt min/avg/max/mdev = 0.512/12.500/30.001/3.300 ms, pipe 2")
FULL = "20 packets transmitted, 20 received, 0% packet loss, time 3805ms"
FAKE_K8S_INFO = """#!/usr/bin/python
import json, os
from ansible.module_utils.basic import AnsibleModule
m = AnsibleModule(
    argument_spec=dict(api_version=dict(), kind=dict(), name=dict(), namespace=dict(),
                       field_selectors=dict(type="list", elements="str"),
                       label_selectors=dict(type="list", elements="str")),
    supports_check_mode=True,
)
if not os.environ.get("FAKE_K8S"):
    m.fail_json(msg="fake k8s_info: no cluster")
m.exit_json(changed=False, resources=json.loads(os.environ["FAKE_K8S"]).get(m.params["kind"], []))
"""
STRETCH = {"evpn_stretches": [{"vlan": 100}], "evpn_preflight_workload_mtu": 0}


def cluster(mtu, *cudns):
    """The cluster's Network config and ClusterUserDefinedNetworks, as (VNI, mtu or None) pairs."""
    return json.dumps({"Network": [{"status": {"clusterNetworkMTU": mtu}}], "ClusterUserDefinedNetwork": [
        {"spec": {"network": dict({"evpn": {"macVRF": {"vni": vni}}}, layer2={"mtu": m} if m else {})}} for vni, m in cudns]})


def vars_(**kw):
    return json.dumps(kw)


# (name, playbook, extra vars, expected: None for success, "ok:<text>" for success printing text, "stats:<a>|<b>" for
# success whose final custom statistics hold each text, else a failure message)
CASES = [
    ("ipsec without the acknowledgment", "play.yml", vars_(ttype="aws_vpn"), "crosses the internet"),
    # -e key=value passes strings.
    ("acknowledgment false (string)", "play.yml", "ttype=wireguard evpn_preflight_accept_internet_mode_limits=false", "crosses the internet"),
    ("acknowledgment y (string)", "play.yml", "ttype=aws_vpn evpn_preflight_accept_internet_mode_limits=y", None),
    ("ipsec at its budget (strings)", "play.yml", "ttype=aws_vpn evpn_preflight_accept_internet_mode_limits=true evpn_preflight_workload_mtu=1388",
     None),
    ("wireguard at its budget", "play.yml", vars_(ttype="wireguard", evpn_preflight_workload_mtu=1370, **ACK), None),
    ("wireguard over its budget", "play.yml", vars_(ttype="wireguard", evpn_preflight_workload_mtu=1371, **ACK), "budget of"),
    ("ipsec over its budget", "play.yml", vars_(ttype="aws_vpn", evpn_preflight_workload_mtu=1389, **ACK), "budget of"),
    ("negative MTU", "play.yml", vars_(ttype="aws_vpn", evpn_preflight_workload_mtu=-1, **ACK), "budget of"),
    ("below the CUDN minimum MTU", "play.yml", vars_(ttype="aws_vpn", evpn_preflight_workload_mtu=575, **ACK), "budget of"),
    # 0, the role default, means the operator did not declare it.
    ("undeclared MTU (0)", "play.yml", vars_(ttype="wireguard", evpn_preflight_workload_mtu=0, **ACK), "Set evpn_preflight_workload_mtu"),
    ("second host over the budget", "play.yml", vars_(ttype="aws_vpn", second_workload_mtu=1389, **ACK), "budget of"),
    ("direct-connect defers transport checks", "play.yml", vars_(ttype="direct-connect", evpn_preflight_workload_mtu=0), None),
    # Provisioning runs the preflight on localhost, which may not see per-appliance addresses.
    ("provisioning on localhost", "play.yml", vars_(evpn_transport_type="wireguard", **ACK), None),
    # Unset, the MTU comes from the stretches' CUDNs, else the cluster's clusterNetworkMTU.
    ("discovered CUDN MTU fits", "play.yml", vars_(ttype="aws_vpn", **STRETCH, **ACK), None, cluster(8901, (10100, 1300))),
    ("discovered CUDN MTU over the budget", "play.yml", vars_(ttype="aws_vpn", **STRETCH, **ACK), "is 1400 (from the cluster)",
     cluster(8901, (10100, 1400))),
    ("CUDN without mtu uses clusterNetworkMTU", "play.yml", vars_(ttype="aws_vpn", **STRETCH, **ACK), "is 8901 (from the cluster)",
     cluster(8901, (10100, None))),
    ("other VNIs' CUDNs are ignored", "play.yml", vars_(ttype="aws_vpn", **STRETCH, **ACK), None,
     cluster(8901, (10100, 1300), (10999, 8901))),
    ("no OpenShift Network config", "play.yml", vars_(ttype="aws_vpn", **STRETCH, **ACK), "has no config.openshift.io Network",
     json.dumps({"ClusterUserDefinedNetwork": []})),
    ("no stretch CUDN uses clusterNetworkMTU", "play.yml", vars_(ttype="aws_vpn", **STRETCH, **ACK), None, cluster(1300)),
    ("declared MTU skips the cluster", "play.yml", vars_(ttype="aws_vpn", **ACK), None, cluster(8901, (10100, 8901))),
    ("largest of two stretch CUDNs", "play.yml", vars_(ttype="aws_vpn", evpn_stretches=[{"vlan": 100}, {"vlan": 200}],
                                                      evpn_preflight_workload_mtu=0, **ACK), "is 1400 (from the cluster)",
     cluster(8901, (10100, 1300), (10200, 1400))),
    ("stretch without a CUDN uses clusterNetworkMTU", "play.yml", vars_(ttype="aws_vpn", evpn_stretches=[{"vlan": 100}, {"vlan": 200}],
                                                                       evpn_preflight_workload_mtu=0, **ACK),
     "is 1500 (from the cluster)", cluster(1500, (10100, 1300))),
    # The first host declares 1300; the second, unset, still reads the cluster.
    ("one host declared, one discovered", "play.yml", vars_(ttype="aws_vpn", evpn_stretches=[{"vlan": 100}], second_workload_mtu=0, **ACK),
     None, cluster(8901, (10100, 1300))),
    ("one host declared, one discovered over the budget", "play.yml",
      vars_(ttype="aws_vpn", evpn_stretches=[{"vlan": 100}], second_workload_mtu=0, **ACK), "is 1400 (from the cluster)",
     cluster(8901, (10100, 1400))),
    # The health check's loss and RTT baseline on canned iputils summaries.
    ("baseline, no loss", "baseline.yml", vars_(ping_out=OK), "ok:Baseline to 10.200.1.10: loss 0%, average RTT 1.234 ms"),
    ("baseline, 25% loss", "baseline.yml", vars_(ping_out=PART), "ok:loss 25%, average RTT 12.500 ms"),
    # The run's statistics keep the baseline under the appliance's name, then the workload VTEP's address.
    ("baseline kept per host and VTEP", "baseline.yml", vars_(ping_out=PART), 'stats:"appliance": {|"10.200.1.10": {'),
    ("baseline, total loss", "baseline.yml", vars_(ping_out="20 packets transmitted, 0 received, +20 errors, 100% packet loss, time 3805ms"),
     "No reply"),
    ("baseline, no output", "baseline.yml", vars_(ping_out=""), "No reply"),
    ("baseline without RTT", "baseline.yml", vars_(ping_out=FULL), None),
    # With no peers discovered or listed, a baseline of nothing must not pass.
    ("baseline without workload VTEPs", "baseline.yml", vars_(ping_out=OK, no_workload=True),
     "No running frr-k8s pods", json.dumps({"Pod": []})),
    ("baseline kept for every appliance", "baseline.yml", vars_(ping_out=PART, appliances=["appliance", "appliance2"]),
     'stats:"appliance": {|"appliance2": {'),
]


def fake_ping(argv):
    """iputils ping as baseline.yml runs it: 20 pings from the VTEP address (evpn_bgp_ip) to the workload VTEP
    (evpn_bgp_ip), in the C locale it parses."""
    if os.environ.get("LC_ALL") != "C":
        sys.exit("fake ping: LC_ALL is not C")
    if " -c 20 " not in " %s " % " ".join(argv) or argv[-3:] != ["-I", "10.44.44.1", "10.200.1.10"]:
        sys.exit("fake ping: unexpected arguments: %s" % " ".join(argv))
    out = os.environ.get("PING_OUT", "")
    # iputils exits 2 on an error and 1 when no reply came back.
    if out.startswith("ping:"):
        sys.exit(out)
    print(out)
    return 1 if not out or " 0 received" in out else 0


def play(tmp, playbook, extra, *args, inventory=os.path.join(HERE, "hosts.yml"), k8s=""):
    """Run playbook with the extra vars and the fake cluster's objects; return (rc, output)."""
    collections = os.pathsep.join([os.path.join(tmp, "collections"), os.path.expanduser("~/.ansible/collections"),
                                   "/usr/share/ansible/collections"] + [os.environ.get("ANSIBLE_COLLECTIONS_PATH", "")])
    env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], ANSIBLE_NOCOLOR="1",
               ANSIBLE_ROLES_PATH=os.path.join(ANSIBLE, "roles"), ANSIBLE_SHOW_CUSTOM_STATS="1",
               ANSIBLE_HOME=os.path.join(tmp, "ansible"), ANSIBLE_COLLECTIONS_PATH=collections, FAKE_K8S=k8s)
    p = subprocess.run(["ansible-playbook", "-v", "-i", inventory,
                        os.path.join(HERE, playbook), "-e", extra, *args], env=env, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def bad(rc, out, want):
    if want is None:
        return rc != 0
    if want.startswith("ok:"):
        return rc != 0 or want[3:] not in out
    if want.startswith("stats:"):  # Only the run's final custom statistics, not the task results -v prints.
        final = out.rsplit("CUSTOM STATS", 1)[1] if "CUSTOM STATS" in out else ""
        return rc != 0 or any(k not in final for k in want[6:].split("|"))
    return rc == 0 or want not in out


def main():
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        os.symlink(os.path.abspath(__file__), os.path.join(tmp, "ping"))
        modules = os.path.join(tmp, "collections", "ansible_collections", "kubernetes", "core", "plugins", "modules")
        os.makedirs(modules)
        with open(os.path.join(modules, "k8s_info.py"), "w") as f:
            f.write(FAKE_K8S_INFO)
        for name, playbook, extra, want, *k8s in CASES:
            rc, out = play(tmp, playbook, extra, k8s=k8s[0] if k8s else "")
            results.append((name, bad(rc, out, want), want, rc, out))
        rc, out = play(tmp, os.path.join(ANSIBLE, "playbooks", "preflight.yml"), "{}",
                       inventory=os.path.join(HERE, "../e2e/inventory/ipsec/hosts.yml"))
        results.append(("IPsec multihoming lab passes read-only preflight",
                        rc != 0 or "Gathering Facts" in out or bool(re.search(r"changed=[1-9]", out)),
                        "success, no facts, changed=0", rc, out))
        # After input validation, one host's preflight failure stops deployment for every host.
        rc, out = play(tmp, os.path.join(ANSIBLE, "playbooks", "deploy.yml"),
                       vars_(evpn_preflight_workload_mtu="{{ 1389 if inventory_hostname == 'appliance-peer' else 1300 }}", **ACK),
                       inventory=os.path.join(ANSIBLE, "extensions/molecule/deploy/validation/inventory-ipsec.yml"))
        results.append(("deploy.yml stops at its preflight", bad(rc, out, "budget of")
                        or bool(re.search(r"changed=[1-9]", out))
                        or not out.rsplit("\nPLAY [", 1)[-1].startswith("Check the transport before deployment]"),
                        "budget of, changed=0, with preflight as the last play", rc, out))
        # provision_aws.yml runs the preflight before any AWS call: the `aws` symlink records any call it gets.
        os.symlink(os.path.abspath(__file__), os.path.join(tmp, "aws"))
        for name, extra, want in (
                ("provisioning without the acknowledgment", vars_(evpn_transport_type="wireguard"), "crosses the internet"),
                ("provisioning with an undeclared MTU", vars_(evpn_transport_type="wireguard", evpn_preflight_workload_mtu=0,
                                                          **ACK), "Set evpn_preflight_workload_mtu")):
            rc, out = play(tmp, os.path.join(ANSIBLE, "playbooks", "provision_aws.yml"), extra)
            called = os.path.exists(os.path.join(tmp, "aws.calls"))
            results.append((name, bad(rc, out, want) or called, want + ", with no AWS call", rc, out))
        # The role defaults and documentation example rely on MTU discovery; no fake cluster is available.
        # Override the example's acknowledgment to exercise its failure path before any AWS call.
        os.mkdir(os.path.join(tmp, "empty"))
        with open(os.path.join(tmp, "empty", "hosts.yml"), "w") as f:
            f.write("all: {}\n")
        os.mkdir(os.path.join(tmp, "shipped"))
        os.symlink(os.path.join(ANSIBLE, "inventory", "example.yml"), os.path.join(tmp, "shipped", "hosts.yml"))
        for name, inv, extra, want in (
                ("role default MTU is undeclared", "empty", vars_(evpn_transport_type="wireguard", **ACK), "Set evpn_preflight_workload_mtu"),
                ("example inventory with acknowledgment disabled", "shipped",
                 vars_(evpn_preflight_accept_internet_mode_limits=False), "crosses the internet"),
                ("shipped inventory MTU is undeclared", "shipped", vars_(**ACK), "Set evpn_preflight_workload_mtu")):
            rc, out = play(tmp, os.path.join(ANSIBLE, "playbooks", "provision_aws.yml"), extra,
                           inventory=os.path.join(tmp, inv, "hosts.yml"))
            called = os.path.exists(os.path.join(tmp, "aws.calls"))
            results.append((name, bad(rc, out, want) or called, want + ", with no AWS call", rc, out))
        # preflight.yml checks every transport, gathers no facts and changes nothing.
        rc, out = play(tmp, os.path.join(ANSIBLE, "playbooks", "preflight.yml"),
                       vars_(evpn_transport_type="wireguard", evpn_preflight_accept_internet_mode_limits=False),
                       inventory=os.path.join(HERE, "../e2e/inventory/emulated/hosts.yml"))
        results.append(("preflight.yml checks wireguard", bad(rc, out, "crosses the internet"), "crosses the internet", rc, out))
        rc, out = play(tmp, os.path.join(ANSIBLE, "playbooks", "preflight.yml"),
                       vars_(evpn_transport_type="aws_vpn", **ACK),
                       inventory=os.path.join(ANSIBLE, "extensions/molecule/deploy/validation/inventory-ipsec.yml"))
        results.append(("preflight.yml is read-only", rc != 0 or "Gathering Facts" in out or bool(re.search(r"changed=[1-9]", out)),
                        "success, no facts, changed=0", rc, out))
        rc, out = play(tmp, "baseline.yml", vars_(ping_out=OK))
        results.append(("baseline changes nothing", rc != 0 or not re.search(r"\nappliance +: ok=\d+ +changed=0 ", out),
                        "success, changed=0 on the appliance", rc, out))
        # deploy.yml's health checks include the baseline (7501's "capture latency and loss baselines").
        rc, out = play(tmp, os.path.join(ANSIBLE, "playbooks", "deploy.yml"), "{}", "--list-tasks")
        health = out.split(": Check relay and appliance health", 1)[1] if ": Check relay and appliance health" in out else ""
        # --list-tasks stops at the public playbook's dynamic include_role; follow the relocated task in its role.
        with open(os.path.join(ANSIBLE, "roles", "evpn_onprem_appliance", "tasks", "health_check.yml")) as f:
            appliance_health = f.read()
        results.append(("deploy.yml's health checks record the baseline",
                         rc != 0 or "Run on-prem appliance health checks" not in health
                         or "ansible.builtin.include_tasks: health_check_baseline.yml" not in appliance_health,
                         "the appliance health include in deploy.yml and the baseline task in its role", rc, out))
        # Under --check, ping does not run and the baseline is not judged.
        rc, out = play(tmp, "baseline.yml", vars_(ping_out=FULL + ", sentinel-ping-ran"), "--check")
        results.append(("baseline under --check", rc != 0 or "sentinel-ping-ran" in out, "success, no ping", rc, out))
    for name, failed, want, rc, out in results:
        print("%s %s" % ("FAIL" if failed else "ok  ", name))
        if failed:
            print("  want %s, rc=%d\n%s" % (want or "success", rc, out[-2000:]))
    failed = sum(r[1] for r in results)
    print("%d of %d cases failed" % (failed, len(results)))
    return 1 if failed else 0


def fake_aws(argv):
    """An AWS CLI that must not be reached: it records the call and fails."""
    with open(os.path.join(os.path.dirname(sys.argv[0]), "aws.calls"), "a") as f:
        f.write(" ".join(argv) + "\n")
    sys.exit("fake aws: called")


if __name__ == "__main__":
    NAME = os.path.basename(sys.argv[0])
    sys.exit(fake_ping(sys.argv[1:]) if NAME == "ping" else fake_aws(sys.argv[1:]) if NAME == "aws" else main())
