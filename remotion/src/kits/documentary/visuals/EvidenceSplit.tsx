import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import {AnimatedText, StaggeredMotion} from "remotion-bits";
import {SceneMedia} from "../../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../../schema";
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
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const heading = firstText(scene.props, ["title", "caption"], "DOCUMENTARY FILE");
  const items = textItems(scene.props.items, [
    "One visual record anchors the claim.",
    "The context changes how the moment reads.",
    "The detail worth watching is easy to miss.",
  ]);
  const panelReveal = interpolate(frame, [0, 34], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const scan = interpolate(frame, [22, Math.max(60, durationInFrames - 18)], [-12, 112], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const redline = interpolate(frame, [18, 62], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{padding: 78, backgroundColor: stylePack.colors.paper}}>
        <AbsoluteFill
          style={{
            opacity: 0.1,
            backgroundImage: `linear-gradient(${stylePack.colors.ink} 1px, transparent 1px), linear-gradient(90deg, ${stylePack.colors.ink} 1px, transparent 1px)`,
            backgroundSize: "72px 72px",
          }}
        />
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "0.9fr 1.1fr",
            gap: 34,
            height: "100%",
            opacity: panelReveal,
            transform: `translateY(${24 - panelReveal * 24}px)`,
          }}
        >
          <div
            style={{
              position: "relative",
              backgroundColor: stylePack.colors.ink,
              overflow: "hidden",
              boxShadow: "0 28px 70px rgba(0,0,0,0.28)",
            }}
          >
            <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
            <AbsoluteFill
              style={{
                top: `${scan}%`,
                height: 3,
                backgroundColor: stylePack.colors.signal,
                boxShadow: `0 0 32px ${stylePack.colors.signal}`,
                opacity: 0.56,
              }}
            />
            <div
              style={{
                position: "absolute",
                left: 42,
                top: 42,
                width: 180,
                height: 132,
                borderTop: `5px solid ${stylePack.colors.accent}`,
                borderLeft: `5px solid ${stylePack.colors.accent}`,
                opacity: redline,
                transform: `scale(${0.92 + redline * 0.08})`,
              }}
            />
          </div>
          <div
            style={{
              borderLeft: `4px solid ${stylePack.colors.accent}`,
              padding: "28px 0 28px 44px",
              color: stylePack.colors.ink,
              display: "flex",
              flexDirection: "column",
              justifyContent: "center",
              background:
                "linear-gradient(90deg, rgba(255,255,255,0.52), rgba(255,255,255,0))",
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
                    paddingBottom: 20,
                    borderBottom: index === items.length - 1 ? "none" : "1px solid rgba(23,25,28,0.16)",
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
