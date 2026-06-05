import {existsSync, mkdirSync, readFileSync, writeFileSync} from "node:fs";
import {dirname, join} from "node:path";
import {fileURLToPath} from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const root = join(__dirname, "..");
const families = new Set(["documentary", "news", "storytelling"]);

const usage = `Usage:
  npm run registry:scaffold -- --family documentary --pattern archive_focus --component ArchiveContactSheet --label "Archive Contact Sheet"

Options:
  --family       documentary | news | storytelling
  --pattern      Existing Obify pattern id from src/schema.ts
  --component    PascalCase React component name
  --label        Human-readable contract label
  --purpose      Optional contract purpose
  --variant      Optional default variant id
`;

const parseArgs = (argv) => {
  const values = {};
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--help" || arg === "-h") {
      values.help = true;
      continue;
    }
    if (!arg.startsWith("--")) {
      continue;
    }
    const key = arg.slice(2);
    const next = argv[index + 1];
    if (!next || next.startsWith("--")) {
      values[key] = "true";
      continue;
    }
    values[key] = next;
    index += 1;
  }
  return values;
};

const toVariant = (value) =>
  value
    .replace(/([a-z0-9])([A-Z])/g, "$1_$2")
    .replace(/[^a-zA-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toLowerCase();

const readPatternIds = () => {
  const schemaPath = join(root, "src", "schema.ts");
  const schema = readFileSync(schemaPath, "utf8");
  const match = schema.match(/presentationComponentSchema\s*=\s*z\.enum\(\[([\s\S]*?)\]\);/);
  if (!match) {
    throw new Error("Could not find presentationComponentSchema in remotion/src/schema.ts.");
  }
  return [...match[1].matchAll(/"([^"]+)"/g)].map((item) => item[1]);
};

const values = parseArgs(process.argv.slice(2));
if (values.help) {
  console.log(usage);
  process.exit(0);
}

const family = values.family;
const pattern = values.pattern;
const component = values.component;
const label = values.label;
const purpose =
  values.purpose ?? "Describe the editorial job this visual performs inside an Obify scene.";
const variant = values.variant ?? toVariant(component ?? "");

if (!family || !pattern || !component || !label) {
  console.error(usage);
  process.exit(1);
}

if (!families.has(family)) {
  console.error(`Unknown family "${family}". Expected one of: ${[...families].join(", ")}.`);
  process.exit(1);
}

if (!/^[A-Z][A-Za-z0-9]*$/.test(component)) {
  console.error("--component must be a PascalCase React component name.");
  process.exit(1);
}

const patternIds = readPatternIds();
if (!patternIds.includes(pattern)) {
  console.error(
    `Unknown pattern "${pattern}". Add it to remotion/src/schema.ts and the Python presentation catalog before scaffolding.`,
  );
  process.exit(1);
}

const visualDir = join(root, "src", "kits", family, "visuals");
mkdirSync(visualDir, {recursive: true});

const componentPath = join(visualDir, `${component}.tsx`);
const contractPath = join(visualDir, `${component}.contract.ts`);

if (existsSync(componentPath) || existsSync(contractPath)) {
  console.error(`A scaffold already exists for ${component} in ${visualDir}.`);
  process.exit(1);
}

const componentSource = `import {AbsoluteFill, interpolate, useCurrentFrame} from "remotion";
import type {PatternComponent} from "../../../registry/types";

export const ${component}: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const progress = interpolate(frame, [0, 45], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const title = String(scene.props.title ?? scene.props.caption ?? "${label}");
  const mediaAsset = assets.find((asset) => asset.src);

  return (
    <AbsoluteFill
      style={{
        background: stylePack.colors.background ?? stylePack.colors.paper,
        color: stylePack.colors.foreground ?? stylePack.colors.ink,
        fontFamily: stylePack.fonts.display,
        overflow: "hidden",
      }}
    >
      {mediaAsset?.src ? (
        <AbsoluteFill
          style={{
            backgroundImage: \`linear-gradient(90deg, rgba(10, 12, 16, 0.72), rgba(10, 12, 16, 0.2)), url("\${mediaAsset.src}")\`,
            backgroundPosition: "center",
            backgroundSize: "cover",
            transform: \`scale(\${1 + progress * 0.035})\`,
          }}
        />
      ) : null}
      <AbsoluteFill
        style={{
          justifyContent: "flex-end",
          padding: 96,
        }}
      >
        <div
          style={{
            maxWidth: 1120,
            opacity: progress,
            transform: \`translateY(\${(1 - progress) * 24}px)\`,
          }}
        >
          <div
            style={{
              color: stylePack.colors.accent,
              fontSize: 28,
              fontWeight: 700,
              letterSpacing: 0,
              marginBottom: 18,
              textTransform: "uppercase",
            }}
          >
            {scene.variant}
          </div>
          <div
            style={{
              fontSize: 76,
              fontWeight: 800,
              lineHeight: 0.95,
              textShadow: "0 12px 36px rgba(0, 0, 0, 0.42)",
            }}
          >
            {title}
          </div>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
`;

const contractSource = `import {definePatternContract} from "../../../registry/defineManifest";

export const ${component}Contract = definePatternContract({
  id: "${pattern}",
  label: "${label}",
  purpose: "${purpose}",
  variants: ["${variant}"],
  requiredProps: [],
  optionalProps: ["title", "caption"],
  supportedAssetKinds: ["still", "motion", "video"],
  previewFrames: [36, 84],
  quality: {
    textSafeArea: "title-safe",
    motionSafety: "moderate",
    minimumContrast: "high",
    requiresMedia: true,
  },
  obify: {
    pattern: {
      variants: ["${variant}"],
      supportedAssetKinds: ["still", "motion", "video"],
      props: {
        additionalProperties: false,
        fields: {
          title: {
            type: "string",
            description: "Short renderer-safe title for this kit element.",
          },
          caption: {
            type: "string",
            description: "Optional renderer-safe context for this kit element.",
          },
        },
      },
      metadata: {
        purpose: "${purpose}",
        expressiveness: "medium",
      },
    },
    profiles: [],
  },
});
`;

writeFileSync(componentPath, componentSource);
writeFileSync(contractPath, contractSource);

const relComponent = `./visuals/${component}`;
const relContract = `./visuals/${component}.contract`;

console.log(`Created ${componentPath}`);
console.log(`Created ${contractPath}`);
console.log("");
console.log("Add these lines to the family manifest:");
console.log(`  import {${component}} from "${relComponent}";`);
console.log(`  import {${component}Contract} from "${relContract}";`);
console.log("");
console.log("Then register:");
console.log(`  patterns: { ..., ${pattern}: ${component} }`);
console.log(`  contracts: { ..., ${pattern}: ${component}Contract }`);
console.log("");
console.log("After editing the manifest, run:");
console.log("  npm run registry:contract");
console.log("  npm run registry:contract:check");
console.log("  npm run typecheck");
