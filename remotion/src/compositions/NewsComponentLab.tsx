import type {CSSProperties} from "react";
import {
  AbsoluteFill,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import {StaggeredMotion} from "remotion-bits";

type Tone = "red" | "cyan" | "green" | "amber";

const colors = {
  bg: "#080a0d",
  ink: "#f5f1e8",
  muted: "#b9c0c4",
  dim: "#7f8b90",
  line: "rgba(245,241,232,0.2)",
  panel: "rgba(7,10,13,0.78)",
  panelSolid: "rgba(7,10,13,0.94)",
  red: "#d23b4b",
  cyan: "#1fb6c4",
  green: "#86b86f",
  amber: "#c7a35b",
};

const fonts = {
  body: '"Segoe UI", Aptos, Inter, Arial, sans-serif',
  display: '"Segoe UI Semibold", "Segoe UI", Aptos, Inter, Arial, sans-serif',
  label: '"Segoe UI", Aptos, Inter, Arial, sans-serif',
  numeric: '"Segoe UI", Aptos, Inter, Arial, sans-serif',
};

const story = {
  source: "Al Jazeera report citing Commerce/BIS guidance and Reuters first reporting",
};

const visualAssets = [
  {
    src: "preview-assets/real-news/chip-macro.png",
    label: "Lead generated still",
    note: "Chip control visual",
  },
  {
    src: "preview-assets/real-news/hardware-detail.png",
    label: "Motion candidate",
    note: "Compliance hardware",
  },
  {
    src: "preview-assets/real-news/route-map.png",
    label: "Explainer visual",
    note: "Export route pressure",
  },
];

const callouts = [
  {x: 44, y: 34, label: "Asset", value: "Generated still remains visible", tone: "cyan" as Tone},
  {x: 63, y: 52, label: "Overlay", value: "Only clarifies the scene", tone: "red" as Tone},
  {x: 28, y: 68, label: "Source", value: "Attribution kept on rail", tone: "amber" as Tone},
];

const packageRows = [
  {id: "01", label: "Visual viewport", value: "dominant"},
  {id: "02", label: "Callout layer", value: "minimal"},
  {id: "03", label: "Caption rail", value: "optional"},
  {id: "04", label: "Source rail", value: "persistent"},
  {id: "05", label: "Alt visual strip", value: "reviewable"},
];

const evidence = [
  {label: "Visual", value: "Real generated still"},
  {label: "Component role", value: "Frame and explain"},
  {label: "Channel fit", value: "News / finance / tech"},
  {label: "Rule", value: "Never bury the asset"},
];

export const NewsComponentLab = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const reveal = spring({frame, fps, config: {damping: 20, stiffness: 86}});
  const pan = interpolate(frame, [0, 180], [-18, 18]);
  const pulse = interpolate(frame % 60, [0, 30, 60], [0.55, 1, 0.55]);

  return (
    <AbsoluteFill style={rootStyle}>
      <VisualBackplate pan={pan} />
      <TopRail />
      <main
        style={{
          ...stageStyle,
          opacity: interpolate(reveal, [0, 1], [0.001, 1]),
          transform: `translateY(${interpolate(reveal, [0, 1], [18, 0])}px)`,
        }}
      >
        <VisualViewport pulse={pulse} />
        <EditorialRail />
      </main>
      <SourceRibbon />
    </AbsoluteFill>
  );
};

const VisualBackplate = ({pan}: {pan: number}) => (
  <AbsoluteFill>
    <Img
      src={staticFile(visualAssets[0].src)}
      style={{
        ...backplateImageStyle,
        transform: `translate3d(${pan}px, 0, 0) scale(1.08)`,
      }}
    />
    <div style={backplateGradeStyle} />
  </AbsoluteFill>
);

const TopRail = () => (
  <div style={topRailStyle}>
    <span style={brandStyle}>OBIFY NEWS LAB</span>
    <span style={topRailCopyStyle}>real generated visual integration</span>
    <span style={previewTagStyle}>PHASE 24C</span>
  </div>
);

const VisualViewport = ({pulse}: {pulse: number}) => (
  <section style={viewportShellStyle}>
    <div style={viewportHeaderStyle}>
      <span>{visualAssets[0].label}</span>
      <strong>the asset is the scene, not wallpaper</strong>
    </div>
    <div style={viewportMediaStyle}>
      <Img src={staticFile(visualAssets[0].src)} style={primaryImageStyle} />
      <div style={mediaGradeStyle} />
      <div style={scanGridStyle} />
      {callouts.map((callout) => (
        <Callout key={callout.label} {...callout} pulse={pulse} />
      ))}
    </div>
    <VisualStrip />
  </section>
);

const VisualStrip = () => (
  <div style={visualStripStyle}>
    {visualAssets.map((asset, index) => (
      <div key={asset.src} style={stripItemStyle(index)}>
        <Img src={staticFile(asset.src)} style={stripImageStyle} />
        <div style={stripCopyStyle}>
          <span>{asset.label}</span>
          <strong>{asset.note}</strong>
        </div>
      </div>
    ))}
  </div>
);

const Callout = ({
  x,
  y,
  label,
  value,
  tone,
  pulse,
}: {
  x: number;
  y: number;
  label: string;
  value: string;
  tone: Tone;
  pulse: number;
}) => {
  const color = colors[tone];
  return (
    <div style={{...calloutStyle, left: `${x}%`, top: `${y}%`}}>
      <span style={{...pinStyle, borderColor: color, boxShadow: `0 0 ${12 + pulse * 16}px ${color}`}} />
      <div style={calloutCopyStyle}>
        <span style={{color}}>{label}</span>
        <strong>{value}</strong>
      </div>
    </div>
  );
};

const EditorialRail = () => (
  <aside style={editorialRailStyle}>
    <div style={railSectionStyle}>
      <span style={railKickerStyle}>Design rule</span>
      <div style={railTitleStyle}>Components must guide attention without stealing the report.</div>
    </div>
    <div style={railSectionStyle}>
      <span style={railKickerStyle}>Source context</span>
      <p style={sourceCopyStyle}>{story.source}</p>
    </div>
    <StaggeredMotion transition={{x: [16, 0], opacity: [0, 1], stagger: 4, duration: 34}}>
      <div style={packageListStyle}>
        {packageRows.map((row, index) => (
          <div key={row.id} style={packageRowStyle(index)}>
            <span>{row.id}</span>
            <strong>{row.label}</strong>
            <em>{row.value}</em>
          </div>
        ))}
      </div>
    </StaggeredMotion>
  </aside>
);

const SourceRibbon = () => (
  <div style={sourceRibbonStyle}>
    {evidence.map((item) => (
      <div key={item.label} style={ribbonItemStyle}>
        <span>{item.label}</span>
        <strong>{item.value}</strong>
      </div>
    ))}
  </div>
);

const rootStyle: CSSProperties = {
  background: colors.bg,
  color: colors.ink,
  fontFamily: fonts.body,
  overflow: "hidden",
};

const backplateImageStyle: CSSProperties = {
  position: "absolute",
  inset: -40,
  width: "calc(100% + 80px)",
  height: "calc(100% + 80px)",
  objectFit: "cover",
  filter: "blur(18px) brightness(0.58) saturate(0.9)",
};

const backplateGradeStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  background:
    "linear-gradient(90deg, rgba(8,10,13,0.82), rgba(8,10,13,0.34) 46%, rgba(8,10,13,0.88)), linear-gradient(0deg, rgba(8,10,13,0.9), transparent 38%, rgba(8,10,13,0.72))",
};

const topRailStyle: CSSProperties = {
  position: "absolute",
  left: 64,
  right: 64,
  top: 34,
  height: 44,
  display: "grid",
  gridTemplateColumns: "auto 1fr auto",
  alignItems: "center",
  borderBottom: `1px solid ${colors.line}`,
  zIndex: 5,
};

const brandStyle: CSSProperties = {
  fontFamily: fonts.display,
  fontSize: 15,
  fontWeight: 700,
};

const topRailCopyStyle: CSSProperties = {
  justifySelf: "center",
  color: colors.muted,
  fontSize: 14,
};

const previewTagStyle: CSSProperties = {
  border: `1px solid ${colors.red}`,
  padding: "7px 13px",
  fontFamily: fonts.label,
  fontSize: 12,
  fontWeight: 700,
};

const stageStyle: CSSProperties = {
  position: "absolute",
  left: 64,
  right: 64,
  top: 104,
  bottom: 174,
  display: "grid",
  gridTemplateColumns: "1fr 380px",
  gap: 26,
  zIndex: 3,
};

const viewportShellStyle: CSSProperties = {
  position: "relative",
  border: `1px solid ${colors.line}`,
  background: "rgba(8,10,13,0.34)",
  overflow: "hidden",
  boxShadow: "0 24px 90px rgba(0,0,0,0.34)",
};

const viewportHeaderStyle: CSSProperties = {
  position: "absolute",
  top: 0,
  left: 0,
  right: 0,
  zIndex: 4,
  display: "flex",
  justifyContent: "space-between",
  padding: "17px 20px",
  background: "linear-gradient(180deg, rgba(7,10,13,0.76), transparent)",
  color: colors.muted,
  fontFamily: fonts.label,
  fontSize: 13,
  fontWeight: 700,
  textTransform: "uppercase",
};

const viewportMediaStyle: CSSProperties = {
  position: "absolute",
  inset: "0 0 126px 0",
};

const primaryImageStyle: CSSProperties = {
  width: "100%",
  height: "100%",
  objectFit: "cover",
  filter: "contrast(1.05) saturate(0.96)",
};

const mediaGradeStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  background:
    "linear-gradient(90deg, rgba(7,10,13,0.18), transparent 32%, rgba(7,10,13,0.28)), linear-gradient(0deg, rgba(7,10,13,0.64), transparent 34%, rgba(7,10,13,0.4))",
  pointerEvents: "none",
};

const scanGridStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  background:
    "linear-gradient(90deg, rgba(245,241,232,0.055) 1px, transparent 1px), linear-gradient(0deg, rgba(245,241,232,0.04) 1px, transparent 1px)",
  backgroundSize: "84px 84px",
  mixBlendMode: "screen",
  opacity: 0.45,
};

const visualStripStyle: CSSProperties = {
  position: "absolute",
  left: 0,
  right: 0,
  bottom: 0,
  height: 126,
  display: "grid",
  gridTemplateColumns: "repeat(3, 1fr)",
  borderTop: `1px solid ${colors.line}`,
  background: colors.panel,
};

const stripItemStyle = (index: number): CSSProperties => ({
  position: "relative",
  display: "grid",
  gridTemplateColumns: "142px 1fr",
  gap: 14,
  padding: 14,
  borderRight: index < 2 ? `1px solid ${colors.line}` : undefined,
});

const stripImageStyle: CSSProperties = {
  width: 142,
  height: 96,
  objectFit: "cover",
  border: `1px solid ${colors.line}`,
};

const stripCopyStyle: CSSProperties = {
  display: "grid",
  alignContent: "center",
  gap: 7,
  fontSize: 14,
  lineHeight: 1.22,
};

const calloutStyle: CSSProperties = {
  position: "absolute",
  display: "grid",
  gridTemplateColumns: "18px 1fr",
  gap: 11,
  alignItems: "start",
  width: 278,
  transform: "translate(-13px, -13px)",
  fontFamily: fonts.body,
  zIndex: 3,
};

const pinStyle: CSSProperties = {
  width: 13,
  height: 13,
  marginTop: 5,
  border: "2px solid",
  background: colors.bg,
};

const calloutCopyStyle: CSSProperties = {
  display: "grid",
  gap: 5,
  padding: "10px 12px",
  background: "rgba(7,10,13,0.82)",
  border: `1px solid ${colors.line}`,
  boxShadow: "0 12px 34px rgba(0,0,0,0.28)",
  fontSize: 15,
  lineHeight: 1.2,
};

const editorialRailStyle: CSSProperties = {
  border: `1px solid ${colors.line}`,
  background: colors.panelSolid,
  padding: 26,
  display: "grid",
  gridTemplateRows: "auto auto 1fr",
  gap: 24,
};

const railSectionStyle: CSSProperties = {
  borderBottom: `1px solid ${colors.line}`,
  paddingBottom: 22,
};

const railKickerStyle: CSSProperties = {
  display: "block",
  color: colors.red,
  fontFamily: fonts.label,
  fontSize: 12,
  fontWeight: 800,
  textTransform: "uppercase",
  marginBottom: 12,
};

const railTitleStyle: CSSProperties = {
  fontFamily: fonts.display,
  fontSize: 31,
  lineHeight: 1.12,
  fontWeight: 700,
};

const sourceCopyStyle: CSSProperties = {
  margin: 0,
  color: colors.muted,
  fontSize: 16,
  lineHeight: 1.48,
};

const packageListStyle: CSSProperties = {
  display: "grid",
  alignContent: "start",
};

const packageRowStyle = (index: number): CSSProperties => ({
  display: "grid",
  gridTemplateColumns: "44px 1fr auto",
  gap: 12,
  alignItems: "center",
  padding: "16px 0",
  borderBottom: `1px solid ${colors.line}`,
  color: index === 0 ? colors.ink : colors.muted,
  fontSize: 16,
});

const sourceRibbonStyle: CSSProperties = {
  position: "absolute",
  left: 64,
  right: 64,
  bottom: 54,
  height: 88,
  display: "grid",
  gridTemplateColumns: "repeat(4, 1fr)",
  borderTop: `1px solid ${colors.line}`,
  borderBottom: `1px solid ${colors.line}`,
  background: "rgba(7,10,13,0.72)",
  zIndex: 5,
};

const ribbonItemStyle: CSSProperties = {
  display: "grid",
  gap: 8,
  alignContent: "center",
  padding: "0 24px",
  borderRight: `1px solid ${colors.line}`,
};
