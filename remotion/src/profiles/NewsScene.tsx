import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import type {PresentationScene, SceneAsset, StylePack} from "../schema";
import {clampText, fadeUp, PresentationMedia, readablePanel, sceneText} from "./shared";

export const NewsScene = ({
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
  const headlineIn = scene.timing?.headline_in_frame ?? 8;
  const support = sceneText(scene.message.supporting_line ?? scene.supporting_line);
  const highlight = scene.highlight;
  const accentProgress = interpolate(
    frame,
    [headlineIn + 6, Math.min(durationInFrames - 1, headlineIn + 54)],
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
          pointerEvents: "none",
          padding: `${scene.safe_area.top}px ${scene.safe_area.right}px ${scene.safe_area.bottom}px ${scene.safe_area.left}px`,
          justifyContent: "flex-end",
        }}
      >
        <div
          style={{
            width: "min(760px, 52%)",
            ...fadeUp(frame, headlineIn),
          }}
        >
          <div
            style={{
              ...readablePanel(stylePack.colors, 0.9),
              position: "relative",
              borderTop: "1px solid rgba(17, 17, 17, 0.12)",
              padding: "24px 28px 28px",
              overflow: "hidden",
            }}
          >
            <div
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                width: `${accentProgress * 100}%`,
                height: 3,
                backgroundColor: stylePack.colors.accent,
              }}
            />
            <div
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                bottom: 0,
                width: 4,
                backgroundColor: stylePack.colors.accent,
              }}
            />
            {support ? (
              <div
                style={{
                  fontFamily: stylePack.fonts.body,
                  fontSize: 16,
                  lineHeight: 1,
                  fontWeight: 720,
                  color: stylePack.colors.accent,
                  marginBottom: 12,
                  textTransform: "uppercase",
                }}
              >
                {support}
              </div>
            ) : null}
            <div
              style={{
                fontFamily: stylePack.fonts.display,
                fontSize: 54,
                lineHeight: 0.98,
                fontWeight: 780,
                letterSpacing: 0,
              }}
            >
              {clampText(scene.message.headline, 76)}
            </div>
          </div>
        </div>
      </AbsoluteFill>
      {highlight ? (
        <div
          style={{
            position: "absolute",
            right: scene.safe_area.right,
            top: scene.safe_area.top + 56,
            width: 390,
            ...readablePanel(stylePack.colors, 0.88),
            borderTop: `2px solid ${stylePack.colors.accent}`,
            padding: "18px 22px 20px",
            fontFamily: stylePack.fonts.body,
            ...fadeUp(frame, scene.timing?.highlight_in_frame ?? 48, 10),
          }}
        >
          <div style={{fontSize: 22, lineHeight: 1.18, fontWeight: 720}}>
            {clampText(highlight.text, 64)}
          </div>
        </div>
      ) : null}
    </PresentationMedia>
  );
};
