---
name: write-tests
description: Write, edit or assess tests. Use when adding or changing tests, or deciding what needs coverage.
---

- Match the nearest existing test. Add no kind of test the project doesn't already run.
- Cover what the change adds, once each: success, alternatives, boundaries, failures. Skip framework internals, trivial getters and untouched code.
- Every new test must fail without the change, except one that pins existing behaviour before a refactor: `python3 ~/.agents/tools/prove_tests.py <test command>`.
- Mock only real boundaries, with a fake that records what happened. Use real value objects. Resolve the subject from the container if there is one.
- Cases that differ only by input and outcome share one test: a data provider with descriptive keys, `it.each`, or named table rows.
- Name a test as one short clause: the behaviour, then `when` and the state.
- Assert the specific error class.
- Anchor frozen clocks to the present. Use fake timers or a real synchronization point, never a sleep.
- Fix environment problems instead of skipping. Keep a failing test visible and say what blocks it.
- Go: print `got` before `want`, and prefer black-box `package_test`.
