import type {CSSProperties} from "react";
import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {
  LayoutElement,
  LayoutZone,
  ResolvedScene,
  SceneLayoutPlan,
  StylePack,
} from "../schema";
import {NewsPanel} from "../kits/news/visuals/shared";
import {resolveNewsStyleTokens, type NewsStyleTokens} from "../kits/news/styleTokens";

export const PresentationLayoutLayer = ({
  scene,
  layout,
  stylePack,
}: {
  scene: ResolvedScene;
  layout?: SceneLayoutPlan;
  stylePack: StylePack;
}) => {
  if (!layout || layout.elements.length === 0) {
    return null;
  }
  const frame = useCurrentFrame();
  const tokens = resolveNewsStyleTokens({stylePack, scene});
  const zones = new Map(layout.zones.map((zone) => [zone.id, zone]));
  const activeItems = layout.elements.flatMap((element): LayoutRenderItem[] => {
    if (!shouldRenderElement(element, scene) || !isActiveAtFrame(element, frame)) {
      return [];
    }
    const zone = zones.get(element.zone_id);
    if (!zone) {
      return [];
    }
    return [{element, zone: adjustedZoneForLegacyBase(zone, element, scene)}];
  });
  const renderItems = selectRenderableLayoutItems(activeItems);
  if (renderItems.length === 0) {
    return null;
  }

  return (
    <AbsoluteFill style={{pointerEvents: "none"}}>
      {renderItems.map(({element, zone}) => {
        return (
          <LayoutElementOverlay
            key={element.id}
            element={element}
            zone={zone}
            stylePack={stylePack}
            tokens={tokens}
            frame={frame}
          />
        );
      })}
    </AbsoluteFill>
  );
};

const LayoutElementOverlay = ({
  element,
  zone,
  stylePack,
  tokens,
  frame,
}: {
  element: LayoutElement;
  zone: LayoutZone;
  stylePack: StylePack;
  tokens: NewsStyleTokens;
  frame: number;
}) => {
  const profile = componentProfile(element, zone, stylePack, tokens);
  const motion = elementMotionStyle(element, frame, profile);
  const reveal = elementContentReveal(element, frame, profile);
  return (
    <div
      style={{
        position: "absolute",
        left: zone.x,
        top: zone.y,
        width: zone.width,
        height: zone.height,
        overflow: "hidden",
      }}
    >
      <NewsPanel
        style={{
          width: profile.width ?? "100%",
          maxWidth: "100%",
          height: profile.fillZone ? "100%" : undefined,
          minHeight: profile.minHeight,
          opacity: motion.opacity,
          transform: motion.transform,
          transformOrigin: profile.transformOrigin,
          boxSizing: "border-box",
          color: stylePack.colors.paper,
          background: profile.background,
          border: profile.border,
          borderLeft: profile.borderLeft,
          borderTop: profile.borderTop,
          borderRadius: profile.borderRadius,
          padding: profile.padding,
          boxShadow: profile.boxShadow,
          display: "flex",
          flexDirection: "column",
          justifyContent: profile.justifyContent,
          backdropFilter: `blur(${tokens.overlays.panelBlur}px)`,
        }}
      >
        {profile.showRail ? (
          <div
            style={{
              height: profile.railHeight,
              width: "100%",
              background: "rgba(255,255,255,0.12)",
              marginBottom: profile.railMargin,
            }}
          >
            <div style={{height: "100%", width: railRevealWidth(profile.railWidth, reveal.rail), background: stylePack.colors.accent}} />
          </div>
        ) : null}
        {profile.eyebrow ? (
          <div
            style={{
              ...revealStyle(reveal.secondary, 4),
              color: profile.eyebrowColor,
              fontFamily: tokens.fonts.label,
              fontSize: profile.eyebrowSize,
              fontWeight: 850,
              letterSpacing: profile.eyebrowSpacing,
              marginBottom: profile.eyebrowMargin,
              textTransform: "uppercase",
            }}
          >
            {profile.eyebrow}
          </div>
        ) : null}
        <StructuredElementBody
          element={element}
          profile={profile}
          stylePack={stylePack}
          reveal={reveal}
        />
        {element.truncated && profile.showCondensed ? (
          <div
            style={{
              color: profile.condensedColor,
              fontFamily: stylePack.fonts.mono,
              fontSize: profile.condensedSize,
              letterSpacing: 1.2,
              marginTop: profile.condensedMarginTop,
              textTransform: "uppercase",
            }}
          >
            Condensed
          </div>
        ) : null}
      </NewsPanel>
    </div>
  );
};

const StructuredElementBody = ({
  element,
  profile,
  stylePack,
  reveal,
}: {
  element: LayoutElement;
  profile: OverlayProfile;
  stylePack: StylePack;
  reveal: ContentReveal;
}) => {
  if (element.component === "source_lower_third") {
    return <SourceBody element={element} profile={profile} stylePack={stylePack} reveal={reveal} />;
  }
  if (element.component === "simple_chart") {
    return <ChartBody element={element} profile={profile} stylePack={stylePack} reveal={reveal} />;
  }
  if (element.component === "comparison_card") {
    return <ComparisonBody element={element} profile={profile} stylePack={stylePack} reveal={reveal} />;
  }
  if (element.component === "map_focus") {
    return <MapBody element={element} profile={profile} stylePack={stylePack} reveal={reveal} />;
  }
  if (element.component === "fact_card" || element.component === "data_moment") {
    return <FactBody element={element} profile={profile} stylePack={stylePack} reveal={reveal} />;
  }
  return <PlainBody element={element} profile={profile} reveal={reveal} />;
};

const PlainBody = ({
  element,
  profile,
  reveal,
}: {
  element: LayoutElement;
  profile: OverlayProfile;
  reveal: ContentReveal;
}) => (
  <div style={{...bodyTextStyle(profile), ...revealStyle(reveal.primary, 8)}}>
    {displayText(element) || profile.fallback}
  </div>
);

const SourceBody = ({
  element,
  profile,
  stylePack,
  reveal,
}: {
  element: LayoutElement;
  profile: OverlayProfile;
  stylePack: StylePack;
  reveal: ContentReveal;
}) => {
  const source = textProp(element, "source") || displayText(element) || profile.fallback;
  const context = textProp(element, "context") || textProp(element, "date");
  return (
    <>
      <div style={{...bodyTextStyle(profile), ...revealStyle(reveal.primary, 8)}}>{source}</div>
      {context ? (
        <div
          style={{
            ...revealStyle(reveal.secondary, 6),
            color: "rgba(247,248,249,0.72)",
            fontFamily: profile.labelFontFamily,
            fontSize: Math.max(14, profile.fontSize - 7),
            lineHeight: 1.18,
            marginTop: 5,
            overflowWrap: "break-word",
          }}
        >
          {context}
        </div>
      ) : null}
    </>
  );
};

const FactBody = ({
  element,
  profile,
  stylePack,
  reveal,
}: {
  element: LayoutElement;
  profile: OverlayProfile;
  stylePack: StylePack;
  reveal: ContentReveal;
}) => {
  const value = textProp(element, "value") || displayText(element) || profile.fallback;
  const label = textProp(element, "label") || textProp(element, "title") || textProp(element, "caption");
  const source = textProp(element, "source");
  return (
    <>
      <div style={{...bodyTextStyle(profile), ...revealStyle(reveal.primary, 8), fontSize: profile.fontSize + 6, lineHeight: 0.96}}>
        {value}
      </div>
      {label ? (
        <div
          style={{
            ...revealStyle(reveal.secondary, 6),
            color: "rgba(247,248,249,0.82)",
            fontFamily: profile.labelFontFamily,
            fontSize: Math.max(15, profile.fontSize - 13),
            fontWeight: 700,
            lineHeight: 1.16,
            marginTop: 8,
          }}
        >
          {label}
        </div>
      ) : null}
      {source ? (
        <div
          style={{
            ...revealStyle(reveal.tertiary, 4),
            color: stylePack.colors.signal,
            fontFamily: profile.labelFontFamily,
            fontSize: 13,
            fontWeight: 800,
            marginTop: 10,
            textTransform: "uppercase",
          }}
        >
          {source}
        </div>
      ) : null}
    </>
  );
};

const ChartBody = ({
  element,
  profile,
  stylePack,
  reveal,
}: {
  element: LayoutElement;
  profile: OverlayProfile;
  stylePack: StylePack;
  reveal: ContentReveal;
}) => {
  const title = textProp(element, "title") || displayText(element) || profile.fallback;
  const items = itemProps(element).slice(0, 4);
  const parsed = items.map(parseChartItem);
  const max = Math.max(1, ...parsed.map((item) => item.value));
  return (
    <>
      <div style={{...bodyTextStyle(profile), ...revealStyle(reveal.primary, 8), fontSize: Math.max(22, profile.fontSize - 8), fontFamily: profile.labelFontFamily}}>
        {title}
      </div>
      {parsed.length > 0 ? (
        <div style={{display: "flex", alignItems: "flex-end", gap: 14, height: 108, marginTop: 18}}>
          {parsed.map((item, index) => {
            const barReveal = staggeredReveal(reveal.local, 14 + index * 4, 16);
            return (
            <div key={`${item.label}-${index}`} style={{display: "grid", gap: 6, justifyItems: "center", flex: 1, minWidth: 0}}>
              <div
                style={{
                  ...revealStyle(barReveal, 2),
                  color: index === 0 ? stylePack.colors.signal : "rgba(247,248,249,0.72)",
                  fontFamily: profile.labelFontFamily,
                  fontSize: 12,
                  fontWeight: 800,
                  lineHeight: 1,
                }}
              >
                {item.displayValue}
              </div>
              <div
                style={{
                  width: 24,
                  height: Math.max(12, (item.value / max) * 82 * Math.max(0.08, barReveal)),
                  background: index === 0 ? stylePack.colors.signal : "rgba(255,255,255,0.35)",
                  transformOrigin: "bottom",
                }}
              />
              <div
                style={{
                  ...revealStyle(barReveal, 2),
                  color: "rgba(247,248,249,0.74)",
                  fontFamily: profile.labelFontFamily,
                  fontSize: 13,
                  lineHeight: 1,
                  maxWidth: "100%",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {item.label}
              </div>
            </div>
          )})}
        </div>
      ) : null}
    </>
  );
};

const ComparisonBody = ({
  element,
  profile,
  stylePack,
  reveal,
}: {
  element: LayoutElement;
  profile: OverlayProfile;
  stylePack: StylePack;
  reveal: ContentReveal;
}) => {
  const title = textProp(element, "title") || displayText(element) || profile.fallback;
  const items = itemProps(element).slice(0, 2);
  return (
    <>
      <div style={{...bodyTextStyle(profile), ...revealStyle(reveal.primary, 8), fontSize: Math.max(24, profile.fontSize - 6), fontFamily: profile.labelFontFamily}}>
        {title}
      </div>
      <div style={{display: "grid", gap: 10, marginTop: 14}}>
        {(items.length ? items : [displayText(element)]).map((item, index) => (
          <div
            key={`${item}-${index}`}
            style={{
              ...revealStyle(staggeredReveal(reveal.local, 12 + index * 5, 15), 6),
              borderTop: `2px solid ${index === 0 ? stylePack.colors.signal : stylePack.colors.accent}`,
              background: "rgba(255,255,255,0.06)",
              padding: "10px 12px",
            }}
          >
            <div
              style={{
                color: index === 0 ? stylePack.colors.signal : stylePack.colors.accent,
                fontFamily: profile.labelFontFamily,
                fontSize: 12,
                fontWeight: 850,
                marginBottom: 4,
                textTransform: "uppercase",
              }}
            >
              {index === 0 ? "Earlier" : "Latest"}
            </div>
            <div
              style={{
                color: profile.textColor,
                fontFamily: profile.labelFontFamily,
                fontSize: Math.max(16, profile.fontSize - 13),
                fontWeight: 720,
                lineHeight: 1.14,
              }}
            >
              {item}
            </div>
          </div>
        ))}
      </div>
    </>
  );
};

const MapBody = ({
  element,
  profile,
  stylePack,
  reveal,
}: {
  element: LayoutElement;
  profile: OverlayProfile;
  stylePack: StylePack;
  reveal: ContentReveal;
}) => {
  const location = textProp(element, "location") || displayText(element) || profile.fallback;
  const caption = textProp(element, "caption");
  return (
    <>
      <div style={{...bodyTextStyle(profile), ...revealStyle(reveal.primary, 8), fontFamily: profile.labelFontFamily, fontSize: Math.max(24, profile.fontSize - 5)}}>
        {location}
      </div>
      {caption ? (
        <div
          style={{
            ...revealStyle(reveal.secondary, 6),
            color: "rgba(247,248,249,0.72)",
            fontFamily: profile.labelFontFamily,
            fontSize: Math.max(15, profile.fontSize - 14),
            lineHeight: 1.16,
            marginTop: 7,
          }}
        >
          {caption}
        </div>
      ) : null}
    </>
  );
};

const bodyTextStyle = (profile: OverlayProfile): CSSProperties => ({
  color: profile.textColor,
  fontFamily: profile.fontFamily,
  fontSize: profile.fontSize,
  fontWeight: profile.fontWeight,
  lineHeight: profile.lineHeight,
  letterSpacing: 0,
  textShadow: profile.textShadow,
  wordBreak: "normal",
  overflowWrap: "break-word",
});

const displayText = (element: LayoutElement) => {
  if (element.text) {
    return element.text;
  }
  for (const key of ["title", "headline", "value", "label", "source", "location", "caption"]) {
    const value = element.props[key];
    if (typeof value === "string" && value.trim()) {
      return value;
    }
    if (typeof value === "number" && Number.isFinite(value)) {
      return String(value);
    }
  }
  return "";
};

const textProp = (element: LayoutElement, key: string) => {
  const value = element.props[key];
  if (typeof value === "string" && value.trim()) {
    return value.trim();
  }
  if (typeof value === "number" && Number.isFinite(value)) {
    return String(value);
  }
  return "";
};

const itemProps = (element: LayoutElement) => {
  const value = element.props.items;
  if (!Array.isArray(value)) {
    return [];
  }
  return value.flatMap((item): string[] => {
    if (typeof item === "string" && item.trim()) {
      return [item.trim()];
    }
    if (typeof item === "number" && Number.isFinite(item)) {
      return [String(item)];
    }
    return [];
  });
};

const parseChartItem = (item: string) => {
  const [labelPart, valuePart] = item.split(":");
  const numeric = Number.parseFloat((valuePart ?? item).replace(/[^0-9.-]/g, ""));
  return {
    label: (valuePart ? labelPart : item).trim().slice(0, 10) || "Item",
    value: Number.isFinite(numeric) ? Math.abs(numeric) : 1,
    displayValue: Number.isFinite(numeric) ? String(Math.abs(numeric)) : "",
  };
};

const shouldRenderElement = (element: LayoutElement, scene: ResolvedScene) => {
  const decisionReason = element.metadata.decision_reason;
  return !(element.component === scene.pattern && decisionReason === "primary_base");
};

const isActiveAtFrame = (element: LayoutElement, frame: number) => {
  const fromFrame = element.metadata.from_frame;
  const duration = element.metadata.duration_in_frames;
  if (typeof fromFrame !== "number" || typeof duration !== "number" || duration <= 0) {
    return true;
  }
  return frame >= fromFrame && frame < fromFrame + duration;
};

const selectRenderableLayoutItems = (items: LayoutRenderItem[]) => {
  const accepted: LayoutRenderItem[] = [];
  const ranked = [...items].sort((a, b) => {
    const priorityDelta = layoutElementPriority(b.element) - layoutElementPriority(a.element);
    if (priorityDelta !== 0) {
      return priorityDelta;
    }
    return elementStartFrame(b.element) - elementStartFrame(a.element);
  });

  for (const item of ranked) {
    const collides = accepted.some((acceptedItem) => {
      if (canShareScreen(item, acceptedItem)) {
        return false;
      }
      return overlapRatio(item.zone, acceptedItem.zone) > 0.18;
    });
    if (!collides) {
      accepted.push(item);
    }
  }

  const acceptedIds = new Set(accepted.map((item) => item.element.id));
  return items.filter((item) => acceptedIds.has(item.element.id));
};

const canShareScreen = (a: LayoutRenderItem, b: LayoutRenderItem) => {
  if (a.element.zone_id !== b.element.zone_id && overlapRatio(a.zone, b.zone) < 0.08) {
    return true;
  }
  const components = new Set([a.element.component, b.element.component]);
  return components.has("source_lower_third") && components.size > 1 && overlapRatio(a.zone, b.zone) < 0.12;
};

const overlapRatio = (a: LayoutZone, b: LayoutZone) => {
  const x = Math.max(0, Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x));
  const y = Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));
  const overlapArea = x * y;
  if (overlapArea <= 0) {
    return 0;
  }
  return overlapArea / Math.min(a.width * a.height, b.width * b.height);
};

const layoutElementPriority = (element: LayoutElement) => {
  if (typeof element.metadata.layout_priority === "number") {
    return element.metadata.layout_priority;
  }
  if (element.component === "fact_card" || element.component === "data_moment" || element.component === "simple_chart") {
    return 80;
  }
  if (element.component === "comparison_card" || element.component === "map_focus") {
    return 76;
  }
  if (element.component === "source_lower_third") {
    return 68;
  }
  return 60;
};

const elementStartFrame = (element: LayoutElement) => {
  const fromFrame = element.metadata.from_frame;
  return typeof fromFrame === "number" ? fromFrame : 0;
};

const elementMotionStyle = (
  element: LayoutElement,
  frame: number,
  profile: OverlayProfile,
): Pick<CSSProperties, "opacity" | "transform"> => {
  const fromFrame = element.metadata.from_frame;
  const duration = element.metadata.duration_in_frames;
  const local = typeof fromFrame === "number" ? frame - fromFrame : frame;
  const entry = interpolate(local, [0, profile.entryFrames], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const opacityIn = interpolate(local, [0, profile.opacityFrames], [0, 1], {
    easing: Easing.bezier(0.22, 1, 0.36, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const exit =
    typeof duration === "number" && duration > profile.exitFrames + 4
      ? interpolate(local, [duration - profile.exitFrames, duration], [1, 0], {
          easing: Easing.bezier(0.7, 0, 0.84, 0),
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        })
      : 1;
  const y = interpolate(entry, [0, 1], [profile.entryY, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const x = interpolate(entry, [0, 1], [profile.entryX, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const scale = interpolate(entry, [0, 1], [profile.entryScale, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const settle = interpolate(local, [profile.entryFrames, profile.entryFrames + 36], [profile.settleY, 0], {
    easing: Easing.bezier(0.2, 0, 0, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return {
    opacity: opacityIn * exit,
    transform: `translate3d(${x}px, ${y + settle}px, 0) scale(${scale})`,
  };
};

const elementContentReveal = (
  element: LayoutElement,
  frame: number,
  profile: OverlayProfile,
): ContentReveal => {
  const local = elementLocalFrame(element, frame);
  return {
    local,
    rail: staggeredReveal(local, 4, 14),
    primary: staggeredReveal(local, profile.primaryDelay, 16),
    secondary: staggeredReveal(local, profile.secondaryDelay, 16),
    tertiary: staggeredReveal(local, profile.tertiaryDelay, 14),
  };
};

const elementLocalFrame = (element: LayoutElement, frame: number) => {
  const fromFrame = element.metadata.from_frame;
  return typeof fromFrame === "number" ? frame - fromFrame : frame;
};

const staggeredReveal = (local: number, start: number, duration: number) =>
  interpolate(local, [start, start + duration], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

const revealStyle = (progress: number, y: number): Pick<CSSProperties, "opacity" | "transform"> => ({
  opacity: progress,
  transform: `translate3d(0, ${interpolate(progress, [0, 1], [y, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  })}px, 0)`,
});

const railRevealWidth = (width: string, progress: number) => {
  if (width.endsWith("%")) {
    return `${Number.parseFloat(width) * progress}%`;
  }
  return width;
};

const adjustedZoneForLegacyBase = (
  zone: LayoutZone,
  element: LayoutElement,
  scene: ResolvedScene,
): LayoutZone => {
  if (scene.pattern !== "headline_card" || element.zone_id !== "source_tag") {
    return zone;
  }
  return {
    ...zone,
    y: Math.max(96, zone.y - 360),
  };
};

const componentProfile = (
  element: LayoutElement,
  zone: LayoutZone,
  stylePack: StylePack,
  tokens: NewsStyleTokens,
) => {
  const entryX = directionalEntryX(zone);
  const transformOrigin = panelTransformOrigin(zone);
  const jobType = typeof element.metadata.job_type === "string" ? element.metadata.job_type : "";
  if (element.component === "source_lower_third" || jobType === "source_citation") {
    return {
      eyebrow: tokens.labelPolicy.sourceEyebrow,
      fallback: "Source",
      fontFamily: tokens.fonts.body,
      labelFontFamily: tokens.fonts.label,
      fontSize: Math.min(31, Math.max(22, Math.floor(zone.height * 0.2))),
      fontWeight: 780,
      lineHeight: 1.16,
      padding: "16px 20px",
      background: tokens.overlays.sourcePanel,
      border: "1px solid rgba(255,255,255,0.12)",
      borderLeft: `4px solid ${stylePack.colors.accent}`,
      borderTop: undefined,
      borderRadius: 0,
      justifyContent: "center",
      entryFrames: 20,
      opacityFrames: 11,
      exitFrames: 12,
      entryX: entryX * 0.6,
      entryY: 8,
      entryScale: 0.996,
      settleY: -1,
      transformOrigin,
      primaryDelay: 10,
      secondaryDelay: 19,
      tertiaryDelay: 27,
      fillZone: false,
      width: "100%",
      minHeight: undefined,
      showRail: false,
      railHeight: 0,
      railMargin: 0,
      railWidth: "0%",
      eyebrowColor: stylePack.colors.accent,
      eyebrowSize: 12,
      eyebrowSpacing: 0.4,
      eyebrowMargin: 5,
      textColor: "rgba(247,248,249,0.94)",
      textShadow: "0 4px 14px rgba(0,0,0,0.44)",
      boxShadow: "0 16px 38px rgba(0,0,0,0.18)",
      condensedColor: "rgba(255,255,255,0.56)",
      condensedSize: 10,
      condensedMarginTop: 4,
      showCondensed: false,
    } satisfies OverlayProfile;
  }
  if (element.component === "fact_card" || element.component === "simple_chart" || element.component === "comparison_card" || element.component === "map_focus") {
    return {
      eyebrow: tokens.labelPolicy.showDataEyebrow ? dataEyebrow(element) : "",
      fallback: "Reported fact",
      fontFamily: tokens.fonts.display,
      labelFontFamily: tokens.fonts.label,
      fontSize: Math.min(tokens.typeScale.fact, Math.max(28, Math.floor(zone.height * 0.13))),
      fontWeight: tokens.weights.fact,
      lineHeight: 1.08,
      padding: "18px 22px",
      background: tokens.overlays.dataPanel,
      border: "1px solid rgba(255,255,255,0.13)",
      borderLeft: undefined,
      borderTop: `2px solid ${stylePack.colors.accent}`,
      borderRadius: 0,
      justifyContent: "flex-start",
      entryFrames: 22,
      opacityFrames: 13,
      exitFrames: 14,
      entryX: entryX * 0.8,
      entryY: zone.y < 220 ? -10 : 10,
      entryScale: 0.992,
      settleY: zone.y < 220 ? 1 : -1,
      transformOrigin,
      primaryDelay: 10,
      secondaryDelay: 20,
      tertiaryDelay: 30,
      fillZone: element.component === "simple_chart" || element.component === "comparison_card",
      width: "100%",
      minHeight: element.component === "simple_chart" || element.component === "comparison_card" ? undefined : 118,
      showRail: true,
      railHeight: 2,
      railMargin: 11,
      railWidth: "28%",
      eyebrowColor: stylePack.colors.accent,
      eyebrowSize: tokens.typeScale.label,
      eyebrowSpacing: 0.4,
      eyebrowMargin: 10,
      textColor: stylePack.colors.paper,
      textShadow: "0 5px 18px rgba(0,0,0,0.48)",
      boxShadow: tokens.overlays.panelShadow,
      condensedColor: "rgba(255,255,255,0.58)",
      condensedSize: 11,
      condensedMarginTop: 8,
      showCondensed: true,
    } satisfies OverlayProfile;
  }
  return {
    eyebrow: "",
    fallback: "Developing story",
    fontFamily: tokens.fonts.display,
    labelFontFamily: tokens.fonts.label,
    fontSize: Math.min(76, Math.max(38, Math.floor(zone.height * 0.3))),
    fontWeight: 900,
    lineHeight: 0.98,
    padding: "28px 34px",
    background: "linear-gradient(90deg, rgba(13,16,20,0.62), rgba(13,16,20,0.34), transparent)",
    border: "1px solid rgba(255,255,255,0.10)",
    borderLeft: `8px solid ${stylePack.colors.accent}`,
    borderTop: undefined,
    borderRadius: 0,
    justifyContent: "flex-start",
    entryFrames: 24,
    opacityFrames: 14,
    exitFrames: 12,
    entryX: entryX || -16,
    entryY: 10,
    entryScale: 0.994,
    settleY: -1.5,
    transformOrigin,
    primaryDelay: 10,
    secondaryDelay: 20,
    tertiaryDelay: 28,
    fillZone: false,
    width: 610,
    minHeight: undefined,
    showRail: true,
    railHeight: 4,
    railMargin: 16,
    railWidth: "42%",
    eyebrowColor: stylePack.colors.accent,
    eyebrowSize: 16,
    eyebrowSpacing: 2,
    eyebrowMargin: 12,
    textColor: stylePack.colors.paper,
    textShadow: "0 7px 24px rgba(0,0,0,0.58)",
    boxShadow: "0 18px 52px rgba(0,0,0,0.24)",
    condensedColor: stylePack.colors.signal,
    condensedSize: 14,
    condensedMarginTop: 10,
    showCondensed: true,
  } satisfies OverlayProfile;
};

const directionalEntryX = (zone: LayoutZone) => {
  const center = zone.x + zone.width / 2;
  if (center < 760) {
    return -18;
  }
  if (center > 1160) {
    return 18;
  }
  return 0;
};

const panelTransformOrigin = (zone: LayoutZone): CSSProperties["transformOrigin"] => {
  const x = zone.x + zone.width / 2 < 960 ? "left" : "right";
  const y = zone.y + zone.height / 2 < 540 ? "top" : "bottom";
  return `${x} ${y}`;
};

const dataEyebrow = (element: LayoutElement) => {
  if (element.component === "simple_chart") {
    return "Data";
  }
  if (element.component === "comparison_card") {
    return "Context";
  }
  if (element.component === "map_focus") {
    return "Location";
  }
  return "Fact";
};

type OverlayProfile = {
  eyebrow: string;
  fallback: string;
  fontFamily: string;
  labelFontFamily: string;
  fontSize: number;
  fontWeight: CSSProperties["fontWeight"];
  lineHeight: number;
  padding: CSSProperties["padding"];
  background: string;
  border?: string;
  borderLeft?: string;
  borderTop?: string;
  borderRadius: number;
  justifyContent: CSSProperties["justifyContent"];
  entryFrames: number;
  opacityFrames: number;
  exitFrames: number;
  entryX: number;
  entryY: number;
  entryScale: number;
  settleY: number;
  transformOrigin: CSSProperties["transformOrigin"];
  primaryDelay: number;
  secondaryDelay: number;
  tertiaryDelay: number;
  fillZone: boolean;
  width?: CSSProperties["width"];
  minHeight?: CSSProperties["minHeight"];
  showRail: boolean;
  railHeight: number;
  railMargin: number;
  railWidth: string;
  eyebrowColor: string;
  eyebrowSize: number;
  eyebrowSpacing: number;
  eyebrowMargin: number;
  textColor: string;
  textShadow: string;
  boxShadow: string;
  condensedColor: string;
  condensedSize: number;
  condensedMarginTop: number;
  showCondensed: boolean;
};

type ContentReveal = {
  local: number;
  rail: number;
  primary: number;
  secondary: number;
  tertiary: number;
};

type LayoutRenderItem = {
  element: LayoutElement;
  zone: LayoutZone;
};
