// Print the Codex launch the original benchmark uses for a provider route, using
// upstream's own makeAdapter() (scripts/prepare-benchmark.mjs), so the Harbor side
// can reuse the exact config.toml and the two launches can be compared.
//
// Usage (cwd = pinned upstream checkout, so `--import tsx` and imports resolve):
//   node --import tsx <this file> <upstream-checkout> <provider.json> <model> <thinking> [config-out]
//
// No key is needed or read: a placeholder satisfies upstream's presence check.
import path from "node:path";
import { pathToFileURL } from "node:url";
import { readFile, writeFile } from "node:fs/promises";

const [root, providerFile, model, thinking, configOut] = process.argv.slice(2);
if (!root || !providerFile || !model || !thinking)
  throw Error("Usage: render_upstream_codex.mjs <upstream> <provider.json> <model> <thinking> [config-out]");

const { makeAdapter } = await import(
  pathToFileURL(path.resolve(root, "scripts/prepare-benchmark.mjs")).href
);
const provider = JSON.parse(await readFile(providerFile, "utf8"));
const adapter = makeAdapter({
  harness: "codex-cli-default",
  model,
  thinking,
  provider,
  env: { [provider.apiKeyEnv]: "placeholder-not-a-key" },
});
const config = adapter.stateFiles["codex/config.toml"];
if (configOut) await writeFile(configOut, config);
process.stdout.write(
  JSON.stringify(
    {
      args: adapter.args,
      transport: adapter.transport,
      codexHome: adapter.env.CODEX_HOME,
      configToml: config,
    },
    null,
    2,
  ) + "\n",
);
