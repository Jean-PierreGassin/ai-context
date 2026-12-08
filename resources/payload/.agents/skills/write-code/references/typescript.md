# TypeScript

- Multi-element values, multi-argument calls, and long signatures: one item per line, trailing commas. Short chains and destructuring stay inline.
- Order parameters: services, scalar configuration, collections. Order imports: external, aliases, relative.
- Brace every `if`. No nested or long ternaries.
- Document `@throws` on any function that can throw.
- A callback returning a multi-line object uses a block with `return`.
- Type parameters, returns, and empty or ambiguous initial values; let obvious locals infer.
- Interfaces for object shapes, aliases for unions, shared when used across files. `Pick`/`Omit`/`Partial` only for types meant to stay coupled.
- `undefined` for absence; `null` only for external contracts. Narrow instead of asserting (`as const` is fine).
- Define variants once in an `as const` map, derive the union from it, and dispatch through a `Record` keyed by that union.
- Give a feature only the role folders it uses (`types/`, `lib/`, `components/`). Expose a package's API through `package.json` exports.
