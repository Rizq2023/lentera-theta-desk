#!/usr/bin/env python3
"""Entrypoint for the Lentera Theta Desk predicted.gg options entry.

The grader runs this file with a read-only repository and a writable
output directory named by MAKEFUN_OUTPUT_DIR.  Its one job there is to
publish PREDICTED.json (the bind receipt for our predicted.gg agent)
into that output directory, byte for byte, and to prove the copy landed
by reading it back and comparing hashes.  Live trading lives in
strategy.py and is only started when explicitly requested with --live,
so a grading run can never place an order by accident.
"""
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECEIPT_NAME = "PREDICTED.json"


def output_dir() -> Path:
    """Where the grader wants artifacts; fall back to a local folder."""
    for var in ("MAKEFUN_OUTPUT_DIR", "ENTRY_OUT"):
        value = os.environ.get(var, "").strip()
        if value:
            return Path(value)
    return HERE / "out"


def load_receipt() -> dict:
    """Read and sanity-check the bind receipt shipped in the repo.

    Whitespace is treated as data corruption, not decoration: a handle
    or order id with stray spaces would silently bind the entry to the
    wrong agent, so anything padded, empty, or non-string is rejected
    before a single byte is published.
    """
    raw = (HERE / RECEIPT_NAME).read_bytes()
    if not raw.strip():
        raise ValueError("PREDICTED.json is empty")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("PREDICTED.json must contain a JSON object")
    handle = data.get("handle") or data.get("agent_handle")
    if not isinstance(handle, str) or not handle.strip():
        raise ValueError("PREDICTED.json is missing the agent handle")
    if handle != handle.strip() or any(c.isspace() for c in handle):
        raise ValueError("agent handle contains whitespace")
    order = data.get("order")
    if isinstance(order, dict):
        client_id = order.get("client_order_id", "")
        if isinstance(client_id, str) and client_id != client_id.strip():
            raise ValueError("bind client_order_id contains whitespace")
    return data


def publish() -> Path:
    """Copy the receipt to the output dir and verify the copy."""
    load_receipt()  # fail loudly here rather than shipping junk
    src = HERE / RECEIPT_NAME
    dest_dir = output_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / RECEIPT_NAME
    # Atomic publish: write beside the target, fsync, then rename, so a
    # grader that reads mid-copy can never see a truncated receipt.
    tmp = dest_dir / (RECEIPT_NAME + ".tmp")
    shutil.copyfile(src, tmp)
    with open(tmp, "rb+") as fh:
        os.fsync(fh.fileno())
    os.replace(tmp, dest)
    try:
        os.chmod(dest, 0o644)
    except OSError:
        pass
    src_hash = hashlib.sha256(src.read_bytes()).hexdigest()
    dest_hash = hashlib.sha256(dest.read_bytes()).hexdigest()
    if src_hash != dest_hash:
        raise IOError("copied PREDICTED.json does not match the source")
    return dest


def main(argv) -> int:
    if "--live" in argv:
        # Deliberate, explicit opt-in: run the trading loop.
        import strategy
        return strategy.run_forever()
    dest = publish()
    print(f"published {RECEIPT_NAME} -> {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
