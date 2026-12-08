---
name: knowledge
description: "Search the user's Obsidian vault, then code history, Slack and Notion, and reconcile past decisions into a decided, discussed or superseded answer. Use when checking whether code or an architectural choice was deliberate, before implementing something the team has likely discussed, or when asked what was decided about a topic, person or meeting."
argument-hint: "<question or topic>"
---

- Read-only: raw notes change only by an exact diff the user approves; never write to Slack or Notion.
- Cite a source for every claim. Stop reading any hit with customer names, contact details, health or financial data; cite its link or path.
- `${XDG_CONFIG_HOME:-$HOME/.config}/agents/knowledge` holds `key=value` lines run in POSIX sh: `vault` prints the vault directory, `clones` is the clones directory, `ticket` prints a ticket with comments given `$KEY`. Ask for and save missing keys.

1. Vault: `V="$(sh -c "$vault")"`, then follow `$V/AGENTS.md`. Find raw notes via the wiki index and decisions page and cite them, not the wiki; unbacked wiki claims are Gaps. Then `grep -rilF` raw notes per term, following `[[links]]` one level. If unmounted, note it under Gaps and continue.
2. Code questions: in the matching clone, trace the lines on `origin/<trunk>` to their PR, reviews and ticket (`KEY=<KEY> sh -c "$ticket"`), adding their keys to the terms.
3. Slack, then Notion: read full threads and pages; unauthenticated Notion is a Gap.
4. Tag each point by date as Decided (outcome or merged PR), Proposed, Discussed, or Superseded (by what). The latest decided point wins; flag unresolved conflicts.
5. Report `• Short Title: one or two sentences. (Status, date, source)`, answer first, ending with `• Gaps:`; or start with `No Record Found:` and the sources and terms tried.
6. Offer in one line to save new findings, and wait for yes. Existing raw note: exact diff, apply only what's approved. New note: the folder's `Template.md` and the schema's naming and frontmatter, first person and plain. Then run the schema's ingest if defined (the yes covers it; raw bodies stay untouched) and report the wiki pages, `index.md` and `log.md` entries changed.
