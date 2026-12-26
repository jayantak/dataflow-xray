---
name: dataflow-xray
description: Draw a data pipeline as one interactive HTML page that shows where it can lose, duplicate or reorder data, and lets people step through the failure. Use when someone designs, reviews, debugs or explains a pipeline built on an outbox, queue, stream, consumer group, change data capture, webhook, retry or dedupe step (Postgres, SQS, Kafka, RabbitMQ, Kinesis, Debezium, a warehouse and the like), or asks "can this lose events", "is this exactly once", "why is this row missing", "why did this run twice", "why is the old value back". Not for general architecture diagrams, load tests or cost.
license: MIT
compatibility: Needs Python 3.9 or newer. No packages, no network.
---

# dataflow-xray

You write a small JSON file that says what happened, in order. A script replays it, refuses steps that could not
happen, and builds one HTML page. You never write page code or coordinates.

`SKILL` below is the folder this file is in.

## Steps

1. **Read the real pipeline.** Follow one record from where it is written to where it ends up. For each hop, find out
   when it commits, when it acknowledges, and what it remembers after a crash. Name the real system: an SQS standard
   queue and a Kafka partition make different promises about order.
2. **Look for a failure in each lens.** Use the questions below. If you can run the pipeline or a small copy of it in
   a throwaway place, do. A sequence that really ran beats one you argued for.
3. **Choose the shortest sequence that shows it.** One record is often enough for a loss or a duplicate, and two for
   order. Merge steps that change nothing. Leave out a lens that has nothing to show.
4. **Write `<name>.xray.json`.** Read [references/format.md](references/format.md) first. It has the fields, the
   actions and a complete small file.
5. **Check and build.**

   ```bash
   python3 SKILL/scripts/xray.py check name.xray.json --root path/to/repo
   python3 SKILL/scripts/xray.py build name.xray.json --root path/to/repo -o name.html
   ```

   Fix every problem it prints. If it says a step could not happen, the sequence is wrong, not the script. Think again
   about the failure before you change the wording.
6. **Look at every view** if you have a browser tool. Add the view to the address: `name.html#loss/before/8` is the lens,
   the design and the step. Check that the last step shows the failure, and that crimson is only on what went wrong. The
   script can't check that the picture tells the right story.
7. **Tell the user** what fails and where, in two or three sentences. Give the path to the page. Say which claims are
   assumed, because those are the ones they should check.

## Where to look

**Loss**
- Does a reader save a position (last id, offset, timestamp) that can move past something it never saw? Ids and
  timestamps can commit out of order.
- Is the message acknowledged, or the offset saved, before the work is finished?
- Is a "seen" marker saved before the work it stands for?
- Are there two writes with no shared transaction, such as a table and then a queue?

**Duplicates**
- What happens if it crashes after the side effect and before it records that?
- Does the queue deliver at least once? Can a message come back while a slow worker still holds it?
- Does the last write add (`count + 1`, insert) where it should set?

**Order**
- Do two workers handle the same key at once?
- Does the queue promise order, and for which key?
- Does the last write win, whatever its age? Removing duplicates by event id does not help here.

## Rules

- **Never say "safe"**, "guaranteed" or "bulletproof". Write "No failure found" and list the assumptions. The script
  refuses some of these words. The rule covers your reply too.
- **Every claim has evidence.** `code` is a file and line you read. `tested` is a command you ran, and it says what was
  real and what stood in for something else. All the rest is `assumed`, with the reason. If you did not run it, it is
  not tested. If you know it from memory or from the vendor's documentation, it is assumed.
- **Do not invent a failure.** If a lens holds up, use `"result": "none-found"` and show the hardest sequence you tried.
- **A fix gets the same bad luck.** The "after" view has the same crash or the same reordering at the same point.
  Say what the fix costs.
- **Keep to one path.** At most 7 hops, 10 steps and 3 events. If the pipeline branches, draw the branch that fails and
  list the others in `branches`.
- **Short plain sentences.** The headline says what a person would notice ("Order 1041 is paid. The warehouse never
  hears about it."), not the name of the bug.
- Ask before you put a page somewhere public. It can contain file paths and system names.

## What it cannot draw

Joins of two streams, loops between services, and a batch where each row matters. A batch that fails as a group is
fine: one event can stand for "rows 501 to 600". For the rest, say so and explain it in text.
