import {AbsoluteFill, Easing, Img, interpolate, useCurrentFrame} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import type {PatternComponent, VisualComponentContract} from "../../../registry/types";
import {assetSource, EditorialFrame, firstText, textItems} from "./shared";

const pin = (stylePack: Parameters<PatternComponent>[0]["stylePack"]) => ({
  width: 18,
  height: 18,
  borderRadius: 18,
  backgroundColor: stylePack.colors.signal,
  boxShadow: `0 0 22px ${stylePack.colors.signal}88`,
});

export const ProductionEvidenceWall: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const title = firstText(scene.props, ["title", "caption"], "What The Scene Needs To Prove");
  const notes = textItems(scene.props.items, [
    "A visual anchor with texture",
    "A short argument on screen",
    "A motion pattern worth watching",
  ]);
  const media = assets.filter((asset) => asset.src).slice(0, 3);
  const reveal = interpolate(frame, [0, 42], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const sweep = interpolate(frame, [18, 78], [-24, 108], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <EditorialFrame stylePack={stylePack}>
      <AbsoluteFill style={{background: `linear-gradient(135deg, ${stylePack.colors.ink}, #0c1013 58%, #191311)`}} />
      <AbsoluteFill style={{opacity: 0.16, transform: `scale(${1.02 + reveal * 0.04})`}}>
        <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
      </AbsoluteFill>
      <AbsoluteFill
        style={{
          backgroundImage: `linear-gradient(${stylePack.colors.paper}12 1px, transparent 1px), linear-gradient(90deg, ${stylePack.colors.paper}10 1px, transparent 1px)`,
          backgroundSize: "72px 72px",
          opacity: 0.3,
        }}
      />
      <AbsoluteFill style={{padding: "74px 92px"}}>
        <div style={{display: "grid", gridTemplateColumns: "1.05fr 0.95fr", gap: 54, height: "100%"}}>
          <div style={{position: "relative"}}>
            <EvidencePhoto
              src={media[0]?.src}
              stylePack={stylePack}
              index={0}
              left={34}
              top={18}
              width={640}
              height={430}
              rotate={-4}
            />
            <EvidencePhoto
              src={media[1]?.src ?? media[0]?.src}
              stylePack={stylePack}
              index={1}
              left={390}
              top={310}
              width={520}
              height={350}
              rotate={5}
            />
            <EvidencePhoto
              src={media[2]?.src ?? media[0]?.src}
              stylePack={stylePack}
              index={2}
              left={102}
              top={604}
              width={430}
              height={260}
              rotate={-2}
            />
            <Connector stylePack={stylePack} left={420} top={260} width={360} rotate={18} delay={16} />
            <Connector stylePack={stylePack} left={346} top={560} width={310} rotate={-24} delay={28} />
          </div>

          <div style={{display: "flex", flexDirection: "column", justifyContent: "center"}}>
            <div
              style={{
                color: stylePack.colors.signal,
                fontFamily: stylePack.fonts.mono,
                fontSize: 22,
                fontWeight: 800,
                letterSpacing: 2.4,
                textTransform: "uppercase",
              }}
            >
              Evidence Wall
            </div>
            <div
              style={{
                color: stylePack.colors.paper,
                fontFamily: stylePack.fonts.display,
                fontSize: 86,
                fontWeight: 800,
                lineHeight: 0.98,
                marginTop: 24,
                opacity: reveal,
                textShadow: "0 16px 48px rgba(0,0,0,0.68)",
                transform: `translateY(${(1 - reveal) * 24}px)`,
              }}
            >
              {title}
            </div>
            <div style={{display: "grid", gap: 16, marginTop: 36}}>
              {notes.slice(0, 4).map((note, index) => {
                const itemReveal = interpolate(frame, [24 + index * 8, 54 + index * 8], [0, 1], {
                  easing: Easing.bezier(0.16, 1, 0.3, 1),
                  extrapolateLeft: "clamp",
                  extrapolateRight: "clamp",
                });
                return (
                  <div
                    key={note}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "56px 1fr",
                      gap: 18,
                      opacity: itemReveal,
                      transform: `translateX(${(1 - itemReveal) * 22}px)`,
                    }}
                  >
                    <div style={{color: stylePack.colors.accent, fontFamily: stylePack.fonts.mono, fontSize: 24, fontWeight: 900}}>
                      {String(index + 1).padStart(2, "0")}
                    </div>
                    <div style={{color: "rgba(243,239,230,0.86)", fontFamily: stylePack.fonts.body, fontSize: 30, lineHeight: 1.2}}>
                      {note}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </AbsoluteFill>
      <AbsoluteFill
        style={{
          background: `linear-gradient(90deg, transparent ${sweep}%, ${stylePack.colors.signal}22 ${sweep + 6}%, transparent ${sweep + 14}%)`,
          mixBlendMode: "screen",
        }}
      />
    </EditorialFrame>
  );
};

const EvidencePhoto = ({
  src,
  stylePack,
  index,
  left,
  top,
  width,
  height,
  rotate,
}: {
  src?: string;
  stylePack: Parameters<PatternComponent>[0]["stylePack"];
  index: number;
  left: number;
  top: number;
  width: number;
  height: number;
  rotate: number;
}) => {
  const frame = useCurrentFrame();
  const reveal = interpolate(frame, [10 + index * 8, 44 + index * 8], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div
      style={{
        position: "absolute",
        left,
        top,
        width,
        height,
        background: stylePack.colors.paper,
        boxShadow: "0 24px 80px rgba(0,0,0,0.46)",
        opacity: reveal,
        padding: 18,
        transform: `translateY(${(1 - reveal) * 34}px) rotate(${rotate}deg)`,
      }}
    >
      {src ? (
        <Img src={assetSource(src)} style={{width: "100%", height: "100%", objectFit: "cover", filter: "contrast(1.05) saturate(0.86)"}} />
      ) : (
        <div style={{width: "100%", height: "100%", background: `linear-gradient(135deg, ${stylePack.colors.cool}, ${stylePack.colors.ink})`}} />
      )}
      <div style={{position: "absolute", left: 24, top: 24, ...pin(stylePack)}} />
      <div style={{position: "absolute", right: 22, bottom: 18, color: stylePack.colors.ink, fontFamily: stylePack.fonts.mono, fontSize: 18, fontWeight: 800}}>
        EXHIBIT {index + 1}
      </div>
    </div>
  );
};

const Connector = ({
  stylePack,
  left,
  top,
  width,
  rotate,
  delay,
}: {
  stylePack: Parameters<PatternComponent>[0]["stylePack"];
  left: number;
  top: number;
  width: number;
  rotate: number;
  delay: number;
}) => {
  const frame = useCurrentFrame();
  const reveal = interpolate(frame, [delay, delay + 34], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div
      style={{
        position: "absolute",
        left,
        top,
        width: width * reveal,
        height: 3,
        background: `linear-gradient(90deg, ${stylePack.colors.signal}, ${stylePack.colors.accent})`,
        boxShadow: `0 0 18px ${stylePack.colors.signal}66`,
        transform: `rotate(${rotate}deg)`,
        transformOrigin: "left center",
      }}
    />
  );
};

export const productionEvidenceWallContract: VisualComponentContract = {
  id: "cinematic_3d_board",
  label: "Production Evidence Wall",
  purpose: "Stage a documentary argument as pinned evidence, connected clues, and a clear thesis.",
  variants: ["evidence_board", "case_wall", "investigation_wall", "spatial_case_wall"],
  requiredProps: [],
  optionalProps: ["title", "caption", "items"],
  supportedAssetKinds: ["still", "motion", "video"],
  previewFrames: [48, 86],
  quality: {textSafeArea: "title-safe", motionSafety: "intense", minimumContrast: "normal", requiresMedia: true},
};
