import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import {firstText} from "../../documentary/visuals/shared";
import {StoryAtmosphere, StoryCaption, StoryFrame, type StoryPatternProps} from "./shared";

export const StoryFullFrame = ({scene, assets, stylePack}: StoryPatternProps) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const caption = firstText(scene.props, ["caption", "title"], "");
  const glow = interpolate(frame, [0, durationInFrames], [0.18, 0.34], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <StoryFrame stylePack={stylePack}>
      <SceneMedia assets={assets} stylePack={stylePack} />
      <StoryAtmosphere stylePack={stylePack} glow={glow} />
      {caption ? (
        <AbsoluteFill style={{justifyContent: "flex-end", padding: "0 110px 82px"}}>
          <StoryCaption scene={scene} stylePack={stylePack} title={caption} />
        </AbsoluteFill>
      ) : null}
    </StoryFrame>
  );
};
