import {AbsoluteFill} from "remotion";
import {assetSource, firstText, textItems} from "../../documentary/visuals/shared";
import {MemoryTile, StoryAtmosphere, StoryFrame, type StoryPatternProps} from "./shared";

export const StoryMontage = ({scene, assets, stylePack}: StoryPatternProps) => {
  const images = assets.filter((asset) => asset.src).map((asset) => assetSource(asset.src as string));
  const title = firstText(scene.props, ["title", "caption"], "Fragments of the story");
  const items = textItems(scene.props.items, ["Before the turn", "The choice", "What remained"]);
  return (
    <StoryFrame stylePack={stylePack}>
      <StoryAtmosphere stylePack={stylePack} glow={0.28} />
      <AbsoluteFill style={{padding: "82px 96px"}}>
        <div style={{display: "grid", gridTemplateColumns: "1.1fr 0.9fr", gap: 42, height: "100%"}}>
          <div style={{display: "grid", gridTemplateColumns: "1fr 1fr", gap: 18}}>
            {(images.length ? images : []).slice(0, 4).map((src, index) => (
              <MemoryTile key={`${src}-${index}`} src={src} index={index} stylePack={stylePack} />
            ))}
          </div>
          <div style={{display: "flex", flexDirection: "column", justifyContent: "center"}}>
            <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 20, letterSpacing: 2.4, textTransform: "uppercase"}}>
              Memory Fragments
            </div>
            <div style={{color: stylePack.colors.paper, fontFamily: stylePack.fonts.display, fontSize: 72, lineHeight: 1.04, marginTop: 24}}>
              {title}
            </div>
            <div style={{marginTop: 34}}>
              {items.slice(0, 3).map((item, index) => (
                <div key={item} style={{display: "grid", gridTemplateColumns: "32px 1fr", gap: 16, color: "rgba(244,234,220,0.84)", fontFamily: stylePack.fonts.body, fontSize: 26, lineHeight: 1.2, marginBottom: 18}}>
                  <span style={{color: stylePack.colors.accent, fontFamily: stylePack.fonts.mono}}>{index + 1}</span>
                  <span>{item}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </AbsoluteFill>
    </StoryFrame>
  );
};
