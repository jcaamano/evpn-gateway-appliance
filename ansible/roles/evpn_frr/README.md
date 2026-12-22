# evpn_frr

Applies FRR configuration on the on-premises and cloud appliances.

## Requirements and inputs

The appliance roles supply the FRR configuration template. See the
[role argument spec](meta/argument_specs.yml) for inputs.

## Entry points

| Entry point | Used by playbooks |
| --- | --- |
| [`main`](#main) | `deploy` |
| [`teardown`](#teardown) | `teardown` |

### `main`

Starts FRR if needed, validates the requested configuration against the running
service, and reloads and saves it without restarting FRR.

### `teardown`

Restores a minimal FRR configuration.
