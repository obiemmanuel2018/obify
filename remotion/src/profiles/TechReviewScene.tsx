import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import type {PresentationScene, SceneAsset, StylePack} from "../schema";
import {clampText, fadeUp, PresentationMedia, sceneText} from "./shared";

export const TechReviewScene = ({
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
  const highlight = scene.highlight?.text;
  const calloutProgress = interpolate(
    frame,
    [headlineIn + 18, Math.min(durationInFrames - 1, headlineIn + 72)],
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
          alignItems: "flex-start",
          pointerEvents: "none",
        }}
      >
        <div
          style={{
            width: "min(690px, 44%)",
            marginBottom: 28,
            ...fadeUp(frame, headlineIn, 14),
          }}
        >
          <div
            style={{
              backgroundColor: "rgba(248, 248, 246, 0.9)",
              color: stylePack.colors.ink,
              padding: "24px 28px 26px",
              border: "1px solid rgba(20, 24, 28, 0.14)",
              boxShadow: "0 10px 18px rgba(0, 0, 0, 0.12)",
            }}
          >
            <div
              style={{
                fontFamily: stylePack.fonts.display,
                fontSize: 56,
                lineHeight: 0.98,
                fontWeight: 780,
                letterSpacing: 0,
              }}
            >
              {clampText(scene.message.headline, 62)}
            </div>
            {support ? (
              <div
                style={{
                  marginTop: 13,
                  fontFamily: stylePack.fonts.body,
                  fontSize: 22,
                  lineHeight: 1.18,
                  fontWeight: 620,
                  color: "rgba(23, 25, 28, 0.74)",
                }}
              >
                {clampText(support, 56)}
              </div>
            ) : null}
          </div>
          {highlight ? (
            <div
              style={{
                display: "inline-flex",
                marginTop: 12,
                backgroundColor: "rgba(18, 22, 25, 0.78)",
                color: stylePack.colors.paper,
                fontFamily: stylePack.fonts.body,
                fontSize: 20,
                lineHeight: 1,
                fontWeight: 760,
                padding: "10px 14px",
                borderTop: `2px solid ${stylePack.colors.cool}`,
              }}
            >
              {clampText(highlight, 36)}
            </div>
          ) : null}
        </div>
      </AbsoluteFill>
      <div
        style={{
          position: "absolute",
          right: scene.safe_area.right + 60,
          top: scene.safe_area.top + 110,
          width: 430,
          height: 240,
          opacity: calloutProgress,
          pointerEvents: "none",
        }}
      >
        <div
          style={{
            position: "absolute",
            right: 0,
            top: 0,
            width: 210,
            height: 1,
            backgroundColor: "rgba(246, 248, 250, 0.74)",
            transformOrigin: "right center",
            transform: `scaleX(${calloutProgress})`,
          }}
        />
        <div
          style={{
            position: "absolute",
            right: 206,
            top: 0,
            width: 1,
            height: 128,
            backgroundColor: "rgba(246, 248, 250, 0.46)",
            transformOrigin: "top center",
            transform: `scaleY(${calloutProgress})`,
          }}
        />
        <div
          style={{
            position: "absolute",
            right: 0,
            top: 22,
            fontFamily: stylePack.fonts.mono,
            fontSize: 18,
            fontWeight: 720,
            color: stylePack.colors.paper,
            backgroundColor: "rgba(18, 22, 25, 0.5)",
            padding: "8px 10px",
          }}
        >
          TESTED IN SCENE
        </div>
      </div>
    </PresentationMedia>
  );
};
