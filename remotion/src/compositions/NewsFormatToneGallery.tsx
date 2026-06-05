import type {CSSProperties} from "react";
import {AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame} from "remotion";
import {PresentationLayoutLayer} from "../components/PresentationLayoutLayer";
import type {LayoutElement, LayoutZone, ResolvedScene, SceneLayoutPlan, StylePack} from "../schema";
import type {NewsFormatTone} from "../kits/news/styleTokens";

type ToneCase = {
  id: string;
  tone: NewsFormatTone;
  title: string;
  asset: string;
  accent: string;
  signal: string;
  element: LayoutElement;
};

const zones: LayoutZone[] = [
  {id: "headline", x: 96, y: 650, width: 940, height: 240, role: "primary"},
  {id: "center_panel", x: 710, y: 250, width: 900, height: 440, role: "rail"},
  {id: "right_panel", x: 1050, y: 140, width: 760, height: 420, role: "callout"},
  {id: "source", x: 96, y: 760, width: 1000, height: 170, role: "source"},
];

const cases: ToneCase[] = [ 
  {
    id: "01",
    tone: "general",
    title: "General News",
    asset: "preview-assets/real-news/route-map.png",
    accent: "#cc2936",
    signal: "#2f80ed",
    element: element("general-headline", "headline_card", "headline", {
      title: "Control Follows the Company",
      caption: "US AI-chip controls",
    }),
  },
  {
    id: "02",
    tone: "finance",
    title: "Finance",
    asset: "preview-assets/real-news/chip-macro.png",
    accent: "#2aa36b",
    signal: "#f0b94a",
    element: element("finance-chart", "simple_chart", "right_panel", {
      title: "Revenue sensitivity by exposure",
      items: ["Licensing: 72", "Supply: 58", "Margin: 41", "Demand: 64"],
      source: "Market desk",
    }),
  },
  {
    id: "03",
    tone: "macro",
    title: "Macro / Economy",
    asset: "preview-assets/real-news/route-map.png",
    accent: "#c7892b",
    signal: "#67b7dc",
    element: element("macro-comparison", "comparison_card", "center_panel", {
      title: "Policy path changed",
      items: [
        "Earlier: broad framework expected",
        "Latest: targeted licensing still drives trade behavior",
      ],
    }),
  },
  {
    id: "04",
    tone: "tech",
    title: "Tech Report",
    asset: "preview-assets/real-news/hardware-detail.png",
    accent: "#20a7c8",
    signal: "#9fd356",
    element: element("tech-fact", "fact_card", "right_panel", {
      value: "NPU tier",
      label: "feature class now determines review risk",
      source: "Product dossier",
    }),
  },
  {
    id: "05",
    tone: "review",
    title: "Tech Review",
    asset: "preview-assets/real-news/hardware-detail.png",
    accent: "#a96bf0",
    signal: "#49c6a5",
    element: element("review-source", "source_lower_third", "source", {
      source: "Hands-on notes and vendor briefing",
      context: "Performance claims separated from verified behavior",
    }),
  },
];

export const NewsFormatToneGallery = () => {
  const frame = useCurrentFrame();
  const reveal = interpolate(frame, [0, 28], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={rootStyle}>
      <Img src={staticFile("preview-assets/real-news/chip-macro.png")} style={backdropStyle} />
      <div style={gradeStyle} />
      <header style={headerStyle}>
        <div>
          <div style={kickerStyle}>PHASE 24R</div>
          <h1 style={titleStyle}>News Format Tone Fixtures</h1>
        </div>
        <p style={introStyle}>
          One component stock, five channel tones. Generated visuals remain primary; tokens shift typography, panel strength, and emphasis.
        </p>
      </header>
      <div
        style={{
          ...gridStyle,
          opacity: reveal,
          transform: `translateY(${interpolate(reveal, [0, 1], [16, 0])}px)`,
        }}
      >
        {cases.map((item, index) => (
          <ToneTile key={item.id} item={item} index={index} />
        ))}
      </div>
    </AbsoluteFill>
  );
};

const ToneTile = ({item, index}: {item: ToneCase; index: number}) => {
  const frame = useCurrentFrame();
  const local = frame - index * 5;
  const reveal = interpolate(local, [0, 24], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const stylePack = stylePackFor(item);
  const scene = sceneFor(item);
  const layout = layoutFor(scene.sceneId, item.element);

  return (
    <section
      style={{
        ...tileStyle,
        opacity: reveal,
        transform: `translateY(${interpolate(reveal, [0, 1], [12, 0])}px)`,
      }}
    >
      <div style={sceneFrameStyle}>
        <div style={scaledSceneStyle}>
          <AbsoluteFill style={{backgroundColor: stylePack.colors.ink}}>
            <Img src={staticFile(item.asset)} style={assetStyle} />
            <AbsoluteFill style={visualGradeStyle} />
            <PresentationLayoutLayer scene={scene} layout={layout} stylePack={stylePack} />
          </AbsoluteFill>
        </div>
      </div>
      <footer style={footerStyle}>
        <span style={{...idStyle, color: item.accent}}>{item.id}</span>
        <div>
          <strong style={toneTitleStyle}>{item.title}</strong>
          <span style={toneMetaStyle}>{item.tone}</span>
        </div>
      </footer>
    </section>
  );
};

const stylePackFor = (item: ToneCase): StylePack => ({
  id: `news_${item.tone}`,
  fonts: {
    display: "Georgia",
    body: "Arial",
    mono: "Courier New",
  },
  colors: {
    ink: "#111418",
    paper: "#f5f7fa",
    accent: item.accent,
    signal: item.signal,
    cool: "#52616b",
  },
});

const sceneFor = (item: ToneCase): ResolvedScene => ({
  sceneId: `${item.tone}-tone`,
  pattern: "full_frame_visual",
  variant: `${item.tone}_tone_fixture`,
  intensity: "medium",
  props: {},
  metadata: {
    channel_kind: item.tone,
    content_profile: item.tone,
    purpose: `${item.title} tone fixture`,
  },
});

const layoutFor = (sceneId: string, item: LayoutElement): SceneLayoutPlan => ({
  version: 1,
  width: 1920,
  height: 1080,
  scene_id: sceneId,
  zones,
  elements: [{...item, scene_id: sceneId}],
  deferred_job_ids: [],
  metadata: {compiler: "layout-v1", preview: "news-format-tone-gallery"},
});

function element(
  id: string,
  component: LayoutElement["component"],
  zoneId: string,
  props: Record<string, unknown>,
): LayoutElement {
  return {
    id,
    scene_id: "tone-fixture",
    job_id: id,
    component,
    zone_id: zoneId,
    props,
    truncated: false,
    metadata: {
      job_type: component,
      decision_reason: "tone_fixture",
      props_shaper: "layout-props-v1",
    },
  };
}

const rootStyle: CSSProperties = {
  backgroundColor: "#07090d",
  color: "#f5f7fa",
  fontFamily: '"Segoe UI", Aptos, Inter, Arial, sans-serif',
  overflow: "hidden",
};

const backdropStyle: CSSProperties = {
  position: "absolute",
  inset: -40,
  width: "calc(100% + 80px)",
  height: "calc(100% + 80px)",
  objectFit: "cover",
  filter: "blur(24px) brightness(0.22) saturate(0.8)",
};

const gradeStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  background: "linear-gradient(180deg, rgba(7,9,13,0.48), rgba(7,9,13,0.96))",
};

const headerStyle: CSSProperties = {
  position: "absolute",
  left: 64,
  right: 64,
  top: 42,
  display: "grid",
  gridTemplateColumns: "1fr 680px",
  gap: 40,
  alignItems: "end",
  borderBottom: "1px solid rgba(245,247,250,0.16)",
  paddingBottom: 24,
};

const kickerStyle: CSSProperties = {
  color: "#cc2936",
  fontSize: 13,
  fontWeight: 850,
};

const titleStyle: CSSProperties = {
  margin: "8px 0 0",
  fontSize: 44,
  lineHeight: 1.02,
  fontWeight: 760,
};

const introStyle: CSSProperties = {
  margin: 0,
  color: "rgba(245,247,250,0.74)",
  fontSize: 18,
  lineHeight: 1.42,
};

const gridStyle: CSSProperties = {
  position: "absolute",
  left: 64,
  right: 64,
  top: 176,
  bottom: 54,
  display: "grid",
  gridTemplateColumns: "repeat(3, 1fr)",
  gridTemplateRows: "repeat(2, 1fr)",
  gap: 18,
};

const tileStyle: CSSProperties = {
  display: "grid",
  gridTemplateRows: "1fr 78px",
  minHeight: 0,
  border: "1px solid rgba(245,247,250,0.14)",
  background: "rgba(8,11,15,0.82)",
  overflow: "hidden",
};

const sceneFrameStyle: CSSProperties = {
  position: "relative",
  overflow: "hidden",
};

const scaledSceneStyle: CSSProperties = {
  position: "absolute",
  left: 0,
  top: 0,
  width: 1920,
  height: 1080,
  transform: "scale(0.306)",
  transformOrigin: "top left",
};

const assetStyle: CSSProperties = {
  position: "absolute",
  inset: -20,
  width: "calc(100% + 40px)",
  height: "calc(100% + 40px)",
  objectFit: "cover",
  filter: "brightness(0.92) saturate(0.92)",
};

const visualGradeStyle: CSSProperties = {
  background: "linear-gradient(90deg, rgba(0,0,0,0.18), transparent 48%, rgba(0,0,0,0.28)), linear-gradient(0deg, rgba(0,0,0,0.52), transparent 46%, rgba(0,0,0,0.16))",
};

const footerStyle: CSSProperties = {
  display: "grid",
  gridTemplateColumns: "54px 1fr",
  gap: 14,
  alignItems: "center",
  padding: "14px 16px",
  background: "rgba(8,11,15,0.96)",
  borderTop: "1px solid rgba(245,247,250,0.14)",
};

const idStyle: CSSProperties = {
  fontSize: 25,
  fontWeight: 850,
};

const toneTitleStyle: CSSProperties = {
  display: "block",
  fontSize: 20,
  lineHeight: 1.1,
};

const toneMetaStyle: CSSProperties = {
  display: "block",
  marginTop: 5,
  color: "rgba(245,247,250,0.58)",
  fontSize: 13,
  textTransform: "uppercase",
};
