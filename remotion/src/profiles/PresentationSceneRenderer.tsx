import type {PresentationScene, SceneAsset, StylePack} from "../schema";
import {DocumentaryScene} from "./DocumentaryScene";
import {EducationScene} from "./EducationScene";
import {FinanceScene} from "./FinanceScene";
import {NewsScene} from "./NewsScene";
import {SportsScene} from "./SportsScene";
import {StorytellingScene} from "./StorytellingScene";
import {TechReviewScene} from "./TechReviewScene";

export const PresentationSceneRenderer = ({
  assets,
  scene,
  stylePack,
}: {
  assets: SceneAsset[];
  scene: PresentationScene;
  stylePack: StylePack;
}) => {
  if (scene.profile === "finance") {
    return <FinanceScene assets={assets} scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "tech_review") {
    return <TechReviewScene assets={assets} scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "education") {
    return <EducationScene assets={assets} scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "sports") {
    return <SportsScene assets={assets} scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "documentary") {
    return <DocumentaryScene assets={assets} scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "storytelling") {
    return <StorytellingScene assets={assets} scene={scene} stylePack={stylePack} />;
  }
  return <NewsScene assets={assets} scene={scene} stylePack={stylePack} />;
};
