---
name: session-summary
description: Write a concise, time-stamped summary of this working session into history/. Run at the end of a session.
disable-model-invocation: true
---
Write a summary of this session to `history/`.

1. Get the real timestamp with `date +%Y-%m-%d_%H%M`. Don't guess it.
2. Create `history/<timestamp>_<short-topic-slug>.md` (create `history/` if missing).
3. Use exactly this structure, max ~40 lines, plain markdown, no fluff:

   # <Short title>
   Date: <YYYY-MM-DD HH:MM> · Branch: <git branch> · Last commit: <short hash + message>

   ## Goal
   Two or sentences.

   ## Done
   - Concrete changes, with file paths.

   ## Decisions
   - Decision and the reason for it (so it isn't re-debated).

   ## State
   - Uncommitted changes (`git status --short`), failing or untested things, known issues.

   ## Next
   - Concrete next steps, most important first.

4. Only record what actually happened in this session. Don't paste data contents or secrets.
5. Tell me the file path when done.