import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import type {PresentationScene, SceneAsset, StylePack} from "../schema";
import {clampText, fadeUp, PresentationMedia, sceneText} from "./shared";

export const FinanceScene = ({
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
  const railIn = scene.timing?.highlight_in_frame ?? 46;
  const lineProgress = interpolate(
    frame,
    [headlineIn + 8, Math.min(durationInFrames - 1, headlineIn + 70)],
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
            width: "min(780px, 52%)",
            marginBottom: 18,
            ...fadeUp(frame, headlineIn, 14),
          }}
        >
          {highlight ? (
            <div
              style={{
                display: "inline-flex",
                marginBottom: 14,
                backgroundColor: "rgba(247, 247, 244, 0.92)",
                color: stylePack.colors.ink,
                fontFamily: stylePack.fonts.mono,
                fontSize: 22,
                lineHeight: 1,
                fontWeight: 760,
                padding: "10px 14px",
                border: `1px solid rgba(18, 24, 28, 0.16)`,
              }}
            >
              {clampText(highlight, 32)}
            </div>
          ) : null}
          <div
            style={{
              backgroundColor: "rgba(247, 247, 244, 0.88)",
              color: stylePack.colors.ink,
              padding: "26px 30px 28px",
              borderTop: `3px solid ${stylePack.colors.signal}`,
              boxShadow: "0 10px 22px rgba(0, 0, 0, 0.14)",
            }}
          >
            <div
              style={{
                fontFamily: stylePack.fonts.display,
                fontSize: 58,
                lineHeight: 0.98,
                fontWeight: 760,
                letterSpacing: 0,
              }}
            >
              {clampText(scene.message.headline, 72)}
            </div>
            {support ? (
              <div
                style={{
                  marginTop: 14,
                  fontFamily: stylePack.fonts.body,
                  fontSize: 23,
                  lineHeight: 1.16,
                  fontWeight: 620,
                  color: "rgba(23, 25, 28, 0.76)",
                }}
              >
                {clampText(support, 68)}
              </div>
            ) : null}
          </div>
        </div>
      </AbsoluteFill>
      <div
        style={{
          position: "absolute",
          right: scene.safe_area.right,
          top: scene.safe_area.top + 36,
          width: 260,
          height: 760,
          opacity: interpolate(frame, [railIn, railIn + 20], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          }),
          fontFamily: stylePack.fonts.mono,
          color: stylePack.colors.paper,
          pointerEvents: "none",
        }}
      >
        <div
          style={{
            position: "absolute",
            top: 0,
            bottom: 0,
            left: 42,
            width: 1,
            backgroundColor: "rgba(247, 247, 244, 0.42)",
          }}
        />
        {[0.18, 0.43, 0.72].map((top, index) => (
          <div
            key={top}
            style={{
              position: "absolute",
              top: `${top * 100}%`,
              left: 0,
              right: 0,
              display: "flex",
              alignItems: "center",
              gap: 14,
              opacity: 0.88,
            }}
          >
            <div
              style={{
                width: 42,
                height: 2,
                backgroundColor: index === 1 ? stylePack.colors.signal : "rgba(247, 247, 244, 0.66)",
              }}
            />
            <div style={{fontSize: 17, fontWeight: 720}}>
              {index === 0 ? "YLD" : index === 1 ? "CPI" : "FX"}
            </div>
          </div>
        ))}
        <div
          style={{
            position: "absolute",
            left: 42,
            top: "52%",
            width: `${lineProgress * 190}px`,
            height: 2,
            backgroundColor: stylePack.colors.signal,
          }}
        />
      </div>
    </PresentationMedia>
  );
};
