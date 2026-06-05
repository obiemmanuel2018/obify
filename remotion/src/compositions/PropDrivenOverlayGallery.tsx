import type {CSSProperties} from "react";
import {AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame} from "remotion";
import {PresentationLayoutLayer} from "../components/PresentationLayoutLayer";
import type {LayoutElement, LayoutZone, ResolvedScene, SceneLayoutPlan, StylePack} from "../schema";

type GalleryCase = {
  id: string;
  title: string;
  asset: string;
  crop: {x: number; y: number};
  scene: ResolvedScene;
  layout: SceneLayoutPlan;
};

const stylePack: StylePack = {
  id: "news_editorial",
  fonts: {
    display: "Georgia",
    body: "Arial",
    mono: "Courier New",
  },
  colors: {
    ink: "#111418",
    paper: "#f5f7fa",
    accent: "#cc2936",
    signal: "#2f80ed",
    cool: "#455a64",
  },
};

const zones: LayoutZone[] = [
  {id: "source_tag", x: 96, y: 760, width: 980, height: 170, role: "source"},
  {id: "top_right", x: 1060, y: 96, width: 760, height: 300, role: "callout"},
  {id: "right_rail", x: 960, y: 160, width: 860, height: 580, role: "rail"},
  {id: "lower_right", x: 1060, y: 650, width: 760, height: 300, role: "callout"},
];

const cases: GalleryCase[] = [
  {
    id: "01",
    title: "Source Proof",
    asset: "preview-assets/real-news/hardware-detail.png",
    crop: {x: 0, y: 420},
    scene: scene("source-demo"),
    layout: layout("source-demo", [
      element("source-demo-source", "source", "source_lower_third", "source_tag", {
        source: "Commerce/BIS guidance",
        context: "Reuters and Al Jazeera reporting",
        date: "Today",
      }),
    ]),
  },
  {
    id: "02",
    title: "Verified Fact",
    asset: "preview-assets/real-news/chip-macro.png",
    crop: {x: 680, y: 20},
    scene: scene("fact-demo"),
    layout: layout("fact-demo", [
      element("fact-demo-claim", "claim", "fact_card", "top_right", {
        value: "73%",
        label: "of the earlier account depends on one disputed sequence",
        source: "Verified dossier",
      }),
    ]),
  },
  {
    id: "03",
    title: "Chart Read",
    asset: "preview-assets/real-news/chip-macro.png",
    crop: {x: 700, y: 60},
    scene: scene("chart-demo"),
    layout: layout("chart-demo", [
      element("chart-demo-series", "market", "simple_chart", "right_rail", {
        title: "Reported references by source",
        items: ["Witness: 42", "Archive: 73", "Court: 58", "Policy: 31"],
        source: "Preview data",
      }),
    ]),
  },
  {
    id: "04",
    title: "Comparison",
    asset: "preview-assets/real-news/hardware-detail.png",
    crop: {x: 700, y: 80},
    scene: scene("comparison-demo"),
    layout: layout("comparison-demo", [
      element("comparison-demo-change", "change", "comparison_card", "right_rail", {
        title: "What changed",
        items: [
          "Earlier: route described as longer",
          "Latest: document places witness nearby",
        ],
      }),
    ]),
  },
  {
    id: "05",
    title: "Map Label",
    asset: "preview-assets/real-news/route-map.png",
    crop: {x: 700, y: 0},
    scene: scene("map-demo"),
    layout: layout("map-demo", [
      element("map-demo-location", "route", "map_focus", "top_right", {
        location: "Northern access road",
        caption: "Route under review",
      }),
    ]),
  },
];

export const PropDrivenOverlayGallery = () => {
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
          <div style={kickerStyle}>PHASE 24M</div>
          <h1 style={titleStyle}>Prop-Driven Overlay QA</h1>
        </div>
        <p style={introStyle}>
          Renderer contract overlays from shaped props: source, fact, chart, comparison, and map.
        </p>
      </header>
      <div
        style={{
          ...gridStyle,
          opacity: reveal,
          transform: `translateY(${interpolate(reveal, [0, 1], [18, 0])}px)`,
        }}
      >
        {cases.map((item, index) => (
          <GalleryTile key={item.id} item={item} index={index} />
        ))}
      </div>
    </AbsoluteFill>
  );
};

const GalleryTile = ({item, index}: {item: GalleryCase; index: number}) => {
  const frame = useCurrentFrame();
  const scale = 0.46;
  const local = frame - index * 4;
  const reveal = interpolate(local, [0, 20], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const pan = interpolate(local, [0, 150], [-8, 10], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <section
      style={{
        ...tileStyle,
        opacity: reveal,
        transform: `translateY(${interpolate(reveal, [0, 1], [14, 0])}px)`,
      }}
    >
      <div style={previewFrameStyle}>
        <div
          style={{
            ...scaledSceneStyle,
            left: -item.crop.x * scale,
            top: -item.crop.y * scale,
            transform: `scale(${scale})`,
          }}
        >
          <AbsoluteFill style={{backgroundColor: stylePack.colors.ink}}>
            <Img
              src={staticFile(item.asset)}
              style={{
                position: "absolute",
                inset: -32,
                width: "calc(100% + 64px)",
                height: "calc(100% + 64px)",
                objectFit: "cover",
                transform: `translateX(${pan}px) scale(1.04)`,
                filter: "brightness(0.82) saturate(0.9)",
              }}
            />
            <AbsoluteFill style={{background: "linear-gradient(90deg, rgba(0,0,0,0.22), transparent 46%, rgba(0,0,0,0.36)), linear-gradient(0deg, rgba(0,0,0,0.56), transparent 48%)"}} />
            <PresentationLayoutLayer scene={item.scene} layout={item.layout} stylePack={stylePack} />
          </AbsoluteFill>
        </div>
      </div>
      <footer style={tileFooterStyle}>
        <span style={idStyle}>{item.id}</span>
        <strong>{item.title}</strong>
      </footer>
    </section>
  );
};

function scene(sceneId: string): ResolvedScene {
  return {
    sceneId,
    pattern: "full_frame_visual",
    variant: "prop_contract_preview",
    intensity: "medium",
    props: {},
    metadata: {purpose: "Preview prop-driven layout overlays"},
  };
}

function layout(sceneId: string, elements: LayoutElement[]): SceneLayoutPlan {
  return {
    version: 1,
    width: 1920,
    height: 1080,
    scene_id: sceneId,
    zones,
    elements,
    deferred_job_ids: [],
    metadata: {compiler: "layout-v1", preview: "prop-driven-overlay-gallery"},
  };
}

function element(
  id: string,
  jobId: string,
  component: LayoutElement["component"],
  zoneId: string,
  props: Record<string, unknown>,
): LayoutElement {
  return {
    id,
    scene_id: id.split("-demo-")[0] + "-demo",
    job_id: jobId,
    component,
    zone_id: zoneId,
    props,
    truncated: false,
    metadata: {
      job_type: jobId,
      decision_reason: "within_density_limit",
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
  filter: "blur(28px) brightness(0.24) saturate(0.78)",
};

const gradeStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  background: "linear-gradient(180deg, rgba(7,9,13,0.54), rgba(7,9,13,0.96))",
};

const headerStyle: CSSProperties = {
  position: "absolute",
  left: 64,
  right: 64,
  top: 42,
  display: "grid",
  gridTemplateColumns: "1fr 560px",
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
  minHeight: 0,
  display: "grid",
  gridTemplateRows: "1fr 52px",
  border: "1px solid rgba(245,247,250,0.14)",
  background: "rgba(10,12,15,0.58)",
  overflow: "hidden",
};

const previewFrameStyle: CSSProperties = {
  position: "relative",
  overflow: "hidden",
  background: "#111418",
};

const scaledSceneStyle: CSSProperties = {
  position: "absolute",
  left: 0,
  top: 0,
  width: 1920,
  height: 1080,
  transformOrigin: "top left",
};

const tileFooterStyle: CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: 12,
  padding: "0 16px",
  color: "#f5f7fa",
  fontSize: 17,
};

const idStyle: CSSProperties = {
  display: "grid",
  placeItems: "center",
  width: 32,
  height: 28,
  color: "#cc2936",
  borderLeft: "3px solid #cc2936",
  background: "rgba(255,255,255,0.06)",
  fontWeight: 850,
};
