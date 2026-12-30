"""Offline regressions for the pinned Node test commands."""

import json
import shlex
import unittest

from swe_need.node import reconstruct, workspace_splits

# Each exception must still write the report consumed by the pinned parser.
_REPORTS = {
    "autopilot1314w": ("node_jsonl", "/out/report.jsonl", "./scripts/test-setup.mjs"),
    "nodecoreuti1235w": ("nextest_junit", "/out/report.xml", "--test-reporter=junit"),
    "optique135w": ("nextest_junit", "/out/report.xml", "/tmp/resolve.mjs"),
    "reactx111078w": ("node_jsonl", "/out/report.jsonl", "tsx"),
}


class NodeCommandTests(unittest.TestCase):
    def test_optique_retries_each_wrapper_once(self):
        profile = {"workdir": "/src/pkg", "test": "node --test $PG_SEL"}
        tests = ["pkg/a.test.ts", "pkg/b.test.ts"]
        files = tests + ["pkg/" + name for name in tests]
        overlay = dict.fromkeys(files, "")
        split = workspace_splits("optique1015w", profile, files, overlay)
        self.assertEqual(split, ["node --test " + path for path in tests])
        with self.assertRaises(ValueError):
            workspace_splits("optique1015w", profile, files[:-1], overlay)

    def test_mocha_retries_one_file_with_the_pinned_loader(self):
        profile = {"workdir": "/src/dev/pkg", "test": "mocha --reporter json $PG_SEL"}
        for tag, path, selector, options, flags in [
            (
                "arktype1011w",
                "tests/a b.test.ts",
                "../../tests/a b.test.ts",
                {"node-option": ["import=tsx"]},
                ["--node-option", "import=tsx"],
            ),
            (
                "arktype816w",
                "dev/pkg/test/a.test.ts",
                "test/a.test.ts",
                {
                    "node-option": ["loader=ts-node/esm", "no-warnings=ExperimentalWarning"],
                    "extension": ["ts"],
                },
                [
                    "--node-option",
                    "loader=ts-node/esm",
                    "--node-option",
                    "no-warnings=ExperimentalWarning",
                    "--extension",
                    "ts",
                ],
            ),
        ]:
            with self.subTest(tag=tag):
                config = json.dumps({"spec": ["**/*.test.ts"], **options})
                overlay = {"dev/pkg/.mocharc.json": config, path: ""}
                [cmd] = workspace_splits(tag, profile, [path], overlay)
                self.assertEqual(
                    shlex.split(cmd), ["mocha", "--reporter", "json", "--no-config", *flags, selector]
                )
                self.assertEqual(overlay["dev/pkg/.mocharc.json"], config)

    def test_other_tasks_use_the_native_split_logic(self):
        self.assertIsNone(workspace_splits("optique135w", {}, [], {}))

    def test_peggy_uses_local_jest_and_keeps_native_report(self):
        suite = "test/example.spec.js"
        wd, command, parser = reconstruct("peggy167w", [suite, "helper.js"])
        self.assertEqual((wd, parser), ("/src", "jest_json"))
        self.assertEqual(
            shlex.split(command),
            [
                "node",
                "--jitless",
                "./node_modules/jest/bin/jest.js",
                "--runInBand",
                "--json",
                "--outputFile=/out/report.json",
                suite,
            ],
        )

    def test_node_commands_select_only_the_requested_tests(self):
        tests = ["a.spec.ts", "dir/one 'quoted' case; two.test.mts"]
        for tag, (parser, report, option) in _REPORTS.items():
            with self.subTest(tag=tag):
                wd, command, actual = reconstruct(tag, [tests[1], "helper.ts", tests[0], "fixture.json"])
                args = shlex.split(command)
                self.assertEqual((wd, actual), ("/src", parser))
                self.assertIn(option, args)
                self.assertIn(f"--test-reporter-destination={report}", args)
                self.assertEqual(args[-2:], tests)
                self.assertNotIn("helper.ts", args)
                self.assertNotIn("fixture.json", args)

    def test_unknown_tag_or_invalid_input(self):
        with self.assertRaises(ValueError):
            reconstruct("other", ["test/example.test.ts"])
        for path in ("helper.ts", "/tmp/a.test.js", "../a.test.js", "--flag.test.js"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                reconstruct("nodecoreuti1235w", [path])
