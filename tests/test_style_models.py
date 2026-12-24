import test_style

MODEL = "<?php\n\ndeclare(strict_types=1);\n\nclass Post extends {parent}\n{{\n{body}\n}}\n"
FOUND = "method on a model"


class ModelMethodsTest(test_style.StyleCase):
    def on_model(self, body: str, parent: str = "Model") -> str:
        return MODEL.format(parent=parent, body=body)

    def test_a_new_method_that_is_no_scope_or_relationship_is_flagged(self) -> None:
        for body, expected in (
            ("    public function ship(): void\n    {\n        $this->save();\n    }", f"7 {FOUND}"),
            ("    private function payload(array $a): array\n    {\n        return $a;\n    }", f"7 {FOUND}"),
            ("    public function isOpen(): bool\n    {\n        return $this->open;\n    }", f"7 {FOUND}"),
            (
                "    public static function load(\n        int $a,\n    ): Post {\n        return $a;\n    }",
                f"7 {FOUND}",
            ),
            ("    public function price(): string\n    {\n        return $this->price;\n    }", None),
            ("    public function price(int $a): string\n    {\n        return $this->price;\n    }", f"7 {FOUND}"),
            ("    public function tickets(): HasMany\n    {\n        return $this->tickets;\n    }", None),
            ("    public function tickets()\n    {\n        return $this->hasMany(Ticket::class);\n    }", None),
            ("    protected function scopeOpen($query)\n    {\n        return $query;\n    }", None),
            (
                "    protected function open(Builder $query): Builder\n    {\n        return $query;\n    }",
                f"7 {FOUND}",
            ),
            ("    public function newInvoice(): Invoice\n    {\n        return $this->invoice;\n    }", f"7 {FOUND}"),
            ("    public function registerSale(): void\n    {\n        $this->save();\n    }", f"7 {FOUND}"),
            ("    public function seats(): HashedSeats\n    {\n        return $this->seats;\n    }", f"7 {FOUND}"),
            (
                "    public function sell(): void\n    {\n        $this->hasOne(Sale::class)->create();\n    }",
                f"7 {FOUND}",
            ),
            ("    public static function label(): string\n    {\n        return 'a';\n    }", None),
            ("    #[Scope]\n    protected function open($query): void\n    {\n        $query->a();\n    }", None),
            (
                "    #[\\Override]\n    #[Pure]\n    public function save(): bool\n    {\n        return true;\n    }",
                None,
            ),
            ("    protected function casts(): array\n    {\n        return [];\n    }", None),
            ("    public function newCollection(array $a = []): Posts\n    {\n        return $a;\n    }", None),
        ):
            self.check(("app/Post.php", self.on_model(body), expected))

        ship = "    public function ship(): void\n    {\n        $this->save();\n    }"
        self.check(("app/Post.php", self.on_model(ship, "Collection"), None))

    def test_a_method_the_model_already_had_may_change(self) -> None:
        body = "    public function ship({}): void\n    {{\n        $this->save();\n    }}"
        self.ship({"app/Post.php": self.on_model(body.format(""))})
        changed = body.format("int $a")
        self.check(("app/Post.php", self.on_model(changed), None))
        found = self.found("app/Post.php", self.on_model(changed + "\n\n" + changed.replace("ship", "send")))
        self.assertEqual(["12"], [finding.split()[0] for finding in found])
