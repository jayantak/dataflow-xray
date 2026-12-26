# The data file

One JSON file, usually called `<name>.xray.json`. The script checks all of it and names each problem.

- [A complete small file](#a-complete-small-file)
- [Fields](#fields)
- [Evidence](#evidence)
- [Views](#views)
- [Actions](#actions)
- [Recipes](#recipes)

## A complete small file

A worker marks a message as seen, crashes, and then skips the retry.

```json
{
  "title": "Invoice requests",
  "hops": [
    {"id": "queue", "name": "SQS queue", "short": "Queue", "kind": "queue"},
    {"id": "worker", "name": "Worker", "kind": "service"},
    {"id": "seen", "name": "Seen messages", "short": "Seen", "kind": "store"},
    {"id": "invoices", "name": "Invoices table", "short": "Invoices", "kind": "sink"}
  ],
  "events": [{"id": "1", "key": "Invoice 88", "label": "invoice 88"}],
  "evidence": {
    "design": {"kind": "assumed", "why": "From the design document. Nothing was run."},
    "sqs": {"kind": "assumed", "why": "AWS documentation. Not run against SQS."}
  },
  "lenses": {
    "loss": {
      "before": {
        "headline": "The retry is skipped. Nobody is ever invoiced.",
        "summary": "The worker marks a message as seen before it does the work, and crashes in between.",
        "result": "fails",
        "hops": {
          "queue": {"does": "Hands a message out again if it is not deleted in time.", "evidence": "sqs"},
          "worker": {"does": "Marks the message, then writes the invoice.", "flag": "breaks", "evidence": "design"},
          "seen": {"does": "Remembers messages that were started, not finished.", "flag": "weak", "evidence": "design"},
          "invoices": {"does": "Holds what was written.", "evidence": "design"}
        },
        "steps": [
          {"say": "The worker takes message {1} and marks it as seen.", "evidence": "design", "do": [
            {"do": "start", "event": "1", "at": "queue"},
            {"do": "move", "event": "1", "from": "queue", "to": "worker"},
            {"do": "state", "at": "seen", "text": "1 is marked seen"}]},
          {"say": "It crashes before it writes the invoice.", "evidence": "design", "do": [
            {"do": "crash", "at": "worker"}]},
          {"say": "The queue makes {1} available again.", "evidence": "sqs", "do": [
            {"do": "move", "event": "1", "from": "worker", "to": "queue"},
            {"do": "restart", "at": "worker"}]},
          {"say": "The worker finds the mark and skips {1}. The invoice is never written.", "evidence": "design", "do": [
            {"do": "move", "event": "1", "from": "queue", "to": "worker"},
            {"do": "skip", "event": "1", "at": "worker", "wrong": true},
            {"do": "missing", "event": "1", "at": "invoices"}]}
        ]
      }
    }
  },
  "assumptions": [
    {"text": "The queue keeps the message for longer than the worker is down."},
    {"text": "The sequence was chosen by hand. Other sequences were not searched."}
  ]
}
```

## Fields

| Field | Needed | What it is |
|---|---|---|
| `title` | yes | The pipeline, in two or three words |
| `subtitle` | | One line about it |
| `hops` | yes | The path, in order. At most 7 |
| `events` | yes | The records to follow. At most 3 |
| `lenses` | yes | `loss`, `duplicates`, `order`. Leave out the ones with nothing to show |
| `assumptions` | yes | A list of `{"text": "..."}`. Add `"lens": "loss"` or `"design": "after"` to show it only there, and `link` for a source |
| `evidence` | | Named evidence, so that you write it once |
| `designs` | | Names for the switch: `{"before": "Auto commit", "after": "Commit after the write"}` |
| `branches` | | Paths that are not drawn: `{"after": "<hop id>", "name": "Email group", "note": "has its own offset"}` |
| `fix` | | `{"changes": [{"title", "why", "at", "diff": ["- old", "+ new"]}], "cost": "What it costs: ..."}`. `at` is a file and line, such as `relay.py:47` |

**A hop** has `id`, `name`, `kind`, and maybe `short` (one word, for phones) and `lanes` (names of parallel instances,
such as `["Worker 1", "Worker 2"]`). If a hop has lanes, each action that arrives there says which `lane`.

| Kind | Use it for | Drawn as |
|---|---|---|
| `service` | Code that runs: an app, a relay, a consumer | A place that holds events, and can crash |
| `store` | Rows or messages that stay after a read: an outbox table, a Kafka topic, a table of seen ids | One line per row, which readers copy from |
| `queue` | Messages that leave when they are taken: SQS, RabbitMQ | A place that holds events |
| `sink` | Where the data should end up | One line per key |

**An event** has `id` (1 or 2 characters), `label` ("1041 paid") and maybe `key` ("1041"). Two events with the same key
change the same thing, so the later write replaces the earlier one. One event can stand for a group: "rows 501 to 600". In a store, the events are in id order: the order
of this list.

## Evidence

Each hop and each step needs `evidence`: a name from the `evidence` table, or an object.

| Kind | Needs | Example |
|---|---|---|
| `code` | `at` | `{"kind": "code", "at": "src/relay.py:44-48"}`. The script checks that the lines exist under `--root` |
| `tested` | `command`, `scope` (a few words: what was real, what stood in) | `{"kind": "tested", "command": "uv run replay.py", "scope": "Postgres 18, with a list as the queue"}` |
| `assumed` | `why` | `{"kind": "assumed", "why": "AWS documentation. Not run against SQS."}` |

`command` is what someone types at the root of the repository. Code you propose but that does not exist yet is `assumed`.

## Views

Each lens has a `before` and maybe an `after`. A view has:

- `headline`: what a person would notice.
- `summary`: one or two sentences on why.
- `result`: `fails` or `none-found`. The page adds "No failure found in this sequence" by itself.
- `hops`: for **every** hop, `does` (one sentence on what it promises for this lens), `evidence`, and maybe `flag`.
  Use `breaks` for the one hop where it goes wrong, and `weak` for hops that make it possible.
- `steps`: at most 10. Each has `say`, `evidence` and `do`, a list of actions. In `say`, write an event as `{1}`.
- `events`: only if this lens follows different events from the rest of the file.

A view that `fails` marks exactly one hop as `breaks`, and its steps show the failure. A view with `none-found` has
neither.

## Actions

| Action | Fields | Meaning |
|---|---|---|
| `write` | `event`, `from`, `to`, maybe `lane`, `open` | A service adds a row to a store. `"open": true` means the transaction is not committed yet |
| `commit` | `event`, maybe `label` | That transaction commits, and the row becomes visible |
| `start` | `event`, `at`, maybe `lane` | An event appears in a service or queue, with no store before it. Use it again for a second delivery |
| `read` | `by`, `at`, `gets`, maybe `asks` | A service reads a store and gets copies. `gets` can be `[]`. `asks` is the short query |
| `position` | `at`, `by`, `after`, maybe `label` | The reader saves that it has read up to this event |
| `mark` | `event`, `at`, `as` | The row itself is marked, for example `"as": "sent"` |
| `move` | `event`, `from`, `to`, maybe `lane` | A copy goes to a service or queue. It can go back up, for a redelivery |
| `land` | `event`, `from`, `to`, `value` | A copy is written to a sink. `value` is what the row now says |
| `skip` | `event`, `at`, maybe `label` | A service drops the copy on purpose |
| `crash`, `restart` | `at` | A service dies, and comes back. What it held in memory is gone, unless you `move` it back to a queue |
| `state` | `at`, `text` | A short note on a hop that stays until the next one. `""` clears it |
| `missing` | `event`, `at`, maybe `text` | At the end, the sink does not have this event. If it has an old value instead, say so: `"text": "still says open"` |

Add `"wrong": "second box"` to the `move`, `land` or `skip` where data goes wrong. The words label the line, and the line
turns crimson. A loss needs no `wrong`: a position that steps over a row and an event that is `missing` turn crimson by
themselves.

The script refuses what could not happen: a read of an uncommitted row, a read behind the saved position, work in a
service that is down, or a move from a place the event is not in.

## Recipes

| Failure | How to show it |
|---|---|
| Position moves past a late commit | `write` the first with `open`, `write` the second, `read`, `position`, `commit` the first, `read` with `gets: []`, `missing` |
| Offset saved before the work | `read` two, `position` after the second, `land` the first, `crash`, `restart`, `read` with `gets: []`, `missing` |
| Position splits rows with one timestamp | `write` both, `read` the first, `position` after the **second** (they share the timestamp), `read` with `gets: []`, `missing` |
| Marker saved before the work | The file above |
| Sent, then crashed before saving that | `read`, `move`, `crash`, `restart`, `read` again, `move`, `land` with `wrong` |
| Queue delivers twice | `start` the same event at the queue a second time |
| Late event wins | Two events with one `key`. `move` and `land` the second, then the first with `wrong` |

**Two failures in one lens:** make two files, one for each. A page shows one sequence per lens.

**A fix that saves a position behind rows it has read** (to read them again) has no position line. Use `state` on the
reader: `"text": "Saved xid 700"`.
