# Roadmap

## Status (2026-12-26)

Version 0.1 is built: the skill, the script, the page template, four examples, tests and plugin files. The repository
is public, and the live examples are at [jayantak.com/dataflow-xray](https://jayantak.com/dataflow-xray/).

That page is a copy of `docs/`, kept in the owner's website repository. After a change to `docs/`, run
`python3 tools/sync-dataflow-xray.py` there. GitHub Pages is on too, but its address redirects to the same page.

## Next steps, in order

1. **Upload `docs/img/social.png`** as the social preview, in the repository settings (owner).
2. **List it** where people look for skills: the skill directories, and one short post with the outbox page.
3. **Try it on a real repository**, with a person who has not seen it. Watch where they get stuck.

## Later

- Batch loads, joins of two streams, and more than one branch on a page.
- Lenses for freshness, backfills and personal data.
- An MCP server for a live view in chat.
