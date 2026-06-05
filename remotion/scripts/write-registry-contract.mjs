import {build} from "esbuild";
import {mkdir, rm, writeFile} from "node:fs/promises";
import {dirname, join, resolve} from "node:path";
import {pathToFileURL} from "node:url";

const root = process.cwd();
const tempDir = join(root, "out", ".registry-contract");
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
const contract = createRemotionRegistryContract();
const json = `${JSON.stringify(contract, null, 2)}\n`;

await mkdir(dirname(outputPath), {recursive: true});
await writeFile(outputPath, json, "utf8");
await rm(tempDir, {recursive: true, force: true});

console.log(`Wrote ${outputPath}`);

