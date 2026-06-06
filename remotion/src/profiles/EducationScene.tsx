import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import type {PresentationScene, SceneAsset, StylePack} from "../schema";
import {clampText, fadeUp, PresentationMedia, sceneText} from "./shared";

export const EducationScene = ({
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
  const headlineIn = scene.timing?.headline_in_frame ?? 10;
  const support = sceneText(scene.message.supporting_line ?? scene.supporting_line);
  const highlight = scene.highlight?.text;
  const drawProgress = interpolate(
    frame,
    [headlineIn + 18, Math.min(durationInFrames - 1, headlineIn + 82)],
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
            width: "min(860px, 58%)",
            marginBottom: 22,
            ...fadeUp(frame, headlineIn, 14),
          }}
        >
          <div
            style={{
              backgroundColor: "rgba(252, 251, 246, 0.9)",
              color: stylePack.colors.ink,
              padding: "27px 32px 29px",
              border: "1px solid rgba(22, 26, 30, 0.12)",
              boxShadow: "0 8px 16px rgba(0, 0, 0, 0.12)",
            }}
          >
            <div
              style={{
                width: `${drawProgress * 180}px`,
                height: 3,
                backgroundColor: stylePack.colors.cool,
                marginBottom: 18,
              }}
            />
            <div
              style={{
                fontFamily: stylePack.fonts.display,
                fontSize: 58,
                lineHeight: 1,
                fontWeight: 740,
                letterSpacing: 0,
              }}
            >
              {clampText(scene.message.headline, 70)}
            </div>
            {support ? (
              <div
                style={{
                  marginTop: 14,
                  fontFamily: stylePack.fonts.body,
                  fontSize: 23,
                  lineHeight: 1.18,
                  fontWeight: 610,
                  color: "rgba(23, 25, 28, 0.74)",
                }}
              >
                {clampText(support, 68)}
              </div>
            ) : null}
          </div>
          {highlight ? (
            <div
              style={{
                display: "inline-flex",
                marginTop: 12,
                backgroundColor: "rgba(252, 251, 246, 0.86)",
                color: stylePack.colors.ink,
                fontFamily: stylePack.fonts.mono,
                fontSize: 20,
                lineHeight: 1,
                fontWeight: 760,
                padding: "10px 14px",
                borderTop: `3px solid ${stylePack.colors.signal}`,
              }}
            >
              {clampText(highlight, 42)}
            </div>
          ) : null}
        </div>
      </AbsoluteFill>
      <div
        style={{
          position: "absolute",
          right: scene.safe_area.right + 90,
          top: scene.safe_area.top + 190,
          width: 360,
          height: 170,
          pointerEvents: "none",
          opacity: drawProgress,
        }}
      >
        <div
          style={{
            position: "absolute",
            top: 0,
            left: 0,
            width: `${drawProgress * 270}px`,
            height: 2,
            backgroundColor: stylePack.colors.cool,
          }}
        />
        <div
          style={{
            position: "absolute",
            top: 0,
            left: 268,
            width: 2,
            height: `${drawProgress * 126}px`,
            backgroundColor: stylePack.colors.cool,
          }}
        />
        <div
          style={{
            position: "absolute",
            top: 132,
            left: 236,
            width: 64,
            height: 64,
            border: `2px solid ${stylePack.colors.signal}`,
            borderRadius: "50%",
            transform: `scale(${0.74 + drawProgress * 0.26})`,
          }}
        />
      </div>
    </PresentationMedia>
  );
};
