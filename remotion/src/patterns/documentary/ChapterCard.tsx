import {AbsoluteFill} from "remotion";
import {StaggeredMotion} from "remotion-bits";
import {SceneMedia} from "../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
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
  const titleAsset = assets.find((asset) => asset.kind === "title");
  const title = titleAsset?.text ?? firstText(scene.props, ["title", "chapter"], "Chapter");
  const caption = titleAsset?.caption ?? firstText(scene.props, ["caption"], "A new part of the record");
  const hasMedia = assets.some((asset) => asset.src);
  return (
    <EditorialFrame stylePack={stylePack}>
      {hasMedia ? (
        <AbsoluteFill style={{opacity: 0.18}}>
          <SceneMedia assets={assets} stylePack={stylePack} />
        </AbsoluteFill>
      ) : null}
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
        </StaggeredMotion>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
