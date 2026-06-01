import type {SceneAsset, ResolvedScene, StylePack, TemplateFamily} from "../schema";
import {DocumentaryPattern} from "./documentary";
import {NewsPattern} from "./news";

export const PresentationPattern = ({
  templateFamily,
  scene,
  assets,
  stylePack,
}: {
  templateFamily: TemplateFamily;
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  if (templateFamily === "news") {
    return <NewsPattern scene={scene} assets={assets} stylePack={stylePack} />;
  }
  return <DocumentaryPattern scene={scene} assets={assets} stylePack={stylePack} />;
};
