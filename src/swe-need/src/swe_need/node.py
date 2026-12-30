"""Node suite launchers and workspace-specific timeout retries."""

import json
import posixpath
import re
import shlex
from pathlib import PurePosixPath

# Autopilot needs its own TypeScript compiler and workspace source resolution.
_AUTOPILOT = """import {registerHooks, createRequire} from "node:module"
import {existsSync, readFileSync} from "node:fs"
import {fileURLToPath} from "node:url"
const ts = createRequire('/src/package.json')('typescript')
const config = JSON.parse(readFileSync('/src/tsconfig.json','utf8'))
const opts = ts.convertCompilerOptionsFromJson(config.compilerOptions, '/src').options
registerHooks({
  resolve(spec, ctx, next) {
    if (spec.startsWith('.') && spec.endsWith('.js') && ctx.parentURL) {
      for (const ext of ['.ts','.tsx']) {
        const url = new URL(spec.slice(0,-3)+ext, ctx.parentURL)
        if (existsSync(url)) return {url:url.href, shortCircuit:true}
      }
    }
    return next(spec,ctx)
  },
  load(url, ctx, next) {
    if (url.startsWith('file:///src/') && !url.includes('/node_modules/') &&
        (url.endsWith('.ts') || url.endsWith('.tsx'))) {
      const fileName = fileURLToPath(url)
      const result = ts.transpileModule(readFileSync(fileName,'utf8'), {fileName,compilerOptions:opts})
      return {source:result.outputText, format:'module', shortCircuit:true}
    }
    return next(url,ctx)
  }
})
"""

# Optique's core exports refer to source files before dist has been built.
_OPTIQUE = r"""import { registerHooks } from 'node:module'
import { readFileSync } from 'node:fs'
const root = '/src/packages/core/'
const map = JSON.parse(readFileSync(root + 'deno.json')).exports
registerHooks({resolve(spec, ctx, next) {
    const path = map[spec.replace(/^@optique\/core(?=\/|$)/, '.')]
    if (path && spec.startsWith('@optique/core')) return { url: new URL(path,'file://'+root).href, shortCircuit: true }
    return next(spec, ctx)
}})
"""

_JSONL = (
    "--test-concurrency=1 --test-reporter=/opt/pg/nodetest_reporter.mjs "
    "--test-reporter-destination=/out/report.jsonl"
)
_JUNIT = "--test-reporter=junit --test-reporter-destination=/out/report.xml"


def workspace_splits(tag: str, profile: dict, tests: list[str], overlay: dict) -> list[str] | None:
    """Override only retries whose upstream selectors break under the package cwd."""
    if tag not in {"optique1015w", "arktype1011w", "arktype816w"}:
        return None
    cwd = PurePosixPath(profile["workdir"]).relative_to("/src")
    flags = []
    if tag == "optique1015w":
        # Every test has a second, one-import wrapper. The full suite runs those wrappers.
        paths = [path for path in tests if str(cwd / path) in overlay]
        wrappers = {str(cwd / path) for path in paths}
        if len(paths) * 2 != len(tests) or set(paths) | wrappers != set(tests):
            raise ValueError("Expected one Optique wrapper per test")
    else:
        # A Mocha config's spec glob is additive. Retain the loaders without that glob.
        config = json.loads(overlay[str(cwd / ".mocharc.json")])
        flags = ["--no-config"]
        for key in ("node-option", "extension"):
            for value in config.get(key, []):
                flags.extend([f"--{key}", value])
        paths = [posixpath.relpath(path, cwd) for path in tests]
    return [profile["test"].replace("$PG_SEL", shlex.join([*flags, path])) for path in paths]


def reconstruct(tag: str, files: list[str]) -> tuple[str, str, str]:
    """Return the native workdir, shell command and report parser for a suite or retry."""
    tests = sorted(f for f in files if re.search(r"\.(test|spec)\.[cm]?[tj]sx?$", f))
    if not tests:
        raise ValueError(f"No Node test files for {tag}")
    for path in tests:
        if path.startswith(("/", "-")) or {"..", ".git"}.intersection(PurePosixPath(path).parts):
            raise ValueError(f"Invalid Node test path: {path!r}")

    if tag == "autopilot1314w":
        command = (
            f"printf %s {shlex.quote(_AUTOPILOT)} > /tmp/loader.mjs && "
            "node --import /tmp/loader.mjs --test --import ./scripts/test-setup.mjs "
            "--test-timeout=120000 --test-force-exit"
        )
        reporter, parser = _JSONL, "node_jsonl"
    elif tag == "reactx111078w":
        command = "node --import tsx --test --test-timeout=60000"
        reporter, parser = _JSONL, "node_jsonl"
    elif tag == "optique135w":
        command = (
            f"printf %s {shlex.quote(_OPTIQUE)} > /tmp/resolve.mjs && "
            "node --experimental-transform-types --import /tmp/resolve.mjs --test"
        )
        reporter, parser = _JUNIT, "nextest_junit"
    elif tag == "nodecoreuti1235w":
        command = "node --test"
        reporter, parser = _JUNIT, "nextest_junit"
    elif tag == "peggy167w":
        # The native command intermittently produces no JSON report under
        # amd64 emulation. Run the pinned suite directly in one process.
        command = "node --jitless ./node_modules/jest/bin/jest.js --runInBand"
        reporter, parser = "--json --outputFile=/out/report.json", "jest_json"
    else:
        raise ValueError(f"No Node recovery for {tag}")

    return "/src", f"{command} {reporter} {shlex.join(tests)}", parser
