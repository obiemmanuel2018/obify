import {AbsoluteFill} from "remotion";
import {SceneMedia} from "../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
import {EditorialFrame, firstText, useEditorialEntrance} from "./shared";

export const ChapterCard = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const enter = useEditorialEntrance();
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
        <div
          style={{
            width: 120,
            height: 3,
            backgroundColor: stylePack.colors.accent,
            marginBottom: 42,
            transform: `scaleX(${enter})`,
            transformOrigin: "left center",
          }}
        />
        <div
          style={{
            color: stylePack.colors.paper,
            fontFamily: stylePack.fonts.display,
            fontSize: 92,
            lineHeight: 1.02,
            opacity: enter,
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
            opacity: enter,
          }}
        >
          {caption}
        </div>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
