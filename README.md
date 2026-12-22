# Hyperledger Besu access-control tests

Besu is an Ethereum client widely used to run private or consortium EVM networks. Institutions configure node and account access, choose a consensus algorithm suited to a known validator set, and keep the network off the public internet. Besu is a client and toolkit, not a single shared global chain. What you get depends on how the network is deployed.

**Important for buyers:** Besu's maintainers removed Tessera private transactions and contract-based permissioning from the client in the 25.6.x line, so confidential reads and richer on-chain permissioning now need another layer or product design.

## Setup

Besu 26.11.3 on one machine: four QBFT validators plus a fifth node, with throwaway accounts. **The results say nothing about performance.** They show what the access controls do.

## Results

| Test | Result |
|---|---|
| Joining | A fifth node not on the node allowlist got no peers and stayed at block 0. After adding only its enode, it connected and synced; its block 2 hash matched. |
| Sending | A transaction from an allowlisted account was mined. One from a non-allowlisted account was rejected by two different nodes with `Sender account not authorized to send transactions`. |
| Reading | Two member nodes that were not used to submit the transaction returned its sender, recipient, value and input data (including a plain-text payment note), and all test balances. |
| Privacy tooling | `--privacy-enabled` and the contract-based permissioning flag are unknown options. The PRIV and EEA RPC groups are refused at startup. |
| Enforcement | A validator without the account allowlist included a non-allowlisted transaction in a block it proposed, and the other three validators accepted that block. |

The account allowlist is a setting each node applies to its own transaction pool, **not a rule the network enforces in consensus**. Every validator has to run the same configuration.

Raw output: [`results.txt`](results.txt).

## Run it

Requires Java 25, Besu 26.11.3 and Python 3.

```bash
pip install web3
BESU=/path/to/besu-26.11.3/bin/besu python3 run.py
```

The script generates keys, genesis and per-node config in `sandbox/` (deleted and recreated on each run). It uses ports 30303-30307 and 8545-8549.

## Note

This script was rewritten after the original sandbox was lost, then run again. Addresses, hashes and block numbers differ from the original run. In this version the fifth node is pointed at all four validators, so it reports 4 peers (the original run reported 3).
