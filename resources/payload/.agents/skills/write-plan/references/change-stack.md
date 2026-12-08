Each step: change, purpose, kind (mechanical, refactor, behavioural, contract, user-facing, cleanup), depends on, ship state, proof, reviewer focus, rollback.

- Every piece of work sits in a step that leaves the repo valid, is provable alone, and has a one-sentence review focus.
- Order by rising risk: mechanical, refactor, new boundaries, one consumer at a time, user-facing, cleanup. Guard tests land below the change they protect.
- Keep a mechanical sweep in one step, however large.
- Agree the split before branching. Every PR targets trunk; branch a dependent change from updated trunk after its prerequisite merges.
- When the plan proves wrong, fix that step and the later ones it touches, and record the decision once in `CONTEXT.md`.
- Stop after committing each step.
