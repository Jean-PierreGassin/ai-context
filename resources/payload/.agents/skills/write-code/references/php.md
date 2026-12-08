# PHP

Project standards, then PER, then the project formatter.

- One use case per Action: a purpose-named input DTO in, `ActionResult` out when it reports success or failure. DTOs replace keyed-array input, never wrap a natural return value. No repositories by default.
- `declare(strict_types=1);` in new files.
- Name boolean arguments and arguments sharing a type.
- A multi-argument call with a named argument puts every argument on its own line. Short calls stay on one line.
- Keep a chain's receiver and first link on one line and each later link, property links included, on its own line. Hoist chains out of conditions.
- Hoist any call or `new` nested in an argument list into a variable (a sole simple `new Foo($x)` may stay).
- Name checks instead of wrapping `||` conditions; plain comparisons stay in the `if`.
- No custom global helpers, no `final`, no ternaries (`?:` included; use `??`, `match`, or guards).
- Interpolate strings (`"Invoice $number"`). Pass strict arguments (`in_array(..., strict: true)`).
- Collect in a loop and `array_merge(...$pieces)` once after it.
- Rethrow a narrow domain exception with the caught narrow one as `previous`. Use `JSON_THROW_ON_ERROR`.
- DTOs, collections, and services get their own namespaces.
