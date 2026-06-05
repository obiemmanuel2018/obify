import type {ResolvedScene} from "../../../../schema";

export const scenePurpose = (scene: ResolvedScene, fallback: string) =>
  typeof scene.metadata.purpose === "string" && scene.metadata.purpose.trim()
    ? scene.metadata.purpose
    : fallback;
