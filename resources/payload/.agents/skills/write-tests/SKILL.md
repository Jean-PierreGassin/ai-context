---
name: write-tests
description: Write, edit, or assess tests, specs, and coverage. Use when adding or changing tests or specs, or deciding what needs coverage.
---

Read the matching `references/php.md`, `references/typescript.md` or `references/go.md`, and match the nearest existing test. Add no test kind (evals, model-judged suites) the project doesn't already run.

- Cover what the change adds (success, alternatives, boundaries, failures once each), not framework internals, trivial getters or untouched code.
- Each new test must fail without the change; a test that defines the end state comes first.
- Mock only real boundaries: real value objects, and the subject resolved from the container with mocked collaborators.
- Anchor frozen clocks to the present, not a hardcoded date.
- Keep failing tests visible and say what blocks them.
