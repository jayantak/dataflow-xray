# /// script
# requires-python = ">=3.11"
# dependencies = ["psycopg[binary]>=3.2"]
# ///
"""Replay the sequences on the page against a real, throwaway Postgres.

Every app, relay and worker has its own connection, so what each one can see is
decided by Postgres. After every step the script compares the database with what
the page shows for that step, and stops at the first difference.

The queue is a Python list and a crash drops the relay's batch. This script
chooses the order of delivery, so it proves nothing about SQS.

Run: uv run examples/outbox-by-position/replay.py
Needs initdb and pg_ctl on PATH, or PG_BIN set to their folder.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import psycopg

import pipeline as p

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "skills" / "dataflow-xray" / "scripts"))
import xray  # noqa: E402


class World:
    def __init__(self, dsn, fixed):
        self.fixed = fixed
        self.app1, self.app2, self.relay, self.worker = (psycopg.connect(dsn) for _ in range(4))
        self.relay.autocommit = True
        self.relay.execute("drop schema public cascade; create schema public")
        self.relay.execute(p.SCHEMA)
        self.queue, self.batch, self.steps = [], [], []

    def read(self):
        self.batch = p.read_unsent(self.relay) if self.fixed else p.read_after_position(self.relay)

    def send(self):
        self.queue += self.batch

    def save(self):
        (p.mark_sent if self.fixed else p.save_position)(self.relay, self.batch)
        self.batch = []

    def crash_relay(self):
        self.batch = []

    def deliver(self, row_id):
        row = next(r for r in self.queue if r[0] == row_id)
        (p.write_if_newer if self.fixed else p.write_always)(self.worker, row)
        self.worker.commit()
        self.queue.remove(row)

    def step(self):
        """Record what a fresh reader can see now."""
        q = lambda sql: [list(r) for r in self.relay.execute(sql).fetchall()]
        self.steps.append(
            {
                "visible": [r[0] for r in q("select id from outbox order by id")],
                "sent": [r[0] for r in q("select id from outbox where sent_at is not null order by id")],
                "position": q("select last_id from relay_position")[0][0],
                "held": [r[0] for r in self.batch],
                "queue": [r[0] for r in self.queue],
                "warehouse": q("select order_id, status, version, boxes from warehouse order by order_id"),
            }
        )

    def close(self):
        for db in (self.app1, self.app2, self.relay, self.worker):
            db.close()


def loss(w):
    assert p.change_order(w.app1, 1041, "paid") == 1
    w.step()
    assert p.change_order(w.app2, 1042, "paid") == 2
    w.step()
    w.app2.commit()
    w.step()
    w.read()
    w.step()
    w.send()
    w.save()
    w.step()
    w.app1.commit()
    w.step()
    w.deliver(2)
    w.step()
    w.read()
    w.step()
    if w.fixed:
        w.send()
        w.save()
        w.step()
        w.deliver(1)
        w.step()


def duplicates(w):
    p.change_order(w.app1, 1041, "paid")
    w.app1.commit()
    w.step()
    w.read()
    w.step()
    w.send()
    w.step()
    w.crash_relay()
    w.step()
    w.deliver(1)
    w.step()
    w.read()
    w.step()
    w.send()
    w.save()
    w.step()
    w.deliver(1)
    w.step()


def order(w):
    p.change_order(w.app1, 1041, "paid")
    w.app1.commit()
    w.step()
    p.change_order(w.app2, 1041, "cancelled")
    w.app2.commit()
    w.step()
    w.read()
    w.step()
    w.send()
    w.save()
    w.step()
    w.deliver(2)
    w.step()
    w.deliver(1)
    w.step()


# What the warehouse must hold at the end: order, status, version, boxes.
EXPECTED = {
    ("loss", False): [[1042, "paid", 1, 1]],
    ("loss", True): [[1041, "paid", 1, 1], [1042, "paid", 1, 1]],
    ("duplicates", False): [[1041, "paid", 1, 2]],
    ("duplicates", True): [[1041, "paid", 1, 1]],
    ("order", False): [[1041, "paid", 1, 1]],
    ("order", True): [[1041, "cancelled", 2, 0]],
}


def run(dsn):
    out = {}
    for (name, fixed), expected in EXPECTED.items():
        w = World(dsn, fixed)
        {"loss": loss, "duplicates": duplicates, "order": order}[name](w)
        w.close()
        got = w.steps[-1]["warehouse"]
        assert got == expected, f"{name}, fixed={fixed}: expected {expected}, got {got}"
        out[f"{name}/{'after' if fixed else 'before'}"] = w.steps
    return out


def page_states():
    """What the page shows after each step, in the same shape as World.step."""
    page, problems = xray.compile_file(xray.json.loads((HERE / "outbox.xray.json").read_text()), HERE)
    assert not problems, "\n".join(problems)
    tokens = lambda lines: [int(part["token"]) for line in lines for part in line if "token" in part]
    out = {}
    for lens, designs in page["lenses"].items():
        for design, view in designs.items():
            out[f"{lens}/{design}"] = [
                {
                    "visible": [int(line[0]["token"]) for line in s["cells"]["outbox"] if not line[0]["hollow"]],
                    "sent": [int(line[0]["token"]) for line in s["cells"]["outbox"] if line[2].get("dim") == "sent"],
                    "queue": tokens(s["cells"]["queue"]),
                    "warehouse": [
                        "".join(part if isinstance(part, str) else part.get("bad", "") for part in line)
                        for line in s["cells"]["warehouse"]
                        if "missing" not in line[0]
                    ],
                    "position": next((int(line[0].split()[-1]) for line in s["cells"]["relay"] if str(line[0]).startswith("Saved")), 0),
                }
                for s in view["steps"]
            ]
    return out


def compare(real, shown):
    boxes = lambda b: f"{b} box" if b == 1 else f"{b} boxes"
    count = 0
    for name, steps in real.items():
        assert len(steps) == len(shown[name]), f"{name}: {len(steps)} steps here, {len(shown[name])} on the page"
        for k, (db, page) in enumerate(zip(steps, shown[name]), 1):
            db = {**db, "warehouse": [f"{o} {s}, v{v}, {boxes(b)}" for o, s, v, b in db["warehouse"]]}
            for field, value in page.items():
                assert db[field] == value, f"{name} step {k}, {field}: Postgres has {db[field]}, the page shows {value}"
            count += 1
    return count


def main():
    bin_dir = os.environ.get("PG_BIN", "")
    tool = lambda name: str(Path(bin_dir) / name)
    with tempfile.TemporaryDirectory(prefix="xray", dir="/tmp") as tmp:
        data = f"{tmp}/data"
        subprocess.run([tool("initdb"), "-D", data, "-U", "replay", "-A", "trust"], check=True, capture_output=True)
        options = f"-k {tmp} -c listen_addresses=''"
        subprocess.run(
            [tool("pg_ctl"), "-D", data, "-o", options, "-l", f"{tmp}/log", "-w", "start"],
            check=True,
            capture_output=True,
        )
        try:
            dsn = f"host={tmp} user=replay dbname=postgres"
            with psycopg.connect(dsn) as db:
                version = db.execute("show server_version").fetchone()[0]
            out = run(dsn)
        finally:
            subprocess.run([tool("pg_ctl"), "-D", data, "-m", "fast", "stop"], check=True, capture_output=True)
    steps = compare(out, page_states())
    print(f"Postgres {version}. All {steps} steps match the page.")
    for name, steps in out.items():
        rows = "; ".join(f"{o} {s} v{v}, boxes {b}" for o, s, v, b in steps[-1]["warehouse"])
        print(f"{name:18} {len(steps):2} steps, warehouse ends with: {rows}")


if __name__ == "__main__":
    main()
