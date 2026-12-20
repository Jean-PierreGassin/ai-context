from test_style import StyleCase

BOOLEAN = "boolean name without is/has/can/should/was/will"


class NamesTest(StyleCase):
    def test_boolean_names_ask_a_question(self) -> None:
        self.check(
            ("a.rs", "fn a(force: bool) {}\n", f"1 {BOOLEAN}"),
            ("a.rs", "fn a(is_forced: bool, has_tiles: bool) {}\n", None),
            ("a.py", "def a(*, quiet: bool = False):\n    pass\n", f"1 {BOOLEAN}"),
            ("a.ts", "type A = { notify?: boolean; isShut: boolean; disabled: boolean };\n", f"1 {BOOLEAN}"),
            ("a.swift", "let canSend: Bool = true\nvar dirty: Bool = false\nvar retry: Bool = false\n", f"3 {BOOLEAN}"),
            ("a.go", "func a(force bool) {}\n", None),
            ("a.rs", "const IS_DEBUG: bool = true;\n", None),
            ("a.rs", "const CANCELLED: bool = true;\n", f"1 {BOOLEAN}"),
            ("a.rs", "const ISLAND: bool = true;\n", f"1 {BOOLEAN}"),
            ("a.py", "def a(open: bool | None, shut: Optional[bool]) -> None:\n    pass\n", f"1 {BOOLEAN}"),
            ("a.rs", "fn a(notify: Option<bool>) {}\n", f"1 {BOOLEAN}"),
            ("a.swift", "var retry: Bool? = nil\n", f"1 {BOOLEAN}"),
            ("a.ts", "type A = { notify: boolean | null };\n", f"1 {BOOLEAN}"),
            ("a.ts", "type A = { disabledAt: boolean; _visible: boolean };\n", f"1 {BOOLEAN}"),
            ("a.rs", "fn a(is_open: Option<bool>) {}\n", None),
            ("a.py", "keep = filter(lambda tile: bool(tile), tiles)\n", None),
            ("a.swift", "var seen: [String: Bool] = [:]\nview.setHidden(hidden: Bool.random())\n", None),
        )

    def test_command_line_and_serde_fields_keep_their_outside_names(self) -> None:
        self.check(
            ("a.rs", "#[derive(Debug, Parser)]\nstruct Cli {\n    #[arg(long)]\n    force: bool,\n}\n", None),
            ("a.rs", "#[derive(\n    Deserialize,\n)]\npub enum Event {\n    Merged { merged: bool },\n}\n", None),
            (
                "a.rs",
                '#[derive(Parser)]\n#[command(about = "Run {x}; then stop")]\nstruct Cli {\n    force: bool,\n}\n',
                None,
            ),
            ("a.rs", '#[cfg_attr(feature = "serde", derive(Serialize))]\nstruct Tile {\n    open: bool,\n}\n', None),
            ("a.rs", "#[derive(Debug)]\nstruct Tile {\n    blocks: bool,\n}\n", f"3 {BOOLEAN}"),
        )
