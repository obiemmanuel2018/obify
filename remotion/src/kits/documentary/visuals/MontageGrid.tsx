import {AbsoluteFill} from "remotion";
import {ScrollingColumns, StaggeredMotion} from "remotion-bits";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, assetSource, firstText} from "./shared";

export const MontageGrid = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const images = assets.filter((asset) => asset.src).map((asset) => assetSource(asset.src as string));
  const plates = images.length > 0 ? images : [];
  const title = firstText(scene.props, ["title", "caption"], "THE RECORD IN FRAGMENTS");

  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{backgroundColor: stylePack.colors.ink}}>
        {plates.length > 0 ? (
          <ScrollingColumns
            columns={[
              {images: plates, speed: 18, direction: "up"},
              {images: [...plates].reverse(), speed: 12, direction: "down"},
              {images: plates, speed: 15, direction: "up"},
            ]}
            height={280}
            gap={18}
            columnGap={18}
            imageStyle={{borderRadius: 0, filter: "saturate(0.82) contrast(1.08)"}}
            style={{opacity: 0.56}}
          />
        ) : (
          <AbsoluteFill style={{backgroundColor: stylePack.colors.ink}} />
        )}
        <AbsoluteFill style={{background: "linear-gradient(90deg, rgba(23,25,28,0.92), rgba(23,25,28,0.18))"}} />
        <AbsoluteFill style={{justifyContent: "center", padding: "0 150px", width: "58%"}}>
          <StaggeredMotion
            transition={{
              opacity: [0, 1],
              x: [-34, 0],
              stagger: 7,
              duration: 34,
              easing: "easeOutQuart",
            }}
          >
            <div
              style={{
                color: stylePack.colors.signal,
                fontFamily: stylePack.fonts.mono,
                fontSize: 22,
                marginBottom: 26,
              }}
            >
              VISUAL MONTAGE
            </div>
            <div
              style={{
                color: stylePack.colors.paper,
                fontFamily: stylePack.fonts.display,
                fontSize: 78,
                lineHeight: 1.04,
              }}
            >
              {title}
            </div>
          </StaggeredMotion>
        </AbsoluteFill>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
