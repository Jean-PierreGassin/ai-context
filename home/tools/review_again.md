This change was reviewed before, and the author answered with fixes. Don't review it all again.

1. Check each earlier finding and say in `earlier`, by its number, whether it is `fixed`, `open`, or was `wrong`. One without an answer counts as open. Don't repeat them in `findings`.
2. Read only what changed since that review. Report a new finding only when those lines cause it and it is `important`.
3. An entry in `run.txt` from an older commit of this branch still counts, unless `git diff <that commit>..HEAD` touches what it shows. Then, without a newer entry that shows it, report one `confirmed` and `important` finding, even if the code looks right.
4. If the goal changed since, report it when the change of the goal is not in the user's own words and makes the work look finished.
5. Judge every removed recipe line and kept style finding listed above.
