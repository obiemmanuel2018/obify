import {AbsoluteFill} from "remotion";
import {AnimatedText, StaggeredMotion} from "remotion-bits";
import {SceneMedia} from "../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
import {EditorialFrame, firstText, textItems} from "./shared";

export const EvidenceSplit = ({
  scene,
  assets,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const heading = firstText(scene.props, ["title", "caption"], "DOCUMENTARY FILE");
  const items = textItems(scene.props.items, [
    "One visual record anchors the claim.",
    "The context changes how the moment reads.",
    "The detail worth watching is easy to miss.",
  ]);
  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{padding: 78, backgroundColor: stylePack.colors.paper}}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "0.9fr 1.1fr",
            gap: 34,
            height: "100%",
          }}
        >
          <div
            style={{
              position: "relative",
              backgroundColor: stylePack.colors.ink,
              overflow: "hidden",
            }}
          >
            <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
          </div>
          <div
            style={{
              borderLeft: `4px solid ${stylePack.colors.accent}`,
              padding: "28px 0 28px 44px",
              color: stylePack.colors.ink,
              display: "flex",
              flexDirection: "column",
              justifyContent: "center",
            }}
          >
            <AnimatedText
              transition={{
                split: "word",
                splitStagger: 2,
                opacity: [0, 1],
                y: [20, 0],
                duration: 30,
                easing: "easeOutCubic",
              }}
              style={{
                color: stylePack.colors.accent,
                fontFamily: stylePack.fonts.mono,
                fontSize: 24,
              }}
            >
              {heading}
            </AnimatedText>
            <StaggeredMotion
              transition={{
                opacity: [0, 1],
                x: [34, 0],
                stagger: 7,
                delay: 20,
                duration: 34,
                easing: "easeOutQuart",
              }}
              style={{marginTop: 38}}
            >
              {items.map((item, index) => (
                <div
                  key={`${item}-${index}`}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "42px 1fr",
                    gap: 18,
                    alignItems: "start",
                    marginBottom: 24,
                  }}
                >
                  <span
                    style={{
                      color: stylePack.colors.signal,
                      fontFamily: stylePack.fonts.mono,
                      fontSize: 22,
                    }}
                  >
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span
                    style={{
                      fontFamily: stylePack.fonts.display,
                      fontSize: 44,
                      lineHeight: 1.12,
                    }}
                  >
                    {item}
                  </span>
                </div>
              ))}
            </StaggeredMotion>
          </div>
        </div>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
