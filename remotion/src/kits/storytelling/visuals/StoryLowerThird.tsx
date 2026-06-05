import {AbsoluteFill} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import {firstText} from "../../documentary/visuals/shared";
import {StoryAtmosphere, StoryCaption, StoryFrame, type StoryPatternProps} from "./shared";

export const StoryLowerThird = ({scene, assets, stylePack}: StoryPatternProps) => {
  const name = firstText(scene.props, ["name", "source", "title"], "Character");
  const context = firstText(scene.props, ["context", "caption"], "Story context");
  return (
    <StoryFrame stylePack={stylePack}>
      <SceneMedia assets={assets} stylePack={stylePack} />
      <StoryAtmosphere stylePack={stylePack} glow={0.24} bottom />
      <AbsoluteFill style={{justifyContent: "flex-end", padding: "0 96px 84px"}}>
        <StoryCaption scene={scene} stylePack={stylePack} title={name} caption={context} />
      </AbsoluteFill>
    </StoryFrame>
  );
};
