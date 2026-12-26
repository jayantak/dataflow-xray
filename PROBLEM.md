# Problem statement

**Status:** draft, 2026-12-26. No code yet. Items under "Proposed" and "Open questions" are not decided.

## Problem

Coding agents are good at reasoning about data systems. Ask one if a pipeline can lose, duplicate or reorder
data, and it often finds the real failure. But the answer is a wall of text.

- **People can't see it.** The failure is a sequence across several parts, and prose hides the sequence.
- **Diagrams don't show it.** Architecture diagrams show what connects to what. They rarely show what each hop
  guarantees, or how it breaks.
- **Claims look alike.** A fact read from code and a guess about a queue setting are written with equal confidence.

## Goal

You ask your agent to design or review a data pipeline. You get one interactive page that shows where data can be
lost, duplicated or reordered, and lets you watch it happen.

## Who it is for

Engineers who design or review data pipelines with a coding agent: outboxes, queues, streams, change data capture,
batch loads, warehouses.

## What the page shows

| Part | What it does |
|---|---|
| **Map** | Sources, services, queues, jobs and tables, with data moving through them |
| **Lenses** | Loss, duplicates, order. Switch one on, and each hop shows what it guarantees and where that breaks |
| **Failure replay** | Pick a weak hop and step through the exact sequence: the event that vanishes, the old value that wins |
| **Evidence** | Every claim is marked **code** (with file and line), **assumed** (with the reason) or **tested** (with the command) |
| **Before and after** | Two designs side by side, to show what a fix changes |

## Principles

1. **The picture is the product.** If the page isn't clearly better than the agent's text answer, the skill has no
   reason to exist.
2. **Never say "safe".** Say "no failure found", and list what was assumed.
3. **A pretty page must not make a guess look like a fact.** Evidence labels are always visible, not hidden in a tooltip.
4. **Name the real system.** "SQS standard" and "Kafka, keyed by order id" behave differently. "Queue" is not enough
   to make a claim about order.

## Evidence so far

Small test, 2026-12-26. Plain agents, no skill, one run each, short and clearly written designs:

| Design | Hidden problem | Result |
|---|---|---|
| Outbox relay that remembers the last id it read | An event is lost and nothing crashes, because ids can commit out of order | Found |
| Dedupe by event id, four consumers on an unordered queue | An old value overwrites a new one | Found |
| Dedupe marker written before the work | The event is lost if the worker dies in between | Found |
| Version check on write, sent flag in the outbox | None | Passed, with a fair warning about broker durability |

Two agents asked to design an outbox pipeline from scratch both avoided the first problem.

**What this means:** finding the bug is not the gap. Showing it is.
**Limits:** four small designs. Nothing was tested on a large codebase.

## What exists

From docs and source, not from use.

| Project | What it does | What I did not find in it |
|---|---|---|
| [architecture-diagram-skill](https://github.com/konraddzbik/architecture-diagram-skill) (MIT) | Animated, step-by-step architecture pages, with links to code and "assumed" marks. **The main inspiration.** | A view of data guarantees or failures |
| [Breakscale](https://github.com/workersio/breakscale) (MIT) | Simulates load and faults, with an MCP server that agents use | Message order, or data pipelines as such |
| [Datadef](https://datadef.io/) (paid) | Data diagrams with column lineage, through MCP | Failure behaviour |
| [data-pipeline](https://github.com/mrigankad/data-pipeline) (MIT) | Pipeline spec with a checker | An interactive view |
| [LikeC4](https://github.com/likec4/likec4) (MIT) | Architecture diagrams as code | A view of data guarantees |

Ideas are free to borrow. Copied code keeps its license notice.

## Proposed scope for version 0.1

- One skill that works in Claude Code, and in other agents that read `SKILL.md`.
- The agent writes a small **data file** that describes the pipeline. A fixed **page template** draws it. The agent
  does not write page code, so every page looks right and the file can be checked by a script.
- One self-contained HTML file as output, which works offline.
- Three lenses, failure replay, evidence labels. Before and after if it fits.
- Three worked examples: the first three designs in the table above.

**Out of scope:** an MCP server, a live canvas, load or cost simulation, a failure-search engine, and lenses for
freshness, backfills or personal data. Some of these may come later.

## Done means

| Check | Target |
|---|---|
| A new user installs it and gets a page from one prompt | Works in a clean session |
| Someone who has not seen the design explains the failure from the page alone | Within a minute |
| Claims without an evidence label | None, enforced by the script |
| The sound design | The page shows no invented failure |
| Pages in light, dark and phone width | All readable |

## Stop conditions

1. **The first hand-made page.** If it isn't clearly better to look at than the text answer, stop.
2. **Generated pages.** If agents need repeated hand fixes to produce a good page from the template, rethink the
   data file before adding anything.

## Risks

- **Easy to copy.** The closest skill could add a data view. The edge is taste and data judgement, not technology.
- **Wrong but convincing.** The page can make a bad analysis look right. Principle 3 is the defence, and it is partial.
- **Used once per design.** It has to be good enough to reach for again.

## Open questions

1. Is `dataflow-xray` the right name? No match on npm or in GitHub repository names on 2026-12-26.
2. What should it look like? This matters most, and comes first.
3. Which pipeline should the first page show? Suggested: the outbox that loses an event with no crash.
4. When may a claim be marked "tested"?
