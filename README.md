# dataflow-xray

[![CI](https://github.com/jayantak/dataflow-xray/actions/workflows/ci.yml/badge.svg)](https://github.com/jayantak/dataflow-xray/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Watch your data pipeline lose an event, before it does.** A skill for coding agents. Ask for a review of an outbox, a
queue or a stream, and get one page that shows where data can be lost, duplicated or reordered. Step through it and see
the exact moment it goes wrong.

[![Order 1041 is paid, and the warehouse never hears about it. Its line turns crimson in the outbox table, where the relay has already read past it.](docs/img/outbox-by-position.png)](https://jayantak.github.io/dataflow-xray/outbox-by-position.html)

**[Try the live examples](https://jayantak.github.io/dataflow-xray/)**

Agents are good at finding these bugs. They explain them in a wall of text. The failure is a sequence across several
parts, and a sequence is easier to watch than to read.

## Install

**Claude Code**

```
/plugin marketplace add jayantak/dataflow-xray
/plugin install dataflow-xray@dataflow-xray
```

**Other agents that read skills** (Codex, Cursor and more)

```bash
npx skills add jayantak/dataflow-xray
```

**By hand:** copy `skills/dataflow-xray` into your agent's skills folder.

It needs Python 3.9 or newer. There are no packages to install, and the pages work offline.

## Use

Ask in your own words:

- *Can our outbox relay lose events? Show me.*
- *Review this consumer. What happens if it dies between the write and the commit?*
- *We dedupe by event id. Is that enough with four workers?*
- *Why does the old value sometimes come back?*

## What you get

- **Three lenses:** loss, duplicates and order.
- **A replay:** time runs across, hops run down, and each event is a line. Crimson appears only where data goes wrong.
- **Before and after:** the fix meets the same crash or the same delay at the same moment.
- **Evidence on every claim:** `code` has a file and line, `tested` has the command that ran, and `assumed` has the
  reason.
- **One HTML file** that you can open offline or attach to a pull request. It works on phones, in light and dark, and by
  keyboard, and every step is also written out as text.

## How it works

The agent writes a [small JSON file](skills/dataflow-xray/references/format.md) that says what happened, in order. A
script replays it and refuses steps that could not happen: a read of a row that is not committed, or work in a service
that is down. Then it draws the page. The agent writes no page code.

```bash
python3 skills/dataflow-xray/scripts/xray.py check examples/kafka-early-commit/kafka.xray.json
python3 skills/dataflow-xray/scripts/xray.py build examples/kafka-early-commit/kafka.xray.json -o page.html
```

## Examples

| Page | What goes wrong | Evidence |
|---|---|---|
| [Outbox by position](examples/outbox-by-position) | The relay reads past a row that commits late | Ran against Postgres 18, with a list as the queue |
| [Kafka early commit](examples/kafka-early-commit) | The offset is saved before the work is done | Kafka documentation |
| [Marker before work](examples/marker-before-work) | The duplicate check skips the only retry | Design only |
| [Dedupe is not order](examples/dedupe-is-not-order) | A late event overwrites a newer one | Design only |

## Limits

- **It shows the sequences your agent chose. It does not search for others.** A page that says "No failure found" is
  not a proof.
- The script checks that a sequence is possible and that each claim names its evidence. It can't check that the claim
  is true. Read the assumptions.
- One path at a time: 7 hops, 10 steps, 3 events. Batch loads, stream joins and loops do not fit.

## Credits

The idea of an agent skill that draws step-by-step system pages comes from
[architecture-diagram-skill](https://github.com/konraddzbik/architecture-diagram-skill). No code is shared. The chart
borrows from the train timetables that Étienne-Jules Marey made famous. The pages embed
[Instrument Sans](https://github.com/Instrument/instrument-sans) and
[Martian Mono](https://github.com/evilmartians/mono), both under the SIL Open Font License.

## Contributing

If the page got your pipeline wrong, or your pipeline does not fit, open an issue with the shape of it. To change the
code, run `python3 -m unittest discover tests` first. [PROBLEM.md](PROBLEM.md) says what this is for, and
[ROADMAP.md](ROADMAP.md) says what is next.

## License

MIT, see [LICENSE](LICENSE).
