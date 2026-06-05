import {readFile} from "node:fs/promises";
import {resolve} from "node:path";
import {build} from "esbuild";
import {mkdir, rm} from "node:fs/promises";
import {join} from "node:path";
import {pathToFileURL} from "node:url";

const root = process.cwd();
const tempDir = join(root, "out", ".registry-contract-check");
const bundlePath = join(tempDir, "contractExport.mjs");
const outputPath = resolve(
  root,
  "..",
  "src",
  "obify",
  "renderers",
  "remotion",
  "visual_registry_contract.json",
);

await mkdir(tempDir, {recursive: true});
await build({
  entryPoints: [join(root, "src", "registry", "contractExport.ts")],
  outfile: bundlePath,
  bundle: true,
  platform: "node",
  format: "esm",
  target: "node18",
  treeShaking: true,
  logLevel: "silent",
});

const {createRemotionRegistryContract} = await import(pathToFileURL(bundlePath).href);
const expected = `${JSON.stringify(createRemotionRegistryContract(), null, 2)}\n`;
const actual = await readFile(outputPath, "utf8");
await rm(tempDir, {recursive: true, force: true});

if (actual !== expected) {
  console.error("Remotion registry contract is stale. Run `npm run registry:contract`.");
  process.exit(1);
}

console.log("Remotion registry contract is current.");

