import type {ResolvedScene, TemplateFamily} from "../schema";
import {documentaryManifest} from "../kits/documentary/manifest";
import {newsManifest} from "../kits/news/manifest";
import {storytellingManifest} from "../kits/storytelling/manifest";
import type {PatternComponent, VisualComponentContract, VisualFamilyManifest} from "./types";

const manifests: VisualFamilyManifest[] = [
  documentaryManifest,
  newsManifest,
  storytellingManifest,
];

const manifestsByFamily = new Map<TemplateFamily, VisualFamilyManifest>(
  manifests.map((manifest) => [manifest.family, manifest]),
);

export const resolvePatternComponent = ({
  family,
  pattern,
}: {
  family: TemplateFamily;
  pattern: ResolvedScene["pattern"];
}): PatternComponent => {
  const manifest = manifestsByFamily.get(family) ?? (documentaryManifest as VisualFamilyManifest);
  return manifest.patterns[pattern] ?? manifest.fallback;
};

export const resolvePatternContract = ({
  family,
  pattern,
}: {
  family: TemplateFamily;
  pattern: ResolvedScene["pattern"];
}): VisualComponentContract | null => {
  const manifest = manifestsByFamily.get(family) ?? (documentaryManifest as VisualFamilyManifest);
  return manifest.contracts[pattern] ?? null;
};

export const validateVisualRegistry = (): string[] => {
  const errors: string[] = [];
  for (const manifest of manifests) {
    const patternIds = Object.keys(manifest.patterns) as ResolvedScene["pattern"][];
    for (const pattern of patternIds) {
      const contract = manifest.contracts[pattern];
      if (!contract) {
        errors.push(`${manifest.family}.${pattern} is missing a visual contract`);
        continue;
      }
      if (contract.id !== pattern) {
        errors.push(`${manifest.family}.${pattern} contract id must match pattern id`);
      }
      if (contract.variants.length === 0) {
        errors.push(`${manifest.family}.${pattern} must declare at least one variant`);
      }
      if (contract.previewFrames.length === 0) {
        errors.push(`${manifest.family}.${pattern} must declare at least one preview frame`);
      }
      if (contract.quality.requiresMedia && contract.supportedAssetKinds.length === 0) {
        errors.push(`${manifest.family}.${pattern} requires media but supports no asset kinds`);
      }
    }
  }
  return errors;
};

const registryErrors = validateVisualRegistry();
if (registryErrors.length > 0) {
  throw new Error(`Invalid Remotion visual registry:\n${registryErrors.join("\n")}`);
}

export const registeredVisualFamilies = manifests.map((manifest) => manifest.family);
export const visualFamilyManifests = manifests;
