import {AbsoluteFill} from "remotion";
import {SceneMedia} from "../../components/SceneMedia";
import type {SceneAsset, ResolvedScene, StylePack} from "../../schema";
import {NewsFrame, NewsPanel, firstText, sourceLine, textItems} from "./shared";

type NewsPatternProps = {
  scene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
};

export const HeadlineCard = ({scene, assets, stylePack}: NewsPatternProps) => {
  const title = firstText(scene.props, ["title", "headline"], "Developing story");
  const caption = firstText(scene.props, ["caption", "context"], "");
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} opacity={0.32} />
      <AbsoluteFill style={{justifyContent: "flex-end", padding: "0 110px 112px"}}>
        <NewsPanel style={{maxWidth: 1460}}>
          <Eyebrow stylePack={stylePack} text="News Brief" />
          <div
            style={{
              marginTop: 24,
              color: stylePack.colors.paper,
              fontFamily: stylePack.fonts.display,
              fontSize: 106,
              fontWeight: 800,
              letterSpacing: -2.8,
              lineHeight: 0.98,
            }}
          >
            {title}
          </div>
          {caption ? <Caption stylePack={stylePack} text={caption} /> : null}
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

export const SourceLowerThird = ({scene, assets, stylePack}: NewsPatternProps) => {
  const source = firstText(scene.props, ["source", "title"], "Source");
  const context = firstText(scene.props, ["context", "caption", "date"], "");
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} />
      <AbsoluteFill style={{justifyContent: "flex-end", padding: "0 84px 78px"}}>
        <NewsPanel
          style={{
            width: 980,
            padding: "22px 28px 24px",
            borderLeft: `8px solid ${stylePack.colors.accent}`,
            background: "rgba(17,20,24,0.9)",
          }}
        >
          <Eyebrow stylePack={stylePack} text="Source" />
          <div style={{fontFamily: stylePack.fonts.display, fontSize: 48, fontWeight: 800}}>
            {source}
          </div>
          {context ? <Caption stylePack={stylePack} text={context} compact /> : null}
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

export const FactCard = ({scene, assets, stylePack}: NewsPatternProps) => {
  const value = firstText(scene.props, ["value"], "0");
  const label = firstText(scene.props, ["label", "title", "caption"], "Reported fact");
  const source = sourceLine(scene.props);
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} opacity={0.2} />
      <AbsoluteFill style={{justifyContent: "center", padding: "0 128px"}}>
        <NewsPanel style={{maxWidth: 1180}}>
          <Eyebrow stylePack={stylePack} text="By The Numbers" />
          <div
            style={{
              color: stylePack.colors.paper,
              fontFamily: stylePack.fonts.display,
              fontSize: 194,
              fontWeight: 900,
              letterSpacing: -6,
              lineHeight: 0.9,
            }}
          >
            {value}
          </div>
          <Caption stylePack={stylePack} text={label} />
          {source ? <SourceTag stylePack={stylePack} text={source} /> : null}
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

export const ComparisonCard = ({scene, assets, stylePack}: NewsPatternProps) => {
  const items = textItems(scene.props).slice(0, 2);
  const left = items[0] ?? firstText(scene.props, ["before", "left"], "Before");
  const right = items[1] ?? firstText(scene.props, ["after", "right"], "Now");
  const title = firstText(scene.props, ["title", "caption"], "What changed");
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} opacity={0.16} />
      <AbsoluteFill style={{justifyContent: "center", padding: "0 108px"}}>
        <NewsPanel>
          <Eyebrow stylePack={stylePack} text="Comparison" />
          <div style={{fontFamily: stylePack.fonts.display, fontSize: 68, fontWeight: 800}}>
            {title}
          </div>
          <div style={{display: "grid", gridTemplateColumns: "1fr 1fr", gap: 18, marginTop: 34}}>
            <ComparisonCell stylePack={stylePack} label="Earlier" text={left} />
            <ComparisonCell stylePack={stylePack} label="Latest" text={right} emphasis />
          </div>
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

export const SimpleChart = ({scene, assets, stylePack}: NewsPatternProps) => {
  const values = numericItems(scene.props);
  const max = Math.max(...values.map((item) => item.value), 1);
  const title = firstText(scene.props, ["title", "caption"], "Reported trend");
  return (
    <NewsFrame stylePack={stylePack}>
      <Backdrop assets={assets} stylePack={stylePack} opacity={0.12} />
      <AbsoluteFill style={{justifyContent: "center", padding: "0 128px"}}>
        <NewsPanel>
          <Eyebrow stylePack={stylePack} text="Data" />
          <div style={{fontFamily: stylePack.fonts.display, fontSize: 62, fontWeight: 800}}>
            {title}
          </div>
          <div style={{display: "flex", alignItems: "flex-end", gap: 28, height: 370, marginTop: 40}}>
            {values.map((item) => (
              <div key={item.label} style={{display: "flex", flex: 1, flexDirection: "column", gap: 10}}>
                <div style={{fontFamily: stylePack.fonts.mono, fontSize: 26}}>{item.value}</div>
                <div
                  style={{
                    height: `${Math.max(12, (item.value / max) * 280)}px`,
                    background: stylePack.colors.signal,
                    borderTop: `8px solid ${stylePack.colors.accent}`,
                  }}
                />
                <div style={{fontFamily: stylePack.fonts.mono, fontSize: 20}}>{item.label}</div>
              </div>
            ))}
          </div>
        </NewsPanel>
      </AbsoluteFill>
    </NewsFrame>
  );
};

const Backdrop = ({
  assets,
  stylePack,
  opacity = 0.42,
}: {
  assets: SceneAsset[];
  stylePack: StylePack;
  opacity?: number;
}) => (
  <AbsoluteFill>
    <AbsoluteFill style={{opacity}}>
      <SceneMedia assets={assets} stylePack={stylePack} />
    </AbsoluteFill>
    <AbsoluteFill style={{background: "linear-gradient(90deg, rgba(17,20,24,0.96), rgba(17,20,24,0.55))"}} />
  </AbsoluteFill>
);

const Eyebrow = ({stylePack, text}: {stylePack: StylePack; text: string}) => (
  <div
    style={{
      color: stylePack.colors.accent,
      fontFamily: stylePack.fonts.mono,
      fontSize: 20,
      fontWeight: 800,
      letterSpacing: 3,
      marginBottom: 14,
      textTransform: "uppercase",
    }}
  >
    {text}
  </div>
);

const Caption = ({stylePack, text, compact = false}: {stylePack: StylePack; text: string; compact?: boolean}) => (
  <div
    style={{
      color: stylePack.colors.paper,
      fontFamily: stylePack.fonts.body,
      fontSize: compact ? 25 : 34,
      lineHeight: 1.2,
      marginTop: compact ? 8 : 22,
      opacity: 0.9,
    }}
  >
    {text}
  </div>
);

const SourceTag = ({stylePack, text}: {stylePack: StylePack; text: string}) => (
  <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 20, marginTop: 28}}>
    SOURCE: {text}
  </div>
);

const ComparisonCell = ({
  stylePack,
  label,
  text,
  emphasis = false,
}: {
  stylePack: StylePack;
  label: string;
  text: string;
  emphasis?: boolean;
}) => (
  <div style={{background: "rgba(245,247,250,0.1)", borderTop: `7px solid ${emphasis ? stylePack.colors.accent : stylePack.colors.cool}`, padding: "28px 30px 34px"}}>
    <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 20, textTransform: "uppercase"}}>{label}</div>
    <div style={{fontFamily: stylePack.fonts.display, fontSize: 48, fontWeight: 800, lineHeight: 1.04, marginTop: 18}}>{text}</div>
  </div>
);

const numericItems = (props: Record<string, unknown>) => {
  const values = Array.isArray(props.values) ? props.values : Array.isArray(props.items) ? props.items : [];
  const parsed = values.flatMap((item, index): {label: string; value: number}[] => {
    if (typeof item === "number" && Number.isFinite(item)) {
      return [{label: String(index + 1), value: item}];
    }
    if (typeof item === "string" && item.trim()) {
      const match = item.match(/^(.*?)(?:\s*[:=]\s*)(-?\d+(?:\.\d+)?)$/);
      return match ? [{label: match[1].trim() || String(index + 1), value: Number(match[2])}] : [];
    }
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      return [];
    }
    const row = item as Record<string, unknown>;
    const value = typeof row.value === "number" ? row.value : Number(row.value);
    if (!Number.isFinite(value)) {
      return [];
    }
    return [{label: firstText(row, ["label"], String(index + 1)), value}];
  });
  return parsed.length > 0 ? parsed.slice(0, 6) : [{label: "Current", value: 1}];
};
