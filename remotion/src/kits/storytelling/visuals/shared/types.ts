import type {ResolvedScene, SceneAsset, StylePack} from "../../../../schema";

export type StoryPatternProps = {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
};
