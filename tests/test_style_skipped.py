from test_style import StyleCase

FOUND = "skipped or focused test"


class SkippedTestsTest(StyleCase):
    def test_a_test_that_is_skipped_or_focused_is_flagged(self) -> None:
        for path, line in (
            ("tests/Feature/PostTest.php", "})->skip();"),
            ("tests/Feature/PostTest.php", "})->only();"),
            ("tests/Feature/PostTest.php", "it('sends mail')->todo();"),
            ("tests/Feature/PostTest.php", "$this->markTestSkipped('later');"),
            ("src/post.test.ts", "it.skip('sends mail', () => {})"),
            ("src/post.spec.js", "describe.only('mail', () => {})"),
            ("src/post.test.ts", "xit('sends mail', () => {})"),
            ("tests/test_post.py", "@pytest.mark.skip(reason='later')"),
            ("tests/test_post.py", "@unittest.skip('later')"),
        ):
            text = f"<?php\n\n{line}\n" if path.endswith(".php") else f"\n\n{line}\n"

            with self.subTest(line):
                self.check((path, text, f"3 {FOUND}"))

    def test_code_that_only_looks_like_a_skipped_test_passes(self) -> None:
        for path, line in (
            ("tests/Feature/PostTest.php", "$posts->skip(2);"),
            ("tests/Feature/PostTest.php", "$request->only('name');"),
            ("app/Posts.php", "})->only(['name']);"),
            ("src/post.test.ts", "await form.submit()"),
            ("src/post.test.ts", "expect(page.fit()).toBe(true)"),
            ("src/post.ts", "test.only()"),
            ("tests/test_post.py", "@unittest.skipUnless(shutil.which('bun'), 'needs bun')"),
            ("tests/test_post.py", "@pytest.mark.skipif(sys.platform == 'win32', reason='no fork')"),
        ):
            text = f"<?php\n\n{line}\n" if path.endswith(".php") else f"\n\n{line}\n"

            with self.subTest(line):
                self.assertNotIn(FOUND, str(self.found(path, text)))
