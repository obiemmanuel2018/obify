import type {PresentationScene, StylePack} from "../schema";
import {DocumentaryScene} from "./DocumentaryScene";
import {EducationScene} from "./EducationScene";
import {FinanceScene} from "./FinanceScene";
import {NewsScene} from "./NewsScene";
import {SportsScene} from "./SportsScene";
import {StorytellingScene} from "./StorytellingScene";
import {TechReviewScene} from "./TechReviewScene";

export const PresentationSceneRenderer = ({
  scene,
  stylePack,
}: {
  scene: PresentationScene;
  stylePack: StylePack;
}) => {
  if (scene.profile === "finance") {
    return <FinanceScene scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "tech_review") {
    return <TechReviewScene scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "education") {
    return <EducationScene scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "sports") {
    return <SportsScene scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "documentary") {
    return <DocumentaryScene scene={scene} stylePack={stylePack} />;
  }
  if (scene.profile === "storytelling") {
    return <StorytellingScene scene={scene} stylePack={stylePack} />;
  }
  return <NewsScene scene={scene} stylePack={stylePack} />;
};
