import type {CSSProperties, ReactNode} from "react";
import {AbsoluteFill, Easing, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from "remotion";
import {AnimatedCounter, StaggeredMotion} from "remotion-bits";

type Variant = {
  id: string;
  title: string;
  intent: string;
  asset: string;
  accent: string;
  mode: "full" | "annotated" | "source" | "market";
};

const fonts = {
  body: '"Segoe UI", Aptos, Inter, Arial, sans-serif',
  display: '"Segoe UI Semibold", "Segoe UI", Aptos, Inter, Arial, sans-serif',
};

const colors = {
  bg: "#07090c",
  ink: "#f5f3ed",
  muted: "#b8c0c5",
  dim: "#77838a",
  line: "rgba(245,243,237,0.18)",
  panel: "rgba(8,11,15,0.82)",
  panelSolid: "rgba(8,11,15,0.94)",
  cyan: "#20b6c8",
  red: "#d23b4b",
  green: "#86b86f",
  amber: "#c7a35b",
};

const variants: Variant[] = [
  {
    id: "01",
    title: "Full Visual Report",
    intent: "Use when the generated still or motion is strong enough to carry the beat.",
    asset: "preview-assets/real-news/chip-macro.png",
    accent: colors.cyan,
    mode: "full",
  },
  {
    id: "02",
    title: "Annotated Evidence",
    intent: "Use when viewers need two or three visual anchors explained without losing the image.",
    asset: "preview-assets/real-news/hardware-detail.png",
    accent: colors.red,
    mode: "annotated",
  },
  {
    id: "03",
    title: "Source Proof Frame",
    intent: "Use when the report must show attribution, confidence, and claim status.",
    asset: "preview-assets/real-news/route-map.png",
    accent: colors.amber,
    mode: "source",
  },
  {
    id: "04",
    title: "Market / Tech Read",
    intent: "Use for finance, macro, product, or tech-review segments with compact metrics.",
    asset: "preview-assets/real-news/chip-macro.png",
    accent: colors.green,
    mode: "market",
  },
];

export const NewsComponentVariantGallery = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const reveal = spring({frame, fps, config: {damping: 20, stiffness: 84}});
  const pan = interpolate(frame, [0, 180], [-10, 10]);

  return (
    <AbsoluteFill style={rootStyle}>
      <Img
        src={staticFile("preview-assets/real-news/chip-macro.png")}
        style={{...backdropStyle, transform: `translate3d(${pan}px, 0, 0) scale(1.08)`}}
      />
      <div style={backdropGradeStyle} />
      <header style={headerStyle}>
        <div>
          <span style={kickerStyle}>PHASE 24D</span>
          <h1 style={headingStyle}>Real-Visual News Component Variants</h1>
        </div>
        <p style={headerCopyStyle}>Each layout keeps Obify generated visuals primary. Components guide, verify, compare, or summarize.</p>
      </header>
      <div
        style={{
          ...galleryStyle,
          opacity: interpolate(reveal, [0, 1], [0.001, 1]),
          transform: `translateY(${interpolate(reveal, [0, 1], [18, 0])}px)`,
        }}
      >
        {variants.map((variant, index) => (
          <VariantCard key={variant.id} variant={variant} index={index} />
        ))}
      </div>
    </AbsoluteFill>
  );
};

const VariantCard = ({variant, index}: {variant: Variant; index: number}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const start = Math.round(index * 0.24 * fps);
  const reveal = spring({frame: frame - start, fps, config: {damping: 22, stiffness: 92}});
  const imagePan = interpolate(frame - start, [0, 5 * fps], [-10 + index * 4, 12 - index * 3], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });

  return (
    <section
      style={{
        ...cardStyle,
        opacity: interpolate(reveal, [0, 1], [0.001, 1]),
        transform: `translateY(${interpolate(reveal, [0, 1], [18, 0])}px)`,
      }}
    >
      <div style={mediaStyle}>
        <Img
          src={staticFile(variant.asset)}
          style={{...imageStyle, transform: `translate3d(${imagePan}px, 0, 0) scale(1.045)`}}
        />
        <div style={mediaGradeStyle} />
        <MotionMeter accent={variant.accent} start={start} />
        <VariantOverlay variant={variant} start={start} />
      </div>
      <div style={cardFooterStyle}>
        <div style={idStyle(variant.accent)}>{variant.id}</div>
        <div>
          <h2 style={cardTitleStyle}>{variant.title}</h2>
          <p style={intentStyle}>{variant.intent}</p>
        </div>
      </div>
    </section>
  );
};

const VariantOverlay = ({variant, start}: {variant: Variant; start: number}) => {
  const frame = useCurrentFrame();
  const local = frame - start;
  const overlayIn = interpolate(local, [8, 32], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });

  if (variant.mode === "full") {
    return (
      <div
        style={{
          ...fullOverlayStyle,
          opacity: overlayIn,
          transform: `translateY(${interpolate(overlayIn, [0, 1], [14, 0])}px)`,
        }}
      >
        <TopBadge accent={variant.accent}>VISUAL-FIRST</TopBadge>
        <MiniRail accent={variant.accent} items={["generated still", "minimal caption", "source in rail"]} />
      </div>
    );
  }

  if (variant.mode === "annotated") {
    return (
      <StaggeredMotion transition={{x: [14, 0], opacity: [0, 1], stagger: 5, duration: 30}}>
        <div style={annotationStackStyle}>
          <Callout accent={variant.accent} label="Control point" value="Relationship triggers review" />
          <Callout accent={colors.cyan} label="Motion path" value="Follow the compliance route" />
        </div>
      </StaggeredMotion>
    );
  }

  if (variant.mode === "source") {
    return (
      <div
        style={{
          ...sourceProofStyle,
          opacity: overlayIn,
          transform: `translateY(${interpolate(overlayIn, [0, 1], [18, 0])}px)`,
        }}
      >
        <span style={{...smallLabelStyle, color: variant.accent}}>SOURCE PROOF</span>
        <strong>Claim status: verified against report context</strong>
        <p>Attribution and uncertainty are held in the component, not buried in narration.</p>
      </div>
    );
  }

  return (
    <div
      style={{
        ...metricOverlayStyle,
        opacity: overlayIn,
        transform: `translateX(${interpolate(overlayIn, [0, 1], [20, 0])}px)`,
      }}
    >
      <span style={{...smallLabelStyle, color: variant.accent}}>MARKET / TECH READ</span>
      <div style={metricRowStyle}>
        <AnimatedCounter transition={{values: [0, 72], duration: 44}} style={metricNumberStyle(variant.accent)} />
        <div style={metricCopyStyle}>
          <strong>impact score</strong>
          <span>policy, supply chain, review risk</span>
        </div>
      </div>
      <div style={barSetStyle}>
        {[54, 70, 42, 82].map((height, index) => (
          <span
            key={height}
            style={{
              display: "block",
              width: 18,
              height,
              background: index === 3 ? variant.accent : "rgba(245,243,237,0.28)",
            }}
          />
        ))}
      </div>
    </div>
  );
};

const MotionMeter = ({accent, start}: {accent: string; start: number}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const progress = interpolate(frame - start, [0, 4.6 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <div style={motionMeterStyle}>
      <span style={{...motionMeterFillStyle, width: `${progress * 100}%`, background: accent}} />
    </div>
  );
};

const TopBadge = ({accent, children}: {accent: string; children: ReactNode}) => (
  <div style={{...topBadgeStyle, borderColor: accent}}>{children}</div>
);

const MiniRail = ({accent, items}: {accent: string; items: string[]}) => (
  <div style={miniRailStyle}>
    {items.map((item) => (
      <span key={item} style={{...miniRailItemStyle, borderLeftColor: accent}}>{item}</span>
    ))}
  </div>
);

const Callout = ({accent, label, value}: {accent: string; label: string; value: string}) => (
  <div style={calloutStyle}>
    <span style={{...pinStyle, borderColor: accent}} />
    <div>
      <span style={{...smallLabelStyle, color: accent}}>{label}</span>
      <strong>{value}</strong>
    </div>
  </div>
);

const rootStyle: CSSProperties = {
  background: colors.bg,
  color: colors.ink,
  fontFamily: fonts.body,
  overflow: "hidden",
};

const backdropStyle: CSSProperties = {
  position: "absolute",
  inset: -40,
  width: "calc(100% + 80px)",
  height: "calc(100% + 80px)",
  objectFit: "cover",
  filter: "blur(22px) brightness(0.34) saturate(0.82)",
};

const backdropGradeStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  background: "linear-gradient(180deg, rgba(7,9,12,0.58), rgba(7,9,12,0.94))",
};

const headerStyle: CSSProperties = {
  position: "absolute",
  left: 64,
  right: 64,
  top: 42,
  display: "grid",
  gridTemplateColumns: "1fr 640px",
  alignItems: "end",
  gap: 36,
  borderBottom: `1px solid ${colors.line}`,
  paddingBottom: 24,
};

const kickerStyle: CSSProperties = {
  color: colors.red,
  fontSize: 13,
  fontWeight: 800,
};

const headingStyle: CSSProperties = {
  margin: "8px 0 0",
  fontFamily: fonts.display,
  fontSize: 44,
  lineHeight: 1.02,
};

const headerCopyStyle: CSSProperties = {
  margin: 0,
  color: colors.muted,
  fontSize: 18,
  lineHeight: 1.42,
};

const galleryStyle: CSSProperties = {
  position: "absolute",
  left: 64,
  right: 64,
  top: 178,
  bottom: 58,
  display: "grid",
  gridTemplateColumns: "repeat(2, 1fr)",
  gridTemplateRows: "repeat(2, 1fr)",
  gap: 24,
};

const cardStyle: CSSProperties = {
  display: "grid",
  gridTemplateRows: "1fr 122px",
  border: `1px solid ${colors.line}`,
  background: colors.panel,
  overflow: "hidden",
};

const mediaStyle: CSSProperties = {
  position: "relative",
  overflow: "hidden",
};

const imageStyle: CSSProperties = {
  width: "100%",
  height: "100%",
  objectFit: "cover",
  filter: "contrast(1.04) saturate(0.96)",
};

const mediaGradeStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  background: "linear-gradient(0deg, rgba(7,9,12,0.52), transparent 42%, rgba(7,9,12,0.22))",
};

const cardFooterStyle: CSSProperties = {
  display: "grid",
  gridTemplateColumns: "62px 1fr",
  gap: 18,
  padding: "19px 22px",
  borderTop: `1px solid ${colors.line}`,
  background: colors.panelSolid,
};

const idStyle = (accent: string): CSSProperties => ({
  color: accent,
  fontSize: 28,
  fontWeight: 800,
});

const cardTitleStyle: CSSProperties = {
  margin: 0,
  fontFamily: fonts.display,
  fontSize: 24,
  lineHeight: 1.1,
};

const intentStyle: CSSProperties = {
  margin: "8px 0 0",
  color: colors.muted,
  fontSize: 15,
  lineHeight: 1.35,
};

const topBadgeStyle: CSSProperties = {
  position: "absolute",
  left: 22,
  top: 20,
  padding: "8px 12px",
  border: "1px solid",
  background: "rgba(7,9,12,0.72)",
  fontWeight: 800,
  fontSize: 13,
  zIndex: 5,
};

const fullOverlayStyle: CSSProperties = {
  position: "absolute",
  inset: 0,
  zIndex: 5,
};

const miniRailStyle: CSSProperties = {
  position: "absolute",
  left: 22,
  bottom: 22,
  display: "grid",
  gap: 9,
  zIndex: 5,
};

const miniRailItemStyle: CSSProperties = {
  display: "block",
  padding: "0 0 0 12px",
  borderLeft: "3px solid",
  color: colors.ink,
  fontSize: 16,
  lineHeight: 1.15,
  textShadow: "0 8px 22px rgba(0,0,0,0.62)",
};

const motionMeterStyle: CSSProperties = {
  position: "absolute",
  left: 0,
  right: 0,
  top: 0,
  height: 3,
  background: "rgba(245,243,237,0.13)",
  zIndex: 4,
};

const motionMeterFillStyle: CSSProperties = {
  display: "block",
  height: "100%",
};

const annotationStackStyle: CSSProperties = {
  position: "absolute",
  right: 24,
  top: 26,
  display: "grid",
  gap: 14,
  width: 290,
  zIndex: 5,
};

const calloutStyle: CSSProperties = {
  display: "grid",
  gridTemplateColumns: "18px 1fr",
  gap: 10,
  padding: "12px 14px",
  background: "rgba(7,9,12,0.78)",
  border: `1px solid ${colors.line}`,
};

const pinStyle: CSSProperties = {
  width: 13,
  height: 13,
  marginTop: 4,
  border: "2px solid",
};

const smallLabelStyle: CSSProperties = {
  display: "block",
  fontSize: 12,
  fontWeight: 800,
  textTransform: "uppercase",
  marginBottom: 6,
};

const sourceProofStyle: CSSProperties = {
  position: "absolute",
  left: 24,
  right: 24,
  bottom: 24,
  padding: 18,
  background: "rgba(7,9,12,0.84)",
  border: `1px solid ${colors.line}`,
  zIndex: 5,
};

const metricOverlayStyle: CSSProperties = {
  position: "absolute",
  right: 22,
  bottom: 22,
  width: 360,
  padding: 18,
  background: "rgba(7,9,12,0.84)",
  border: `1px solid ${colors.line}`,
  zIndex: 5,
};

const metricRowStyle: CSSProperties = {
  display: "grid",
  gridTemplateColumns: "92px 1fr",
  gap: 14,
  alignItems: "center",
};

const metricCopyStyle: CSSProperties = {
  display: "grid",
  gap: 5,
  lineHeight: 1.22,
};

const metricNumberStyle = (accent: string): CSSProperties => ({
  color: accent,
  fontSize: 62,
  lineHeight: 0.9,
  fontWeight: 800,
});

const barSetStyle: CSSProperties = {
  marginTop: 16,
  height: 88,
  display: "flex",
  alignItems: "end",
  gap: 10,
};
