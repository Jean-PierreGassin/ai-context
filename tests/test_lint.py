import json

from support import ToolTest


class LintTest(ToolTest):
    def fake_ruff(self, findings: list[tuple[str, int, int, str]], sorted_imports: str = "") -> None:
        output = [
            {"filename": str(self.repo / path), "location": {"row": row}, "end_location": {"row": end}, "code": code}
            | {"message": "Do not use", "fix": {"edits": [{"content": sorted_imports, "location": {"row": row}}]}}
            for path, row, end, code in findings
        ]

        for each in output:
            each["fix"]["edits"][0]["end_location"] = {"row": each["end_location"]["row"] + 1, "column": 1}

        self.program("ruff", f"echo \"$@\" > {self.folder}/ruff-args.txt\nprintf '%s' '{json.dumps(output)}'\nexit 1")

    def ruff_arguments(self) -> str:
        return (self.folder / "ruff-args.txt").read_text()

    def test_the_project_ruff_config_wins_over_the_layer(self) -> None:
        self.write({"ruff.toml": 'line-length = 100\n[lint]\nselect = ["PLR0911"]\nignore = ["B905", "C"]\n'})
        self.fake_ruff([])
        self.assertEqual(0, self.tool("lint", "ruff", "a.py").returncode)
        arguments = self.ruff_arguments()
        self.assertIn("--force-exclude", arguments)
        self.assertIn("--extend-select E,F,I,UP,B,SIM,FBT,RET,ARG,RUF,PL,PTH,PIE,PERF,N,ERA ", arguments)
        self.assertIn("--extend-ignore B905,E501,PLR0913,PLR0915,PLR2004,SIM108 a.py", arguments)

        (self.repo / "ruff.toml").unlink()
        self.write({"pyproject.toml": "[tool.ruff]\nrequired-version = '==0.5.0'\n"})
        self.program("ruff", "echo 'ruff failed\n  Cause: Required version `==0.5.0` does not match' >&2\nexit 2")
        self.write({".venv/bin/ruff": f"#!/bin/sh\necho \"$@\" > {self.folder}/ruff-args.txt\necho '[]'\n"})
        (self.repo / ".venv/bin/ruff").chmod(0o755)
        self.tool("lint", "ruff", "a.py")
        self.assertTrue(self.ruff_arguments().strip().endswith("--line-length 120 a.py"))
        (self.repo / ".venv/bin/ruff").unlink()
        done = self.tool("lint", "ruff", "a.py")
        self.assertEqual(1, done.returncode)
        self.assertIn("lint: Required version `==0.5.0` does not match; install", done.stderr)

    def test_a_nested_config_and_the_one_it_extends_win(self) -> None:
        base = 'line-length = 90\n[lint]\nignore = ["FBT"]\n'
        self.write({"base.toml": base, "app/ruff.toml": 'extend = "../base.toml"\n[lint]\nignore = ["ARG"]\n'})
        self.write({"pyproject.toml": "[project]\nname = 'thing'\n"})
        self.fake_ruff([])
        self.tool("lint", "ruff", "app/a.py")
        arguments = self.ruff_arguments()
        self.assertIn(
            "--extend-select E,F,I,UP,B,SIM,RET,RUF,PL,PTH,C4,PIE,PERF,N,ERA --extend-ignore E501,", arguments
        )
        self.assertNotIn("--line-length", arguments)

    def test_ignores_and_selects_match_ruff_prefixes(self) -> None:
        self.write({"base.toml": '[lint]\nselect = ["PL"]\n'})
        self.write(
            {
                "ruff.toml": 'extend = "~/base.toml"\n[lint]\nselect = ["E", "B006", "PLR0913"]\nignore = ["F", "B", "PLR"]\n'
            }
        )
        self.write({"base.toml": 'line-length = 90\n[lint]\nselect = ["PL"]\n'}, self.home)
        self.fake_ruff([])
        self.tool("lint", "ruff", "a.py")
        arguments = self.ruff_arguments()
        selected = "E,I,UP,SIM,FBT,RET,ARG,RUF,PL,PTH,C4,PIE,PERF,N,ERA,PLR0913"
        self.assertIn(f"--extend-select {selected} --extend-ignore PLR,PLR0911,PLR0915,PLR2004,SIM108 a.py", arguments)
        self.assertNotIn(",B,", arguments)

    def test_only_findings_on_added_lines_and_syntax_errors_are_reported(self) -> None:
        self.commit({"a.py": "x = 1\ny = 2\n"})
        self.write({"a.py": "x = 1\ny = 3\n", "new.py": "z = 1\n"})
        self.fake_ruff(
            [
                ("a.py", 1, 1, "B006"),
                ("a.py", 2, 2, "B006"),
                ("a.py", 1, 2, "I001"),
                ("a.py", 1, 2, "RET503"),
                ("a.py", 1, 1, "invalid-syntax"),
                ("new.py", 1, 1, "B006"),
            ],
            "x = 1\ny = 3\n",
        )
        done = self.tool("lint", "ruff", "a.py", "new.py")
        self.assertEqual(1, done.returncode)
        self.assertEqual(
            [
                "a.py:2: B006 Do not use",
                "a.py:1: I001 Do not use",
                "a.py:1: invalid-syntax Do not use",
                "new.py:1: B006 Do not use",
            ],
            done.stdout.splitlines(),
        )

        self.fake_ruff([("a.py", 1, 1, "B006")])
        self.assertEqual(0, self.tool("lint", "ruff", "a.py").returncode)

    def test_an_unsorted_import_block_is_reported_only_when_the_added_lines_can_fix_it(self) -> None:
        self.commit({"a.py": "x = 1\ny = 2\n"})
        self.write({"a.py": "x = 1\ny = 3\n"})
        self.fake_ruff([("a.py", 1, 2, "I001")], "x = 1\n\ny = 3\n")
        self.assertEqual(1, self.tool("lint", "ruff", "a.py").returncode)

        self.commit({"d.py": "import os\nimport requests\n"})
        self.write({"d.py": "import os\nimport requests\nimport zlib\n"})
        self.fake_ruff([("d.py", 1, 3, "I001")], "import os\n\nimport requests\nimport zlib\n")
        self.assertEqual(0, self.tool("lint", "ruff", "d.py").returncode)

        self.commit({"g.py": "import os\nimport requests\n"})
        self.write({"g.py": "import os\nimport requests\n\n\nx = 1\n"})
        self.fake_ruff([("g.py", 1, 4, "I001")], "import os\n\nimport requests\n\n")
        self.assertEqual(0, self.tool("lint", "ruff", "g.py").returncode)

        self.commit({"h.py": "from a import (\n    b,\n)\nimport requests\n"})
        self.write({"h.py": "from a import (\n    b,\n)\nimport requests\nimport yaml\nf(\n    1,\n)\n"})
        self.fake_ruff([("h.py", 1, 5, "I001")], "from a import (\n    b,\n)\n\nimport requests\nimport yaml\n")
        self.assertEqual(0, self.tool("lint", "ruff", "h.py").returncode)

        self.commit({"s.py": "import os\nimport sys\n"})
        self.write({"s.py": "import os\nimport sys\nimport json\n"})
        self.fake_ruff([("s.py", 1, 3, "I001")], "import json\nimport os\nimport sys\n")
        self.assertEqual(1, self.tool("lint", "ruff", "s.py").returncode)

        self.write({"m.py": "from os.path import join, exists\n"})
        self.fake_ruff([("m.py", 1, 1, "I001")], "from os.path import exists, join\n")
        self.assertEqual(1, self.tool("lint", "ruff", "m.py").returncode)

        self.commit({"b.py": "import sys\nimport os\n"})
        self.write({"b.py": "import sys\nimport os\nimport abc\n"})
        self.fake_ruff([("b.py", 1, 3, "I001")], "import abc\nimport os\nimport sys\n")
        self.assertEqual(0, self.tool("lint", "ruff", "b.py").returncode)

        self.commit({"c.py": "import os\n"})
        self.write({"c.py": "import os\nimport requests\n"})
        self.fake_ruff([("c.py", 1, 2, "I001")], "import os\n\nimport requests\n")
        self.assertEqual(1, self.tool("lint", "ruff", "c.py").returncode)

        self.commit({"e.py": "import os\n", "f.py": "import os\ndef f():\n    pass\n"})
        self.write({"e.py": "import os\ndef f():\n    pass\n", "f.py": "import os\ndef f():\n    pass\nx = 1\n"})
        self.fake_ruff([("e.py", 1, 1, "I001"), ("f.py", 1, 1, "I001")], "import os\n\n\n")
        self.assertEqual(["e.py:1: I001 Do not use"], self.tool("lint", "ruff", "e.py", "f.py").stdout.splitlines())

    def test_without_ruff_the_commit_is_refused(self) -> None:
        done = self.tool("lint", "ruff", "a.py")
        self.assertEqual(1, done.returncode)
        self.assertIn("ruff is not installed here", done.stderr)

    def test_a_broken_project_config_fails_with_ruff_message(self) -> None:
        self.program("ruff", "echo 'unknown rule selector' >&2\nexit 2")
        done = self.tool("lint", "ruff", "a.py")
        self.assertEqual((2, "unknown rule selector\n"), (done.returncode, done.stderr))
        self.assertIn("usage: lint.py ruff <files>", self.tool("lint", "ruff").stderr)

    def test_orb_setup_installs_ruff_once_when_a_repository_has_python(self) -> None:
        self.program("composer", "true")
        self.program("sudo", "true")
        self.program(
            "uv",
            f'echo "$@" >> {self.folder}/uv.txt; printf "#!/bin/sh\\n" > {self.programs}/ruff; chmod +x {self.programs}/ruff',
        )
        self.tool("orb")
        self.assertFalse((self.folder / "uv.txt").exists())
        self.write({"a.py": ""}, self.home / "workspace/repos/tools")
        self.git("init", "-q", str(self.home / "workspace/repos/tools"))
        self.tool("orb")
        self.tool("orb")
        self.assertEqual(["tool install -q ruff"], (self.folder / "uv.txt").read_text().splitlines())
        commit_lines = (self.settings / "commit").read_text().splitlines()
        self.assertIn("lint * *.py python3 ~/.agents/tools/lint.py ruff $FILES", commit_lines)
