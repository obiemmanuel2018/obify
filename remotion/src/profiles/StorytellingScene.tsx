import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import type {PresentationScene, SceneAsset, StylePack} from "../schema";
import {clampText, fadeUp, PresentationMedia, sceneText} from "./shared";

export const StorytellingScene = ({
  assets,
  scene,
  stylePack,
}: {
  assets: SceneAsset[];
  scene: PresentationScene;
  stylePack: StylePack;
}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const headlineIn = scene.timing?.headline_in_frame ?? 14;
  const support = sceneText(scene.message.supporting_line ?? scene.supporting_line);
  const storyProgress = interpolate(
    frame,
    [headlineIn + 10, Math.min(durationInFrames - 1, headlineIn + 88)],
    [0, 1],
    {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: Easing.bezier(0.16, 1, 0.3, 1),
    },
  );

  return (
    <PresentationMedia assets={assets} scene={scene} stylePack={stylePack}>
      <AbsoluteFill
        style={{
          padding: `${scene.safe_area.top}px ${scene.safe_area.right}px ${scene.safe_area.bottom}px ${scene.safe_area.left}px`,
          justifyContent: "flex-end",
          pointerEvents: "none",
        }}
      >
        <div
          style={{
            width: "min(940px, 68%)",
            marginBottom: 24,
            ...fadeUp(frame, headlineIn, 16),
          }}
        >
          <div
            style={{
              fontFamily: stylePack.fonts.display,
              fontSize: 68,
              lineHeight: 1.03,
              fontWeight: 720,
              color: stylePack.colors.paper,
              textShadow: "0 3px 14px rgba(0, 0, 0, 0.5)",
              letterSpacing: 0,
            }}
          >
            {clampText(scene.message.headline, 86)}
          </div>
          {support ? (
            <div
              style={{
                display: "inline-flex",
                marginTop: 16,
                backgroundColor: "rgba(20, 22, 24, 0.42)",
                color: stylePack.colors.paper,
                fontFamily: stylePack.fonts.body,
                fontSize: 22,
                lineHeight: 1.12,
                fontWeight: 620,
                padding: "10px 14px",
                maxWidth: 560,
              }}
            >
              {clampText(support, 58)}
            </div>
          ) : null}
        </div>
      </AbsoluteFill>
      <div
        style={{
          position: "absolute",
          left: scene.safe_area.left,
          right: scene.safe_area.right,
          bottom: 38,
          height: 2,
          backgroundColor: "rgba(255, 255, 255, 0.22)",
        }}
      >
        <div
          style={{
            width: `${storyProgress * 42}%`,
            height: "100%",
            backgroundColor: stylePack.colors.signal,
          }}
        />
      </div>
    </PresentationMedia>
  );
};
