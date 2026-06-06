import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import type {PresentationScene, SceneAsset, StylePack} from "../schema";
import {clampText, fadeUp, PresentationMedia, readablePanel, sceneText} from "./shared";

export const DocumentaryScene = ({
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
  const headlineIn = scene.timing?.headline_in_frame ?? 12;
  const support = sceneText(scene.message.supporting_line ?? scene.supporting_line);
  const evidence = scene.highlight?.text;
  const measureProgress = interpolate(
    frame,
    [headlineIn + 8, Math.min(durationInFrames - 1, headlineIn + 72)],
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
            width: "min(820px, 54%)",
            ...fadeUp(frame, headlineIn, 14),
          }}
        >
          {support ? (
            <div
              style={{
                display: "inline-block",
                backgroundColor: "rgba(248, 246, 239, 0.88)",
                color: stylePack.colors.ink,
                fontFamily: stylePack.fonts.body,
                fontSize: 16,
                lineHeight: 1,
                fontWeight: 720,
                padding: "9px 12px",
                marginBottom: 14,
                textTransform: "uppercase",
              }}
            >
              {clampText(support, 56)}
            </div>
          ) : null}
          <div
            style={{
              fontFamily: stylePack.fonts.display,
              fontSize: 66,
              lineHeight: 0.98,
              fontWeight: 700,
              color: stylePack.colors.paper,
              textShadow: "0 2px 12px rgba(0, 0, 0, 0.48)",
              letterSpacing: 0,
            }}
          >
            {clampText(scene.message.headline, 72)}
          </div>
          <div
            style={{
              width: 190,
              height: 3,
              backgroundColor: "rgba(241, 238, 231, 0.34)",
              marginTop: 22,
            }}
          >
            <div
              style={{
                width: `${measureProgress * 100}%`,
                height: "100%",
                backgroundColor: stylePack.colors.signal,
              }}
            />
          </div>
        </div>
      </AbsoluteFill>
      {evidence ? (
        <div
          style={{
            position: "absolute",
            right: scene.safe_area.right,
            bottom: scene.safe_area.bottom + 18,
            width: 410,
            ...readablePanel(stylePack.colors, 0.88),
            borderLeft: `4px solid ${stylePack.colors.signal}`,
            padding: "19px 22px 21px",
            fontFamily: stylePack.fonts.body,
            ...fadeUp(frame, scene.timing?.highlight_in_frame ?? 58, 12),
          }}
        >
          <div style={{fontSize: 24, lineHeight: 1.18, fontWeight: 680}}>
            {clampText(evidence, 78)}
          </div>
        </div>
      ) : null}
    </PresentationMedia>
  );
};
