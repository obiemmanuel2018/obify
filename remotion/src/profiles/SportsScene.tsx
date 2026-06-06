import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import type {PresentationScene, SceneAsset, StylePack} from "../schema";
import {clampText, fadeUp, PresentationMedia, sceneText} from "./shared";

export const SportsScene = ({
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
  const headlineIn = scene.timing?.headline_in_frame ?? 9;
  const support = sceneText(scene.message.supporting_line ?? scene.supporting_line);
  const highlight = scene.highlight?.text;
  const trailProgress = interpolate(
    frame,
    [headlineIn + 8, Math.min(durationInFrames - 1, headlineIn + 68)],
    [0, 1],
    {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
      easing: Easing.bezier(0.16, 1, 0.3, 1),
    },
  );

  return (
    <PresentationMedia assets={assets} scene={scene} stylePack={stylePack}>
      <div
        style={{
          position: "absolute",
          left: scene.safe_area.left,
          right: scene.safe_area.right,
          bottom: scene.safe_area.bottom,
          height: 142,
          backgroundColor: "rgba(247, 247, 244, 0.88)",
          color: stylePack.colors.ink,
          display: "flex",
          alignItems: "center",
          padding: "0 32px",
          gap: 26,
          pointerEvents: "none",
          boxShadow: "0 10px 18px rgba(0, 0, 0, 0.14)",
          ...fadeUp(frame, headlineIn, 16),
        }}
      >
        <div
          style={{
            width: 5,
            height: 78,
            backgroundColor: stylePack.colors.accent,
          }}
        />
        <div style={{flex: 1, minWidth: 0}}>
          <div
            style={{
              fontFamily: stylePack.fonts.display,
              fontSize: 48,
              lineHeight: 1,
              fontWeight: 790,
              letterSpacing: 0,
            }}
          >
            {clampText(scene.message.headline, 76)}
          </div>
          {support ? (
            <div
              style={{
                marginTop: 11,
                fontFamily: stylePack.fonts.body,
                fontSize: 22,
                lineHeight: 1.1,
                fontWeight: 620,
                color: "rgba(23, 25, 28, 0.72)",
              }}
            >
              {clampText(support, 66)}
            </div>
          ) : null}
        </div>
        {highlight ? (
          <div
            style={{
              flexShrink: 0,
              minWidth: 180,
              backgroundColor: stylePack.colors.ink,
              color: stylePack.colors.paper,
              fontFamily: stylePack.fonts.body,
              fontSize: 22,
              lineHeight: 1,
              fontWeight: 780,
              padding: "14px 16px",
              textAlign: "center",
              borderTop: `3px solid ${stylePack.colors.accent}`,
            }}
          >
            {clampText(highlight, 32)}
          </div>
        ) : null}
      </div>
      <div
        style={{
          position: "absolute",
          left: scene.safe_area.left + 80,
          right: scene.safe_area.right + 120,
          top: scene.safe_area.top + 160,
          height: 2,
          backgroundColor: "rgba(247, 247, 244, 0.36)",
          pointerEvents: "none",
          transform: "skewY(-7deg)",
          transformOrigin: "left center",
        }}
      >
        <div
          style={{
            width: `${trailProgress * 100}%`,
            height: "100%",
            backgroundColor: stylePack.colors.accent,
            boxShadow: `0 0 18px ${stylePack.colors.accent}`,
          }}
        />
      </div>
    </PresentationMedia>
  );
};
