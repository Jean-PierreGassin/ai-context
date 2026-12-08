Panels: **User Story** (note), **Background** (info), **Acceptance Criteria** (success). Title `[Area] - [Capability]`, plain hyphen, no PR numbers.

- `As a [role], I would like [capability], so that [benefit]`, from the end user's view even for backend work.
- Background: why, shaping decisions, dependencies.
- Criteria verifiable without code, with edge cases and non-goals; implementation goes in [task](task.md) tickets linked as "Implemented by", with blocked-by between them.
- Inherit the parent's labels; set story points on creation.
- Split into thin vertical slices, one story per distinct user value. Replacements and contract migrations follow the change stack (extract, abstract, add behaviour, integrate, remove), each task naming its step.
