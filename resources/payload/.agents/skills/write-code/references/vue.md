# Vue

- `<script setup>` before `<template>`, ordered: imports, props, emits, constants, refs, composables, computed, handlers.
- Props through typed reactive destructuring with defaults. `ref` over `reactive`.
- `computed` for derived state a template or caller reads; a check read once is a plain function. `watch` only for external side effects.
- Order template attributes: directives, id, ref/key, static, bound, events. Self-close empty components.
- Style with utilities or design-system components on the project's spacing scale, no SFC `<style>`.
- Appearance variants are props. A component owns its internal styling; its parent owns external spacing.
- Stores only for cross-mount caching or deep prop drilling.
