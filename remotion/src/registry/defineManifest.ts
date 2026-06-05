import type {ResolvedScene} from "../schema";
import type {VisualComponentContract, VisualFamilyManifest} from "./types";

const unique = (items: string[]) => [...new Set(items)];

export const definePatternContract = <T extends VisualComponentContract>(contract: T): T => {
  if (!contract.label.trim()) {
    throw new Error(`Visual contract ${contract.id} is missing a label.`);
  }

  if (!contract.purpose.trim()) {
    throw new Error(`Visual contract ${contract.id} is missing a purpose.`);
  }

  if (contract.variants.length === 0) {
    throw new Error(`Visual contract ${contract.id} must include at least one variant.`);
  }

  const repeatedVariants = contract.variants.filter(
    (variant, index) => contract.variants.indexOf(variant) !== index,
  );
  if (repeatedVariants.length > 0) {
    throw new Error(
      `Visual contract ${contract.id} has duplicate variants: ${unique(repeatedVariants).join(", ")}`,
    );
  }

  const requiredAndOptional = contract.requiredProps.filter((prop) =>
    contract.optionalProps.includes(prop),
  );
  if (requiredAndOptional.length > 0) {
    throw new Error(
      `Visual contract ${contract.id} repeats props as required and optional: ${requiredAndOptional.join(", ")}`,
    );
  }

  if (contract.previewFrames.length === 0) {
    throw new Error(`Visual contract ${contract.id} must include at least one preview frame.`);
  }

  const invalidFrames = contract.previewFrames.filter(
    (frame) => !Number.isInteger(frame) || frame < 0,
  );
  if (invalidFrames.length > 0) {
    throw new Error(
      `Visual contract ${contract.id} has invalid preview frames: ${invalidFrames.join(", ")}`,
    );
  }

  if (contract.stock) {
    const stock = contract.stock;
    if (!stock.componentFamily.trim()) {
      throw new Error(`Visual contract ${contract.id} stock componentFamily is missing.`);
    }
    if (stock.genreFit.length === 0) {
      throw new Error(`Visual contract ${contract.id} stock genreFit must include at least one genre.`);
    }
    if (stock.overlayCoverage.maxPercent < 0 || stock.overlayCoverage.maxPercent > 100) {
      throw new Error(`Visual contract ${contract.id} stock overlayCoverage.maxPercent must be 0-100.`);
    }
    if (stock.motion.remotionBits.length === 0) {
      throw new Error(`Visual contract ${contract.id} stock motion must name at least one Remotion Bits primitive.`);
    }
  }

  if (contract.obify) {
    const pattern = contract.obify.pattern;
    if (pattern?.variants && pattern.variants.length === 0) {
      throw new Error(`Visual contract ${contract.id} obify.pattern.variants cannot be empty.`);
    }
    if (pattern?.props?.fields) {
      for (const [prop, field] of Object.entries(pattern.props.fields)) {
        if (!prop.trim()) {
          throw new Error(`Visual contract ${contract.id} has an empty Obify prop name.`);
        }
        if (!["string", "number_or_string", "string_list"].includes(field.type)) {
          throw new Error(`Visual contract ${contract.id} Obify prop ${prop} has unsupported type ${field.type}.`);
        }
      }
    }
    for (const profile of contract.obify.profiles ?? []) {
      if (!profile.profile.trim()) {
        throw new Error(`Visual contract ${contract.id} has an Obify profile recommendation without a profile id.`);
      }
      if (profile.jobTypes.length === 0) {
        throw new Error(`Visual contract ${contract.id} Obify profile ${profile.profile} must name at least one job type.`);
      }
    }
  }

  return contract;
};

export const defineVisualFamilyManifest = <T extends VisualFamilyManifest>(manifest: T): T => {
  const patterns = Object.keys(manifest.patterns) as ResolvedScene["pattern"][];
  const contracts = Object.keys(manifest.contracts) as ResolvedScene["pattern"][];

  const missingContracts = patterns.filter((pattern) => !manifest.contracts[pattern]);
  if (missingContracts.length > 0) {
    throw new Error(
      `Visual manifest ${manifest.family} is missing contracts: ${missingContracts.join(", ")}`,
    );
  }

  const danglingContracts = contracts.filter((pattern) => !manifest.patterns[pattern]);
  if (danglingContracts.length > 0) {
    throw new Error(
      `Visual manifest ${manifest.family} has contracts without components: ${danglingContracts.join(", ")}`,
    );
  }

  for (const pattern of contracts) {
    const contract = manifest.contracts[pattern];
    if (!contract) {
      continue;
    }
    if (contract.id !== pattern) {
      throw new Error(
        `Visual manifest ${manifest.family} contract ${pattern} has mismatched id ${contract.id}.`,
      );
    }
    definePatternContract(contract);
  }

  return manifest;
};
