from test_style import StyleCase

COMMENT = "comment or docblock prose"
CRATE = '[package]\nname = "tiles"\n'
DOC = "/// Tiles a map.\npub fn tile() {}\n"


class DocCommentsTest(StyleCase):
    def test_doc_comments_pass_only_in_published_rust_libraries(self) -> None:
        self.ship({"Cargo.toml": CRATE, "src/lib.rs": "\n"})
        self.check(
            ("src/map.rs", DOC, None),
            ("src/map.rs", "pub fn tile() {\n    // why\n}\n", f"2 {COMMENT}"),
            ("src/main.rs", DOC, f"1 {COMMENT}"),
            ("src/map.rs", "pub fn tile() {\n    /// why\n    go();\n}\n", f"2 {COMMENT}"),
            ("src/map.rs", "//// banner\npub fn tile() {}\n", f"1 {COMMENT}"),
            ("src/map.rs", "pub fn tile<T>(t: T)\nwhere\n    T: Clone,\n{\n    /// why\n}\n", f"5 {COMMENT}"),
            ("src/map.rs", "pub struct Tile {\n    /// Its width.\n    pub width: u8,\n}\n", None),
            ("src/map.rs", "pub fn it() -> impl Iterator<Item = u8> {\n    /// why\n    go()\n}\n", f"2 {COMMENT}"),
            (
                "src/map.rs",
                "impl<T> Map<T>\nwhere\n    T: Clone,\n{\n    /// Tiles it.\n    pub fn tile() {}\n}\n",
                None,
            ),
            ("src/map.rs", "pub enum Event {\n    Click {\n        /// Across.\n        x: i32,\n    },\n}\n", None),
            ("src/map.rs", 'extern "C" {\n    /// Frees it.\n    fn free();\n}\n', None),
            ("src/map.rs", "pub fn rgba() -> [u8; 4] {\n    /// why\n    [0; 4]\n}\n", f"2 {COMMENT}"),
            ("src/map.rs", "pub fn pair() -> [[u8; 4]; 2] {\n    /// why\n    [[0; 4]; 2]\n}\n", f"2 {COMMENT}"),
            (
                "src/map.rs",
                "impl From<fn() -> u8> for Tile {\n    /// Makes one.\n    fn from(f: fn() -> u8) {}\n}\n",
                None,
            ),
        )
        self.ship({"Cargo.toml": CRATE + "{% if lib %}\n"})
        self.check(("src/map.rs", DOC, f"1 {COMMENT}"))
        self.ship({"Cargo.toml": CRATE + "publish = false\n"})
        self.check(("src/map.rs", DOC, f"1 {COMMENT}"))

    def test_a_crate_inherits_publish_from_its_workspace(self) -> None:
        workspace = '[workspace]\nmembers = ["crates/*"]\n\n[workspace.package]\npublish = false\n'
        self.ship(
            {
                "Cargo.toml": workspace,
                "crates/tiles/Cargo.toml": '[package]\nname = "tiles"\npublish.workspace = true\n',
                "crates/tiles/src/lib.rs": "\n",
            }
        )
        self.check(("crates/tiles/src/map.rs", DOC, f"1 {COMMENT}"))

    def test_doc_comments_pass_only_in_published_go_packages(self) -> None:
        source = "package tiles\n\n// Tile tiles a map.\nfunc Tile() {}\n"
        self.ship({"go.mod": "module github.com/me/tiles\n"})
        self.check(
            ("tiles/tile.go", source, None),
            ("tiles/tile.go", source + "\nconst stub = `\npackage main\n`\n", None),
            ("internal/tiles/tile.go", source, f"3 {COMMENT}"),
            ("tiles/tile.go", "package tiles\n\nfunc Tile() {\n\t// why\n}\n", f"4 {COMMENT}"),
        )
        self.ship({"go.mod": "module me/tiles\n"})
        self.check(("tiles/tile.go", source, f"3 {COMMENT}"))
