#!/usr/bin/env python3
"""Check a dataflow-xray file and build its page. Standard library only, Python 3.9+.

  xray.py check pipeline.xray.json [--root DIR]
  xray.py build pipeline.xray.json [-o page.html] [--root DIR]

The file says what happened and in what order. This script replays those actions,
refuses the ones that could not happen (reading a row that is not committed, say),
and works out where every line goes. Nobody writes a coordinate.

--root is the folder that "code" evidence is relative to. Default: the file's folder.
Exit codes: 0 fine, 1 problems found, 2 cannot read the file.
"""

import argparse
import json
import re
import sys
from pathlib import Path

KINDS = ("service", "store", "queue", "sink")
LENSES = ("loss", "duplicates", "order")
DESIGNS = ("before", "after")
MAX_HOPS, MAX_STEPS, MAX_EVENTS = 7, 10, 3
FLAGS = ("breaks", "weak")
OVERCLAIM = re.compile(r"\b(safe|safely|safety|bulletproof|foolproof|fail-?proof|100%|cannot fail|can't fail)\b", re.I)
TOKEN = re.compile(r"\{([^{}]+)\}")
VERBS = {
    # verb: (required fields, optional fields)
    "write": ({"event", "from", "to"}, {"lane", "open"}),
    "commit": ({"event"}, {"label"}),
    "start": ({"event", "at"}, {"lane"}),
    "read": ({"by", "at", "gets"}, {"asks"}),
    "move": ({"event", "from", "to"}, {"lane"}),
    "position": ({"at", "by", "after"}, {"label"}),
    "mark": ({"event", "at", "as"}, set()),
    "land": ({"event", "from", "to", "value"}, set()),
    "skip": ({"event", "at"}, {"label"}),
    "crash": ({"at"}, set()),
    "restart": ({"at"}, set()),
    "state": ({"at", "text"}, set()),
    "missing": ({"event", "at"}, {"text"}),
}
CAN_GO_WRONG = ("move", "land", "skip")


class Problem(Exception):
    pass


def need(ok, text):
    if not ok:
        raise Problem(text)


# ---------------------------------------------------------------- replay


class Replay:
    """Runs one view's actions and records what to draw."""

    def __init__(self, data, view):
        self.hops = {h["id"]: h for h in data["hops"]}
        self.order = [h["id"] for h in data["hops"]]
        events = view.get("events") or data["events"]
        self.events = {e["id"]: e for e in events}
        self.rank = {e["id"]: i for i, e in enumerate(events)}
        self.view = view
        self.n = len(view["steps"])
        self.rails, self.copies, self.scans, self.labels = {}, [], [], []
        self.gates, self.downs, self.states, self.missing = {}, [], [], []
        self.values, self.notes, self.steps, self.position = {}, {}, [], {}
        self.failed = False

    # Names

    def hop(self, hop_id, *kinds):
        need(hop_id in self.hops, f'no hop called "{hop_id}"')
        kind = self.hops[hop_id]["kind"]
        need(not kinds or kind in kinds, f'"{hop_id}" is a {kind}, and this action needs a {" or ".join(kinds)}')
        return hop_id

    def event(self, event_id):
        need(event_id in self.events, f'no event called "{event_id}"')
        return event_id

    def key(self, event_id):
        return self.events[event_id].get("key", event_id)

    def lane(self, hop_id, name):
        lanes = self.hops[hop_id].get("lanes")
        need(name is None or (lanes and name in lanes), f'"{hop_id}" has no lane called "{name}"')
        need(name is not None or not lanes, f'"{hop_id}" has named lanes, so say which one')
        return name

    def is_down(self, hop_id):
        return any(d["hop"] == hop_id and d["t1"] is None for d in self.downs)

    def copy_at(self, event_id, hop_id):
        for c in self.copies:
            if c["event"] == event_id and c["end"] is None and c["stays"][-1]["hop"] == hop_id:
                return c
        raise Problem(f'no copy of event {event_id} is at "{hop_id}" now')

    def rail(self, event_id, hop_id=None):
        for (hop, event), r in self.rails.items():
            if event == event_id and hop_id in (None, hop):
                return r
        raise Problem(f"event {event_id} is not written" + (f' in "{hop_id}"' if hop_id else ""))

    # Actions. t is when the action starts and d how long it is drawn.

    def write(self, a, t, d):
        hop = self.hop(a["to"], "store")
        need((hop, a["event"]) not in self.rails, f'event {a["event"]} is already written in "{hop}"')
        self.rails[hop, a["event"]] = {
            "event": self.event(a["event"]), "hop": hop, "t0": t, "t1": t + d,
            "from": self.hop(a["from"]), "lane": self.lane(a["from"], a.get("lane")),
            "commit": None if a.get("open") else t + d, "tx": bool(a.get("open")),
            "taps": [], "done": None, "as": None, "passed": None, "closed": None,
        }

    def commit(self, a, t, d):
        r = self.rail(self.event(a["event"]))
        need(r["commit"] is None, f'event {a["event"]} is already committed')
        r["commit"] = t + d / 2
        self.label(t + d / 2, ("tx", r), a.get("label") or f'{r["lane"] or self.hops[r["from"]]["name"]} commits', 2)

    def start(self, a, t, d):
        hop = self.hop(a["at"])
        self.copies.append({"event": self.event(a["event"]), "tap": None, "wrong": None, "end": None,
                            "stays": [{"hop": hop, "lane": self.lane(hop, a.get("lane")), "in": t, "out": None}]})

    def read(self, a, t, d):
        store, by = self.hop(a["at"], "store"), self.hop(a["by"], "service")
        need(not self.is_down(by), f'"{by}" is down, so it cannot read')
        passed = self.position.get(store)
        for event in a["gets"]:
            r = self.rail(self.event(event), store)
            need(r["commit"] is not None, f'"{by}" cannot read event {event}: its transaction is still open')
            need(passed is None or self.rank[event] > passed["rank"],
                 f'"{by}" cannot read event {event}: the saved position is already past it')
            r["taps"].append(t)
            self.copies.append({"event": event, "tap": {"hop": store, "t": t}, "wrong": None, "end": None,
                                "stays": [{"hop": by, "lane": None, "in": t, "out": None}]})
        blocked = [r for r in self.rails.values() if r["hop"] == store and r["passed"] is not None]
        for r in blocked:
            r["closed"] = t
            self.label(t, ("rail", r), "never read", 0, "bad")
        self.scans.append({"t": t, "by": by, "hop": store, "asks": a.get("asks", ""),
                           "gate": passed["rank"] if passed else None})

    def travel(self, a, t, d, to):
        copy, src = self.copy_at(self.event(a["event"]), self.hop(a["from"])), a["from"]
        need(not self.is_down(src) or self.hops[to]["kind"] == "queue",
             f'"{src}" is down, so event {a["event"]} can only go back to a queue')
        need(not self.is_down(to), f'"{to}" is down')
        copy["stays"][-1]["out"] = t
        copy["stays"].append({"hop": to, "lane": self.lane(to, a.get("lane")) if self.hops[to]["kind"] != "sink" else None,
                              "in": t + d, "out": None})
        return copy

    def move(self, a, t, d):
        self.travel(a, t, d, self.hop(a["to"], "service", "queue"))

    def land(self, a, t, d):
        sink = self.hop(a["to"], "sink")
        copy = self.travel(a, t, d, sink)
        copy["end"] = "land"
        if a.get("wrong"):
            copy["wrong"] = t
        rows = self.values.setdefault(sink, {})
        before = next((c for c in self.copies if c is not copy and c.get("shown") and c["stays"][-1]["hop"] == sink
                       and self.key(c["event"]) == self.key(a["event"])), None)
        if before:  # one row per key: the new write replaces the old line
            before["stays"][-1]["out"], before["shown"] = t + d, False
        copy["shown"] = True
        rows[self.key(a["event"])] = {"text": a["value"], "bad": bool(a.get("wrong"))}

    def skip(self, a, t, d):
        copy = self.copy_at(self.event(a["event"]), self.hop(a["at"]))
        need(not self.is_down(a["at"]), f'"{a["at"]}" is down')
        copy["stays"][-1]["out"], copy["end"] = t + d, "skip"
        if a.get("wrong"):
            copy["wrong"] = t
        text = a.get("label", "skipped")
        self.label(t + d, ("stay", copy, -1), text, 0, "bad" if a.get("wrong") else "")
        self.notes[a["at"]] = [{"bad": text.capitalize()} if a.get("wrong") else text.capitalize(), " ", {"token": a["event"]}]

    def set_position(self, a, t, d):
        store, by = self.hop(a["at"], "store"), self.hop(a["by"], "service")
        need(not self.is_down(by), f'"{by}" is down, so it cannot save a position')
        rank = self.rank[self.event(a["after"])]
        old = self.position.get(store)
        need(old is None or rank > old["rank"], "a position only moves forward")
        text = a.get("label", a["after"])
        self.position[store] = {"rank": rank, "by": by, "text": text}
        self.gates.setdefault(store, []).append({"t": t + d / 2, "rank": rank, "text": f"position {text}"})
        for r in self.rails.values():
            if r["hop"] == store and self.rank[r["event"]] <= rank:
                if r["taps"]:
                    r["done"] = r["done"] or t + d / 2
                elif r["passed"] is None:
                    r["passed"] = t + d / 2
                    self.failed = True

    def mark(self, a, t, d):
        r = self.rail(self.event(a["event"]), self.hop(a["at"], "store"))
        r["done"], r["as"] = t + d / 2, a["as"]
        self.label(t + d / 2, ("rail", r), a["as"], 3)

    def crash(self, a, t, d):
        hop = self.hop(a["at"], "service")
        need(not self.is_down(hop), f'"{hop}" is already down')
        self.downs.append({"hop": hop, "t0": t + d / 2, "t1": None})
        for r in self.rails.values():
            need(r["from"] != hop or r["commit"] is not None,
                 f'"{hop}" crashes with event {r["event"]} uncommitted. That rolls back, so leave the write out')

    def restart(self, a, t, d):
        down = next((x for x in self.downs if x["hop"] == a["at"] and x["t1"] is None), None)
        need(down, f'"{a["at"]}" is not down')
        down["t1"] = t + d / 2
        for c in self.copies:  # what it held in memory is gone
            if c["end"] is None and c["stays"][-1]["hop"] == a["at"]:
                c["stays"][-1]["out"], c["end"] = down["t0"], "crash"

    def state(self, a, t, d):
        for s in self.states:  # a hop has one state at a time
            if s["hop"] == a["at"] and s["t1"] is None:
                s["t1"] = t + d / 2
        if a["text"]:
            self.states.append({"hop": self.hop(a["at"]), "t": t + d / 2, "t1": None, "text": a["text"]})

    def miss(self, a, t, d):
        self.missing.append({"event": self.event(a["event"]), "hop": self.hop(a["at"], "sink"), "t": t + d,
                             "text": a.get("text", "")})
        self.failed = True

    def label(self, t, where, text, rank, tone=""):
        self.labels.append({"t": t, "where": where, "text": text, "rank": rank, "tone": tone})

    # The replay itself

    def run(self):
        verbs = {"position": self.set_position, "missing": self.miss}
        for k, step in enumerate(self.view["steps"]):
            self.notes = {}
            slot = 0.8 / max(1, len(step["do"]))
            d = min(0.26, 0.8 * slot)
            for i, a in enumerate(step["do"]):
                t = k + 0.12 + slot * i + (slot - d) / 2
                try:
                    verbs.get(a["do"], getattr(self, a["do"], None))(a, t, d)
                except Problem as p:
                    raise Problem(f'step {k + 1}, action {i + 1} ({a["do"]}): {p}') from None
                if a.get("wrong"):
                    self.failed = True
                    copy = next(c for c in reversed(self.copies) if c["event"] == a["event"])
                    copy["wrong"] = copy["wrong"] or t
                    if a["do"] != "skip" and isinstance(a["wrong"], str):
                        self.label(t + d, ("stay", copy, -1), a["wrong"], 0, "bad")
            self.steps.append({
                "say": step["say"], "ev": step["evidence"], "cells": {h: self.cell(h) for h in self.order},
                "open": [r["event"] for r in self.rails.values() if r["commit"] is None],
            })
        return self.drawing()

    def cell(self, hop_id):
        """What this hop holds after the step, as lines of text parts."""
        kind, lines = self.hops[hop_id]["kind"], []
        if kind == "store":
            for r in sorted((r for r in self.rails.values() if r["hop"] == hop_id), key=lambda r: self.rank[r["event"]]):
                status = (
                    {"dim": "not visible yet"} if r["commit"] is None
                    else {"bad": "never read"} if r["closed"]
                    else {"bad": "behind the position"} if r["passed"]
                    else {"dim": r["as"] or ("read" if r["taps"] else "waiting")}
                )
                lines.append([{"token": r["event"], "hollow": r["commit"] is None},
                              " " + self.events[r["event"]]["label"] + " ", status])
        elif kind == "sink":
            for key, v in sorted(self.values.get(hop_id, {}).items()):
                lines.append([{"bad": f"{key} {v['text']}"}] if v["bad"] else [f"{key} ", v["text"]])
            for m in self.missing:
                if m["hop"] == hop_id:
                    lines.append([{"missing": f'{self.key(m["event"])} {m["text"] or "is not here"}'}])
        else:
            if self.is_down(hop_id):
                lines.append([{"b": "Down"}])
            for r in self.rails.values():
                if r["from"] == hop_id and r["commit"] is None:
                    lines.append([f'{r["lane"] or "Transaction"}: ' if r["lane"] else "", "transaction open"])
            held = [c["event"] for c in self.copies if c["end"] is None and c["stays"][-1]["hop"] == hop_id]
            if held and not self.is_down(hop_id):
                parts = ["Holding "] if kind == "service" else []
                lines.append(parts + [{"token": e} for e in held])
            for p in self.position.values():
                if p["by"] == hop_id:
                    lines.append([f'Saved position {p["text"]}'])
            if hop_id in self.notes:
                lines.append(self.notes[hop_id])
        for s in self.states:
            if s["hop"] == hop_id and s["t1"] is None:
                lines.append([s["text"]])
        return lines

    # Where things go, as a share of each hop's height

    def lanes(self):
        spot = {}
        for hop_id in self.order:
            hop, named = self.hops[hop_id], self.hops[hop_id].get("lanes")
            stays = [(s["in"], s["out"] or self.n, s) for c in self.copies for s in c["stays"] if s["hop"] == hop_id]
            stays += [(r["t0"], r["commit"] or self.n, r) for r in self.rails.values() if r["from"] == hop_id]
            if named:
                for _, _, s in stays:
                    s["f"] = (named.index(s["lane"]) + 0.5) / len(named)
            elif hop["kind"] == "sink":
                keys = [self.key(e) for e in self.events
                        if any(c["event"] == e and c["stays"][-1]["hop"] == hop_id for c in self.copies)
                        or any(m["event"] == e and m["hop"] == hop_id for m in self.missing)]
                keys = list(dict.fromkeys(keys))
                for c in self.copies:
                    if c["stays"][-1]["hop"] == hop_id:
                        c["stays"][-1]["f"] = (keys.index(self.key(c["event"])) + 0.5) / len(keys)
                for m in self.missing:
                    if m["hop"] == hop_id:
                        m["f"] = (keys.index(self.key(m["event"])) + 0.5) / len(keys)
            else:
                # Copies that wait together: the first to arrive is lowest, nearest the exit.
                stays.sort(key=lambda s: s[0])
                group, end = [], -1.0
                for start, stop, s in stays + [(float("inf"), float("inf"), None)]:
                    if start >= end and group:
                        for i, g in enumerate(group):
                            g["f"] = 0.5 if len(group) == 1 else 0.74 - 0.48 * i / (len(group) - 1)
                        group = []
                    group.append(s)
                    end = max(end, stop)
            rows = sorted((r for r in self.rails.values() if r["hop"] == hop_id), key=lambda r: self.rank[r["event"]])
            top, gap = {1: (0.42, 0.26), 2: (0.32, 0.26), 3: (0.26, 0.21)}.get(len(rows), (0.3, 0.2))
            for i, r in enumerate(rows):
                r["row"] = top + gap * i
            spot[hop_id] = (rows, top, gap)
        return spot

    def drawing(self):
        spot = self.lanes()

        def gate(store, rank):
            rows, top, gap = spot[store]
            passed = sum(1 for r in rows if rank is not None and self.rank[r["event"]] <= rank)
            return top + gap * (passed - 0.5) if passed else top - gap * 0.62

        for d in self.downs:
            for c in self.copies:
                last = c["stays"][-1]
                if c["end"] is None and last["hop"] == d["hop"] and last["in"] <= d["t0"] < (d["t1"] or self.n):
                    last["out"], c["end"] = d["t0"], "crash"
        for c in self.copies:  # if a crash took a missing event, that is where it went wrong
            if c["end"] == "crash" and any(m["event"] == c["event"] for m in self.missing):
                c["wrong"] = c["stays"][-1]["out"]
                self.label(c["wrong"], ("stay", c, -1), "lost", 0, "bad")
        overtakes = []
        for i, a in enumerate(self.copies):
            for j, b in enumerate(self.copies):
                if self.key(a["event"]) != self.key(b["event"]) or a["event"] == b["event"]:
                    continue
                for s in a["stays"]:
                    for x, r in enumerate(b["stays"][:-1]):
                        if (s["hop"] == r["hop"] and self.hops[s["hop"]]["kind"] == "queue"
                                and s["in"] < r["in"] < r["out"] < (s["out"] or self.n)):
                            overtakes.append({"slow": i, "fast": j, "stay": x, "f": s["f"], "hop": s["hop"],
                                              "text": f'{b["event"]} overtakes {a["event"]}'})
        firsts = {s["hop"]: s["t"] for s in reversed(self.scans)}
        gates = [
            {"hop": store, "pts": [{"t": firsts.get(store, 0), "f": gate(store, None), "text": ""}]
             + [{"t": p["t"], "f": gate(store, p["rank"]), "text": p["text"]} for p in pts]}
            for store, pts in self.gates.items()
        ]
        labels = []
        for text in self.labels:
            kind, thing = text["where"][:2]
            if kind == "tx":
                hop, f = thing["from"], thing["f"]
            elif kind == "rail":
                hop, f = thing["hop"], thing["row"]
            else:
                stay = thing["stays"][text["where"][2]]
                hop, f = stay["hop"], stay["f"]
            labels.append({"t": text["t"], "hop": hop, "f": f, "text": text["text"], "rank": text["rank"], "tone": text["tone"]})
        return {
            "steps": self.steps,
            "rails": [{k: r[k] for k in ("event", "hop", "row", "from", "f", "t0", "t1", "commit", "tx", "taps", "done", "as",
                                         "passed", "closed")} for r in self.rails.values()],
            "copies": [{"event": c["event"], "tap": c["tap"] and {**c["tap"], "f": self.rail(c["event"], c["tap"]["hop"])["row"]},
                        "wrong": c["wrong"], "end": c["end"],
                        "stays": [{k: s[k] for k in ("hop", "f", "in", "out")} for s in c["stays"]]} for c in self.copies],
            "scans": [{"t": s["t"], "by": s["by"], "hop": s["hop"], "asks": s["asks"], "blocked": s["gate"] is not None,
                       "f": gate(s["hop"], s["gate"])} for s in self.scans],
            "gates": gates, "downs": self.downs, "states": self.states, "missing": self.missing,
            "labels": labels, "overtakes": overtakes,
        }


# ---------------------------------------------------------------- checks


def evidence_of(data, value, where, root, out):
    ev = data.get("evidence", {}).get(value) if isinstance(value, str) else value
    if not isinstance(ev, dict):
        out.append(f"{where}: needs evidence. Use code, assumed or tested")
        return None
    kind = ev.get("kind")
    field = {"code": "at", "assumed": "why", "tested": "command"}.get(kind)
    if not field:
        out.append(f'{where}: evidence kind must be code, assumed or tested, not "{kind}"')
        return None
    if not str(ev.get(field, "")).strip():
        out.append(f'{where}: "{kind}" evidence needs "{field}"')
        return None
    if kind == "tested" and not str(ev.get("scope", "")).strip():
        out.append(f'{where}: "tested" evidence needs "scope": say what was real in the test and what was not')
    if kind == "code":
        for ref in str(ev["at"]).split(","):
            m = re.fullmatch(r"\s*(.+?):(\d+)(?:-(\d+))?\s*", ref)
            if not m:
                out.append(f'{where}: "{ref.strip()}" is not file:line or file:start-end')
                continue
            path, last = Path(root) / m[1], int(m[3] or m[2])
            if not path.is_file():
                out.append(f"{where}: {m[1]} does not exist under {root}")
            elif last > len(path.read_text(errors="replace").splitlines()) or int(m[2]) < 1:
                out.append(f"{where}: {m[1]} has no line {last}")
    return ev


def texts(value, path=""):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from texts(v, f"{path}.{k}" if path else k)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from texts(v, f"{path}[{i}]")


def check_events(events, where, out):
    if len(events) > MAX_EVENTS:
        out.append(f"{where}: {len(events)} events, and the chart holds {MAX_EVENTS}. Keep the ones the failure needs")
    for i, e in enumerate(events):
        if not e.get("id") or not e.get("label"):
            out.append(f'{where}[{i}]: needs "id" and "label"')
        elif len(e["id"]) > 2:
            out.append(f"{where}[{i}]: keep the id to 1 or 2 characters, it is drawn in a small circle")


def compile_file(data, root):
    """Return (page data, problems)."""
    out = []
    for field in ("title", "hops", "events", "lenses", "assumptions"):
        if not data.get(field):
            out.append(f'"{field}" is missing or empty')
    if out:
        return None, out
    for path, text in texts(data):
        if OVERCLAIM.search(text) and not path.startswith("evidence") and ".diff" not in path:
            out.append(f'{path}: do not say "{OVERCLAIM.search(text)[0]}". Say what was found and what was assumed')
    if len(data["hops"]) > MAX_HOPS:
        out.append(f'{len(data["hops"])} hops, and the chart holds {MAX_HOPS}. Draw the path that fails and list the rest in "branches"')
    check_events(data["events"], "events", out)
    seen = set()
    for i, h in enumerate(data["hops"]):
        for field in ("id", "name", "kind"):
            if not h.get(field):
                out.append(f'hops[{i}]: "{field}" is missing')
        if h.get("kind") not in KINDS:
            out.append(f'hops[{i}]: kind must be one of {", ".join(KINDS)}')
        if h.get("id") in seen:
            out.append(f'hops[{i}]: "{h["id"]}" is used twice')
        seen.add(h.get("id"))
    for i, b in enumerate(data.get("branches", [])):
        if b.get("after") not in seen or not b.get("name") or not b.get("note"):
            out.append(f'branches[{i}]: needs "after" (a hop id), "name" and "note"')
    for i, a in enumerate(data["assumptions"]):
        if not isinstance(a, dict) or not a.get("text"):
            out.append(f'assumptions[{i}]: needs "text"')
    if out:
        return None, out

    page_lenses = {}
    for lens, designs in data["lenses"].items():
        if lens not in LENSES or not designs or set(designs) - set(DESIGNS):
            out.append(f'lenses.{lens}: lenses are {", ".join(LENSES)}, each with "before" and maybe "after"')
            continue
        for design, view in designs.items():
            at, before = f"{lens}/{design}", len(out)
            for field in ("headline", "summary", "result", "hops", "steps"):
                if not view.get(field):
                    out.append(f'{at}: "{field}" is missing or empty')
            if view.get("result") not in ("fails", "none-found"):
                out.append(f'{at}: "result" must be "fails" or "none-found"')
            if view.get("events"):
                check_events(view["events"], f"{at} events", out)
            if len(out) > before:
                continue
            ids = {e["id"] for e in view.get("events") or data["events"]}
            if len(view["steps"]) > MAX_STEPS:
                out.append(f'{at}: {len(view["steps"])} steps, and the chart holds {MAX_STEPS}. Merge steps that change nothing')
            hops = {}
            for h in data["hops"]:
                claim = view["hops"].get(h["id"])
                if not claim or not claim.get("does"):
                    out.append(f'{at}: hop "{h["id"]}" needs "does"')
                    continue
                if claim.get("flag") not in (None, *FLAGS):
                    out.append(f'{at}: hop "{h["id"]}": flag must be breaks or weak')
                hops[h["id"]] = {"does": claim["does"], "flag": claim.get("flag", ""),
                                 "ev": evidence_of(data, claim.get("evidence"), f'{at} hop "{h["id"]}"', root, out)}
            broken = [h for h, c in hops.items() if c["flag"] == "breaks"]
            for h in set(view["hops"]) - seen:
                out.append(f'{at}: no hop called "{h}"')
            steps = []
            for k, s in enumerate(view["steps"], 1):
                where = f"{at} step {k}"
                if not s.get("say") or not isinstance(s.get("do"), list) or not s["do"]:
                    out.append(f'{where}: needs "say" and at least one action in "do"')
                    continue
                for token in TOKEN.findall(s["say"]):
                    if token not in ids:
                        out.append(f"{where}: {{{token}}} is not an event")
                for i, a in enumerate(s["do"], 1):
                    verb = a.get("do")
                    if verb not in VERBS:
                        out.append(f'{where}, action {i}: no action called "{verb}". Use {", ".join(VERBS)}')
                        continue
                    must, may = VERBS[verb]
                    fields = set(a) - {"do", "wrong"}
                    if must - fields:
                        out.append(f'{where}, action {i} ({verb}): missing {", ".join(sorted(must - fields))}')
                    if a.get("wrong") and verb not in CAN_GO_WRONG:
                        out.append(f'{where}, action {i} ({verb}): "wrong" goes on {", ".join(CAN_GO_WRONG)}. For a loss, use "missing"')
                    if fields - must - may:
                        out.append(f'{where}, action {i} ({verb}): unknown {", ".join(sorted(fields - must - may))}')
                steps.append({**s, "evidence": evidence_of(data, s.get("evidence"), where, root, out)})
            if len(out) > before:
                continue
            replay = Replay(data, {**view, "steps": steps})
            try:
                drawn = replay.run()
            except Problem as p:
                out.append(f"{at} {p}")
                continue
            if view["result"] == "fails" and (not replay.failed or len(broken) != 1):
                out.append(f'{at}: result is "fails", so mark one hop with "breaks" and show the failure: a row that is passed over, '
                           'an event that is "missing", or an action marked "wrong"')
            if view["result"] == "none-found" and (replay.failed or broken):
                out.append(f'{at}: result is "none-found", but the steps or the hops show a failure')
            page_lenses.setdefault(lens, {})[design] = {
                "headline": view["headline"], "summary": view["summary"], "result": view["result"], "hops": hops,
                "events": view.get("events") or data["events"], **drawn}
        if "before" not in designs:
            out.append(f'lenses.{lens}: needs "before"')
    if out:
        return None, out
    return {
        "title": data["title"], "subtitle": data.get("subtitle", ""),
        "hops": [{**h, "short": h.get("short", h["name"].split()[0])} for h in data["hops"]],
        "branches": data.get("branches", []),
        "designs": {"before": "First design", "after": "With the fix", **data.get("designs", {})},
        "lenses": {k: page_lenses[k] for k in LENSES if k in page_lenses},
        "assumptions": data["assumptions"], "fix": data.get("fix"),
    }, []


# ---------------------------------------------------------------- command line


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=("check", "build"))
    ap.add_argument("file", type=Path)
    ap.add_argument("-o", "--out", type=Path, help="page to write (default: next to the file)")
    ap.add_argument("--root", type=Path, help='folder that "code" evidence is relative to')
    args = ap.parse_args(argv)
    try:
        data = json.loads(args.file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"cannot read {args.file}: {e}", file=sys.stderr)
        return 2
    page, problems = compile_file(data, args.root or args.file.parent)
    if problems:
        print(f"{args.file}: {len(problems)} problem{'s' if len(problems) > 1 else ''}")
        for p in problems:
            print(f"  - {p}")
        return 1
    views = [f"{lens}/{d}" for lens, ds in page["lenses"].items() for d in ds]
    if args.command == "check":
        print(f"{args.file}: ok, {len(views)} view{'s' if len(views) > 1 else ''} ({', '.join(views)})")
        return 0
    template = (Path(__file__).resolve().parent.parent / "assets" / "template.html").read_text(encoding="utf-8")
    blob = json.dumps(page, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    title = page["title"].replace("&", "&amp;").replace("<", "&lt;")
    html = template.replace("<!--TITLE-->", title).replace("/*DATA*/", blob)
    dest = args.out or args.file.with_name(args.file.name.split(".")[0] + ".html")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(html, encoding="utf-8")
    print(f"wrote {dest} ({len(html) // 1024} KB, {len(views)} view{'s' if len(views) > 1 else ''})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
