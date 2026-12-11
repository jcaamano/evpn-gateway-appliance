# evpn_monitoring

Turns the appliance image's exporters on or off: `evpn_monitoring_frr_exporter` and
`evpn_monitoring_node_exporter`, unset or true, unmask and start `frr-metrics.service` and
`node-exporter.service`; false stops and masks them. With FRR metrics on, the role waits until
`https://127.0.0.1:7573/metrics` (self-signed) answers without a failed BGP collector. Hosts without the units,
such as `provision-aws.yml`'s CentOS routers, are skipped.

See [`meta/argument_specs.yml`](meta/argument_specs.yml) for the input schema.

## Known limitations (tracked, not fixed by this role)

- Both exporters bind loopback and are unauthenticated, so any local process can read them;
  scraping them from another host is not supported yet.
