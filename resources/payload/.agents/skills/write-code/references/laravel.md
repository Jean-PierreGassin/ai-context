# Laravel

Native route and config formatting beats `php.md` layout.

- An Action injects at most two Actions. Reusable work such as recording an event is an Action in its domain's `Actions` folder, never a service.
- One-line declarative routes (`Route::post('/invoices', StoreInvoiceController::class);`).
- `$request->input()`, not `Request::get()`. Validation rules as arrays, one rule per line. User-facing text in language files.
- One `DB::transaction(...)` in the layer orchestrating the whole operation.
- Assign persisted attributes one by one; never pass `$request->validated()` or similar to `create()` or `fill()`.
- Chunk with `chunkById()`. One-model query subsets go in scopes.
- `JsonResource` with `whenLoaded`, `whenNotNull`, and `when`. `data_get()` for nested access, `partition()` to split collections.
- Constructor injection over `resolve()`, `app()`, or facades.
- Create framework files, migrations included, with `php artisan make:`.
- Bind a package contract to its default implementation in a service provider.
