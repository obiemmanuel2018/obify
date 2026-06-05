import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import {SceneMedia} from "../../../components/SceneMedia";
import type {PatternComponent, VisualComponentContract} from "../../../registry/types";
import {firstText, textItems} from "../../documentary/visuals/shared";

export const MemoryBoard: PatternComponent = ({scene, assets, stylePack}) => {
  const frame = useCurrentFrame();
  const title = firstText(scene.props, ["title", "caption"], "Fragments returned out of order");
  const fragments = textItems(scene.props.items, [
    "The letter on the table",
    "The road outside",
    "The last thing she heard",
  ]);
  const reveal = interpolate(frame, [0, 42], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{backgroundColor: stylePack.colors.ink, color: stylePack.colors.paper, overflow: "hidden"}}>
      <AbsoluteFill style={{opacity: 0.2, filter: "blur(3px) saturate(0.76)", transform: `scale(${1.03 + reveal * 0.03})`}}>
        <SceneMedia assets={assets} stylePack={stylePack} fit="cover" />
      </AbsoluteFill>
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at 22% 34%, ${stylePack.colors.accent}44, transparent 30%), radial-gradient(circle at 72% 62%, ${stylePack.colors.cool}44, transparent 32%), linear-gradient(180deg, rgba(0,0,0,0.2), rgba(0,0,0,0.78))`,
        }}
      />
      <AbsoluteFill style={{padding: "78px 96px"}}>
        <div style={{display: "grid", gridTemplateColumns: "0.92fr 1.08fr", gap: 58, height: "100%"}}>
          <div style={{display: "flex", flexDirection: "column", justifyContent: "center"}}>
            <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 20, letterSpacing: 2.4, textTransform: "uppercase"}}>
              Memory Board
            </div>
            <div
              style={{
                fontFamily: stylePack.fonts.display,
                fontSize: 86,
                lineHeight: 1.02,
                marginTop: 24,
                opacity: reveal,
                textShadow: "0 16px 44px rgba(0,0,0,0.7)",
                transform: `translateY(${(1 - reveal) * 26}px)`,
              }}
            >
              {title}
            </div>
          </div>

          <div style={{position: "relative"}}>
            {fragments.slice(0, 5).map((fragment, index) => (
              <MemoryFragment key={`${fragment}-${index}`} fragment={fragment} index={index} stylePack={stylePack} />
            ))}
          </div>
        </div>
      </AbsoluteFill>
      <AbsoluteFill
        style={{
          opacity: 0.08,
          backgroundImage: `repeating-linear-gradient(0deg, ${stylePack.colors.paper} 0 1px, transparent 1px 9px)`,
          mixBlendMode: "screen",
        }}
      />
    </AbsoluteFill>
  );
};

const positions = [
  {left: 20, top: 70, width: 560, rotate: -3},
  {left: 280, top: 248, width: 590, rotate: 2},
  {left: 88, top: 452, width: 520, rotate: -1},
  {left: 386, top: 640, width: 470, rotate: 4},
  {left: 26, top: 742, width: 430, rotate: -4},
];

const MemoryFragment = ({
  fragment,
  index,
  stylePack,
}: {
  fragment: string;
  index: number;
  stylePack: Parameters<PatternComponent>[0]["stylePack"];
}) => {
  const frame = useCurrentFrame();
  const position = positions[index] ?? positions[0];
  const reveal = interpolate(frame, [18 + index * 9, 56 + index * 9], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div
      style={{
        position: "absolute",
        left: position.left,
        top: position.top,
        width: position.width,
        background: "rgba(243,239,230,0.92)",
        boxShadow: "0 20px 72px rgba(0,0,0,0.42)",
        color: stylePack.colors.ink,
        opacity: reveal,
        padding: "28px 34px",
        transform: `translateY(${(1 - reveal) * 38}px) rotate(${position.rotate}deg)`,
      }}
    >
      <div style={{color: stylePack.colors.accent, fontFamily: stylePack.fonts.mono, fontSize: 18, fontWeight: 900, letterSpacing: 1.4, textTransform: "uppercase"}}>
        Memory {String(index + 1).padStart(2, "0")}
      </div>
      <div style={{fontFamily: stylePack.fonts.display, fontSize: 38, lineHeight: 1.08, marginTop: 12}}>
        {fragment}
      </div>
    </div>
  );
};

export const memoryBoardContract: VisualComponentContract = {
  id: "montage_grid",
  label: "Memory Board",
  purpose: "Arrange emotional fragments as tactile story cards that appear out of order.",
  variants: ["memory_fragments", "fragment_board", "emotional_contact_sheet", "recalled_details"],
  requiredProps: ["items"],
  optionalProps: ["title", "caption"],
  supportedAssetKinds: ["still", "motion", "video"],
  previewFrames: [36, 84],
  quality: {textSafeArea: "title-safe", motionSafety: "moderate", minimumContrast: "normal", requiresMedia: false},
};
