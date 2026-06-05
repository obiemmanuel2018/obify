import {AbsoluteFill} from "remotion";
import {AnimatedCounter, StaggeredMotion} from "remotion-bits";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
import {EditorialFrame, firstText} from "./shared";

const numberProp = (value: unknown, fallback: number) =>
  typeof value === "number" && Number.isFinite(value) ? value : fallback;

export const DataMoment = ({
  scene,
  stylePack,
}: {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  const label = firstText(scene.props, ["label", "title", "caption"], "THE NUMBER THAT CHANGED THE STORY");
  const value = numberProp(scene.props.value, 100);
  const prefix = firstText(scene.props, ["prefix"], "");
  const postfix = firstText(scene.props, ["postfix", "unit"], "");

  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{backgroundColor: stylePack.colors.paper, color: stylePack.colors.ink, padding: 110}}>
        <StaggeredMotion
          transition={{
            opacity: [0, 1],
            y: [36, 0],
            stagger: 8,
            duration: 36,
            easing: "easeOutQuart",
          }}
          style={{height: "100%", display: "flex", flexDirection: "column", justifyContent: "center"}}
        >
          <div
            style={{
              color: stylePack.colors.accent,
              fontFamily: stylePack.fonts.mono,
              fontSize: 24,
            }}
          >
            DATA MOMENT
          </div>
          <div
            style={{
              marginTop: 30,
              fontFamily: stylePack.fonts.display,
              fontSize: 156,
              lineHeight: 0.98,
              color: stylePack.colors.ink,
            }}
          >
            <AnimatedCounter
              transition={{values: [0, value], duration: 72, easing: "easeOutQuart"}}
              prefix={prefix}
              postfix={postfix}
            />
          </div>
          <div
            style={{
              marginTop: 34,
              maxWidth: 980,
              fontFamily: stylePack.fonts.display,
              fontSize: 52,
              lineHeight: 1.12,
            }}
          >
            {label}
          </div>
        </StaggeredMotion>
      </AbsoluteFill>
    </EditorialFrame>
  );
};
