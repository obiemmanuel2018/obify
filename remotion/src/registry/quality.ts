import type {EpisodeProps} from "../schema";
import {resolvePatternContract} from "./visualRegistry";

export type RegistryQualityFinding = {
  sceneId: string;
  message: string;
};

export const evaluateEpisodeAgainstRegistry = (props: EpisodeProps): RegistryQualityFinding[] => {
  const findings: RegistryQualityFinding[] = [];
  for (const scene of props.presentation.scenes) {
    const contract = resolvePatternContract({
      family: props.presentation.templateFamily,
      pattern: scene.pattern,
    });
    if (!contract) {
      findings.push({
        sceneId: scene.sceneId,
        message: `No registry contract for ${props.presentation.templateFamily}.${scene.pattern}`,
      });
      continue;
    }

    for (const propName of contract.requiredProps) {
      const value = scene.props[propName];
      if (value === undefined || value === null || value === "") {
        findings.push({
          sceneId: scene.sceneId,
          message: `${scene.pattern} is missing required prop ${propName}`,
        });
      }
    }

    const assets = props.assets[scene.sceneId] ?? [];
    if (contract.quality.requiresMedia && assets.length === 0) {
      findings.push({
        sceneId: scene.sceneId,
        message: `${scene.pattern} expects media but scene has no assets`,
      });
    }
  }
  return findings;
};

