import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import {StaggeredMotion} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText} from "./shared";

export const ChapterCard = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const titleAsset = assets.find((asset) => asset.kind === "title");
  const title = titleAsset?.text ?? firstText(scene.props, ["title", "chapter"], "Chapter");
  const caption = titleAsset?.caption ?? firstText(scene.props, ["caption"], "A new part of the record");
  const hasMedia = assets.some((asset) => asset.src);
  const purpose = typeof scene.metadata.purpose === "string" ? scene.metadata.purpose : "chapter shift";
  const reveal = interpolate(frame, [0, 38], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const sweep = interpolate(frame, [18, Math.max(80, durationInFrames - 12)], [-18, 118], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <EditorialFrame stylePack={stylePack}>
      {hasMedia ? (
        <AbsoluteFill style={{opacity: 0.25}}>
          <SceneMedia assets={assets} stylePack={stylePack} />
        </AbsoluteFill>
      ) : null}
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(90deg, rgba(23,25,28,0.94), rgba(23,25,28,0.72) 44%, rgba(23,25,28,0.28))",
        }}
      />
      <AbsoluteFill
        style={{
          opacity: 0.18,
          backgroundImage: `linear-gradient(${stylePack.colors.paper} 1px, transparent 1px), linear-gradient(90deg, ${stylePack.colors.paper} 1px, transparent 1px)`,
          backgroundSize: "120px 120px",
          transform: `translateX(${sweep * 0.6}px)`,
        }}
      />
      <div
        style={{
          position: "absolute",
          right: 110,
          top: 82,
          color: "rgba(241,238,231,0.18)",
          fontFamily: stylePack.fonts.display,
          fontSize: 220,
          lineHeight: 1,
          opacity: reveal,
          transform: `translateX(${44 - reveal * 44}px)`,
        }}
      >
        {String(Math.max(1, title.length % 9)).padStart(2, "0")}
      </div>
      <AbsoluteFill
        style={{
          justifyContent: "center",
          padding: "0 190px",
          background: hasMedia ? "rgba(23, 25, 28, 0.42)" : stylePack.colors.ink,
        }}
      >
        <StaggeredMotion
          transition={{
            opacity: [0, 1],
            y: [34, 0],
            stagger: 8,
            duration: 36,
            easing: "easeOutQuart",
          }}
        >
          <div
            style={{
              width: 136,
              height: 3,
              backgroundColor: stylePack.colors.accent,
              marginBottom: 44,
            }}
          />
          <div
            style={{
              color: stylePack.colors.paper,
              fontFamily: stylePack.fonts.display,
              fontSize: 96,
              lineHeight: 1.02,
            }}
          >
            {title}
          </div>
          <div
            style={{
              marginTop: 30,
              color: stylePack.colors.signal,
              fontFamily: stylePack.fonts.mono,
              fontSize: 24,
            }}
          >
            {caption}
          </div>
          <div
            style={{
              marginTop: 22,
              color: "rgba(241,238,231,0.42)",
              fontFamily: stylePack.fonts.mono,
              fontSize: 16,
              letterSpacing: 2.2,
              textTransform: "uppercase",
            }}
          >
            {purpose}
          </div>
        </StaggeredMotion>
      </AbsoluteFill>
      <div
        style={{
          position: "absolute",
          left: `${sweep}%`,
          top: 0,
          bottom: 0,
          width: 2,
          backgroundColor: stylePack.colors.signal,
          opacity: 0.35,
          boxShadow: `0 0 38px ${stylePack.colors.signal}`,
        }}
      />
    </EditorialFrame>
  );
};
