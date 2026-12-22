#!/usr/bin/env python3
"""Besu access-control tests: 4 QBFT validators + 1 extra node on localhost.
Needs Besu 26.11.3 (BESU env var or `besu` on PATH), Java 25, `pip install web3`.
All accounts are throwaway and generated on every run."""
import json, os, re, shutil, subprocess, sys, time
from pathlib import Path
from eth_account import Account
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

BESU = os.environ.get("BESU", "besu")
ROOT = Path(__file__).resolve().parent / "sandbox"
ENV = {**os.environ, "JAVA_OPTS": "-Xmx350m"}
ALLOWED, OUTSIDER, RECIPIENT = Account.create(), Account.create(), Account.create()
procs, w3, enodes, addrs = {}, {}, {}, {}

def besu(*args):
    return subprocess.run([BESU, *args], env=ENV, capture_output=True, text=True, timeout=180)

def toml_list(xs):
    return json.dumps(xs)

def write_perms(i, nodes):
    (ROOT / f"node{i}/permissions.toml").write_text(
        f"nodes-allowlist={toml_list(nodes)}\naccounts-allowlist={toml_list([ALLOWED.address])}\n")

def wait(fn, what, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        try:
            r = fn()
            if r: return r
        except Exception:
            pass
        time.sleep(1)
    raise SystemExit(f"timeout: {what}")

def start(i, account_perms=True):
    d = ROOT / f"node{i}"
    args = [BESU, f"--data-path={d/'data'}", f"--genesis-file={ROOT/'genesis.json'}",
            f"--node-private-key-file={d/'key'}", f"--p2p-port={30303+i}",
            "--p2p-host=127.0.0.1", "--discovery-enabled=false", "--sync-mode=FULL", "--sync-min-peers=1",
            "--rpc-http-enabled", f"--rpc-http-port={8545+i}", "--rpc-http-api=ETH,NET,WEB3,QBFT,PERM,ADMIN",
            f"--static-nodes-file={ROOT/'static-nodes.json'}", "--min-gas-price=0",
            "--permissions-nodes-config-file-enabled",
            f"--permissions-nodes-config-file={d/'permissions.toml'}"]
    if account_perms:
        args += ["--permissions-accounts-config-file-enabled",
                 f"--permissions-accounts-config-file={d/'permissions.toml'}"]
    procs[i] = subprocess.Popen(args, env=ENV, stdout=open(d / "besu.log", "a"), stderr=subprocess.STDOUT)
    w3[i] = Web3(Web3.HTTPProvider(f"http://127.0.0.1:{8545+i}"))
    w3[i].middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    wait(w3[i].is_connected, f"node{i} RPC")

def stop(i):
    procs[i].terminate(); procs[i].wait(timeout=60)

def rpc(i, method, *params):
    return w3[i].provider.make_request(method, list(params))

def send(i, acct, data=b""):
    tx = {"chainId": 1337, "nonce": w3[0].eth.get_transaction_count(acct.address),
          "to": RECIPIENT.address, "value": 1000, "gas": 100000, "gasPrice": 0, "data": data}
    return rpc(i, "eth_sendRawTransaction", "0x" + acct.sign_transaction(tx).raw_transaction.hex())

def setup():
    shutil.rmtree(ROOT, ignore_errors=True); ROOT.mkdir()
    cfg = {"genesis": {"config": {"chainId": 1337, "berlinBlock": 0,
                                  "qbft": {"blockperiodseconds": 2, "epochlength": 30000, "requesttimeoutseconds": 4}},
                       "gasLimit": "0x1fffffffffffff", "difficulty": "0x1",
                       "mixHash": "0x63746963616c2062797a616e74696e65206661756c7420746f6c6572616e6365",
                       "alloc": {a.address[2:]: {"balance": "0xde0b6b3a7640000"} for a in (ALLOWED, OUTSIDER)}},
           "blockchain": {"nodes": {"generate": True, "count": 4}}}
    (ROOT / "qbft.json").write_text(json.dumps(cfg, indent=2))
    r = besu("operator", "generate-blockchain-config", f"--config-file={ROOT/'qbft.json'}",
             f"--to={ROOT/'generated'}", "--private-key-file-name=key")
    if r.returncode: sys.exit(r.stdout + r.stderr)
    shutil.copy(ROOT / "generated/genesis.json", ROOT / "genesis.json")
    keys = sorted((ROOT / "generated/keys").iterdir())
    for i in range(5):
        d = ROOT / f"node{i}"; d.mkdir()
        if i < 4:
            shutil.copy(keys[i] / "key", d / "key"); addrs[i] = Web3.to_checksum_address(keys[i].name)
        else:
            (d / "key").write_text("0x" + Account.create().key.hex().removeprefix("0x"))
        pub = re.findall(r"0x([0-9a-f]{128})", besu("public-key", "export", f"--node-private-key-file={d/'key'}").stdout)[-1]
        enodes[i] = f"enode://{pub}@127.0.0.1:{30303+i}"
    (ROOT / "static-nodes.json").write_text(json.dumps([enodes[i] for i in range(4)]))
    for i in range(5):
        write_perms(i, [enodes[n] for n in range(5 if i == 4 else 4)])

def main():
    setup()
    for i in range(5): start(i)
    wait(lambda: w3[0].eth.block_number >= 3, "block production")

    print("\n== 1. Joining ==")
    time.sleep(15)
    print("not allowlisted: peers =", w3[4].net.peer_count, "block =", w3[4].eth.block_number)
    for i in range(4):
        write_perms(i, [enodes[n] for n in range(5)]); print(f"reload node{i}:", rpc(i, "perm_reloadPermissionsFromFile").get("result"))
    for i in range(4): rpc(4, "admin_addPeer", enodes[i])
    wait(lambda: w3[4].eth.block_number >= 3, "node4 sync", 240)
    print("allowlisted: peers =", w3[4].net.peer_count,
          "block 2 hash matches =", w3[4].eth.get_block(2).hash == w3[0].eth.get_block(2).hash)

    print("\n== 2. Sending ==")
    note = b"PAYMENT NOTE: invoice 42, test data"
    res = send(0, ALLOWED, note); h = res["result"]
    rc = w3[0].eth.wait_for_transaction_receipt(h, timeout=60)
    print("allowlisted: mined in block", rc.blockNumber, "status", rc.status)
    for i in (1, 2):
        print(f"outsider via node{i}:", send(i, OUTSIDER).get("error"))

    print("\n== 3. Reading ==")
    for i in (3, 4):
        wait(lambda: w3[i].eth.get_transaction(h).blockNumber, "tx visible")
        t = w3[i].eth.get_transaction(h)
        print(f"node{i}:", t["from"], "->", t.to, "value", t.value, "input", bytes(t.input).decode())
        print("  balances:", [w3[i].eth.get_balance(a.address) for a in (ALLOWED, OUTSIDER, RECIPIENT)])

    print("\n== 4. Privacy tooling ==")
    for flag in ("--privacy-enabled", "--permissions-accounts-contract-enabled", "--rpc-http-api=PRIV", "--rpc-http-api=EEA"):
        extra = ["--rpc-http-enabled"] if "rpc" in flag else []
        try:
            r = besu(f"--data-path={ROOT/'flagtest'}", f"--genesis-file={ROOT/'genesis.json'}", *extra, flag)
            lines = [l for l in (r.stderr + r.stdout).splitlines() if l.strip()]
            print(flag, "-> exit", r.returncode, "|", lines[0][:200] if lines else "")
        except subprocess.TimeoutExpired:
            print(flag, "-> STARTED (not rejected)")

    print("\n== 5. Where is the account rule enforced? ==")
    stop(3); start(3, account_perms=False)
    wait(lambda: w3[3].net.peer_count >= 3, "node3 peers")
    time.sleep(10)
    res = send(3, OUTSIDER); print("submit to node3:", res.get("result") or res.get("error"))
    rc = w3[3].eth.wait_for_transaction_receipt(res["result"], timeout=120)
    block = w3[0].eth.get_block(rc.blockNumber)
    print("included in block", rc.blockNumber, "| proposer is unrestricted node3 =", block.miner == addrs[3])
    for i in (0, 1, 2):
        b = wait(lambda: w3[i].eth.get_block(rc.blockNumber), "block")
        print(f"  node{i} accepted same block:", b.hash == block.hash)

if __name__ == "__main__":
    try:
        main()
    finally:
        for p in procs.values(): p.terminate()
