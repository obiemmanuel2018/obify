import type {CSSProperties, ReactNode} from "react";
import {AbsoluteFill, Easing, Sequence, interpolate, useCurrentFrame} from "remotion";
import type {
  PresentationEvent,
  ResolvedScene,
  SceneAsset,
  StylePack,
  TemplateFamily,
} from "../schema";
import {resolveEventComponent} from "../registry/eventRegistry";

export const PresentationEventLayer = ({
  templateFamily,
  baseScene,
  events,
  assets,
  stylePack,
}: {
  templateFamily: TemplateFamily;
  baseScene: ResolvedScene;
  events: PresentationEvent[];
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  if (events.length === 0) {
    return null;
  }

  return (
    <>
      {events.map((event) => (
        <Sequence
          key={event.id}
          from={event.from}
          durationInFrames={event.durationInFrames}
        >
          <ResolvedEventOverlay
            templateFamily={templateFamily}
            event={event}
            baseScene={baseScene}
            assets={assets}
            stylePack={stylePack}
          />
        </Sequence>
      ))}
    </>
  );
};

const ResolvedEventOverlay = ({
  templateFamily,
  event,
  baseScene,
  assets,
  stylePack,
}: {
  templateFamily: TemplateFamily;
  event: PresentationEvent;
  baseScene: ResolvedScene;
  assets: SceneAsset[];
  stylePack: StylePack;
}) => {
  if (event.component === "full_frame_visual" || event.component === baseScene.pattern) {
    return null;
  }

  const RegisteredEvent = resolveEventComponent({
    family: templateFamily,
    component: event.component,
  });
  if (RegisteredEvent) {
    return <RegisteredEvent event={event} stylePack={stylePack} />;
  }
  return (
    <DocumentaryEventOverlay
      event={event}
      baseScene={baseScene}
      stylePack={stylePack}
      templateFamily={templateFamily}
      hasMedia={assets.some((asset) => asset.src)}
    />
  );
};

const DocumentaryEventOverlay = ({
  event,
  baseScene,
  stylePack,
  templateFamily,
  hasMedia,
}: {
  event: PresentationEvent;
  baseScene: ResolvedScene;
  stylePack: StylePack;
  templateFamily: TemplateFamily;
  hasMedia: boolean;
}) => {
  const props = event.props;
  const common = {
    event,
    props,
    stylePack,
    templateFamily,
    hasMedia,
  };

  if (event.component === "source_lower_third") {
    return <LowerThirdOverlay {...common} />;
  }
  if (event.component === "typewritten_record") {
    return <RecordOverlay {...common} />;
  }
  if (event.component === "data_moment") {
    return <DataOverlay {...common} />;
  }
  if (event.component === "evidence_split") {
    return <EvidenceRailOverlay {...common} />;
  }
  if (event.component === "transition_bridge") {
    return <TransitionStripOverlay {...common} />;
  }
  return <QuoteOverlay {...common} />;
};

const OverlayShell = ({
  children,
  style,
  event,
  accent,
  shade = "bottom",
}: {
  children: ReactNode;
  style: CSSProperties;
  event: PresentationEvent;
  accent: string;
  shade?: "bottom" | "right" | "none";
}) => {
  const frame = useCurrentFrame();
  const entrance = interpolate(frame, [0, 18], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const y = interpolate(frame, [0, 18], [22, 0], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{pointerEvents: "none"}}>
      {shade === "bottom" ? (
        <AbsoluteFill
          style={{
            background:
              "linear-gradient(180deg, transparent 48%, rgba(0,0,0,0.62) 100%)",
          }}
        />
      ) : null}
      {shade === "right" ? (
        <AbsoluteFill
          style={{
            background:
              "linear-gradient(90deg, transparent 42%, rgba(0,0,0,0.62) 100%)",
          }}
        />
      ) : null}
      <div
        style={{
          ...style,
          opacity: entrance,
          transform: [style.transform, `translateY(${y}px)`].filter(Boolean).join(" "),
        }}
      >
        <EventCueRail event={event} accent={accent} />
        {children}
      </div>
    </AbsoluteFill>
  );
};

type OverlayProps = {
  event: PresentationEvent;
  props: Record<string, unknown>;
  stylePack: StylePack;
  templateFamily: TemplateFamily;
  hasMedia: boolean;
};

const QuoteOverlay = ({event, props, stylePack}: OverlayProps) => {
  const quote = textProp(props, ["quote", "body", "title", "caption"], "");
  const attribution = textProp(props, ["attribution", "source"], "");
  const weight = weightProfile(event.weight);
  const variant = variantProfile(event.variant, stylePack);
  const placement = placementStyle(event.placement ?? "lower_left", {
    maxWidth: event.weight === "climax" ? 1280 : 1080,
  });

  return (
    <OverlayShell
      event={event}
      accent={variant.accent}
      shade="bottom"
      style={placement}
    >
      <div
        style={{
          width: weight.ruleWidth,
          height: 3,
          backgroundColor: variant.accent,
          marginBottom: 18,
          opacity: weight.opacity,
        }}
      />
      <div
        style={{
          color: variant.foreground,
          fontFamily: variant.fontFamily,
          fontSize: weight.quoteSize,
          lineHeight: variant.lineHeight,
          letterSpacing: 0,
          textShadow: variant.textShadow,
          whiteSpace: "pre-wrap",
          opacity: weight.opacity,
          transform: `scale(${useEventPulse(event)})`,
          transformOrigin: "left center",
        }}
      >
        <HighlightedText text={quote} event={event} accent={variant.accent} />
      </div>
      {attribution ? (
        <div
          style={{
            marginTop: 18,
            color: variant.accent,
            fontFamily: stylePack.fonts.mono,
            fontSize: 20,
            textTransform: "uppercase",
            letterSpacing: 1.8,
          }}
        >
          {attribution}
        </div>
      ) : null}
    </OverlayShell>
  );
};

const LowerThirdOverlay = ({event, props, stylePack}: OverlayProps) => {
  const source = textProp(props, ["source", "name", "title"], "Source");
  const context = textProp(props, ["context", "caption", "date"], "");
  const weight = weightProfile(event.weight);
  const variant = variantProfile(event.variant ?? "identity", stylePack);
  const placement = placementStyle(event.placement ?? "lower_left", {maxWidth: 760});

  return (
    <OverlayShell
      event={event}
      accent={variant.accent}
      shade="bottom"
      style={placement}
    >
      <div
        style={{
          borderLeft: `4px solid ${variant.accent}`,
          padding: "12px 0 12px 24px",
          background: "linear-gradient(90deg, rgba(0,0,0,0.58), transparent)",
          opacity: weight.opacity,
        }}
      >
        <div
          style={{
            color: variant.foreground,
            fontFamily: stylePack.fonts.display,
            fontSize: weight.lowerThirdSize,
            lineHeight: 1.05,
            textShadow: "0 4px 18px rgba(0,0,0,0.75)",
        }}
      >
          <HighlightedText text={source} event={event} accent={variant.accent} />
        </div>
        {context ? (
          <div
            style={{
              marginTop: 8,
              color: variant.accent,
              fontFamily: stylePack.fonts.mono,
              fontSize: 18,
              letterSpacing: 1.1,
            }}
          >
            <HighlightedText text={context} event={event} accent={variant.accent} />
          </div>
        ) : null}
      </div>
    </OverlayShell>
  );
};

const RecordOverlay = ({event, props, stylePack}: OverlayProps) => {
  const title = textProp(props, ["title", "source"], "Archive Note");
  const body = textProp(props, ["body", "quote", "caption"], "");
  const weight = weightProfile(event.weight);
  const variant = variantProfile(event.variant ?? "record", stylePack);
  const placement = placementStyle(event.placement ?? "right_rail", {
    width: event.weight === "climax" ? 700 : 620,
  });

  return (
    <OverlayShell
      event={event}
      accent={variant.accent}
      shade={event.placement === "lower_left" || event.placement === "lower_right" ? "bottom" : "right"}
      style={placement}
    >
      <div
        style={{
          color: stylePack.colors.ink,
          backgroundColor: variant.panel,
          border: `1px solid rgba(20,18,16,0.42)`,
          boxShadow: "0 20px 60px rgba(0,0,0,0.38)",
          padding: "34px 38px",
          opacity: weight.opacity,
        }}
      >
        <div
          style={{
            color: stylePack.colors.accent,
            fontFamily: stylePack.fonts.mono,
            fontSize: 17,
            textTransform: "uppercase",
            letterSpacing: 1.6,
        }}
      >
          <HighlightedText text={title} event={event} accent={stylePack.colors.accent} />
        </div>
        <div
          style={{
            marginTop: 22,
            fontFamily: stylePack.fonts.mono,
            fontSize: weight.bodySize,
            lineHeight: 1.32,
            whiteSpace: "pre-wrap",
        }}
      >
          <HighlightedText text={body} event={event} accent={stylePack.colors.accent} />
        </div>
      </div>
    </OverlayShell>
  );
};

const DataOverlay = ({event, props, stylePack}: OverlayProps) => {
  const value = textProp(props, ["value"], "1");
  const label = textProp(props, ["label", "title", "caption"], "");
  const weight = weightProfile(event.weight);
  const variant = variantProfile(event.variant ?? "detail", stylePack);
  const placement = placementStyle(event.placement ?? "top_right", {maxWidth: 440});

  return (
    <OverlayShell
      event={event}
      accent={variant.accent}
      shade="none"
      style={placement}
    >
      <div
        style={{
          backgroundColor: "rgba(10,10,10,0.72)",
          borderBottom: `3px solid ${variant.accent}`,
          padding: "24px 30px 26px",
          boxShadow: "0 14px 42px rgba(0,0,0,0.32)",
          opacity: weight.opacity,
          transform: `scale(${useEventPulse(event)})`,
          transformOrigin: "top right",
        }}
      >
        <div
          style={{
            color: stylePack.colors.signal,
            fontFamily: stylePack.fonts.mono,
            fontSize: 16,
            letterSpacing: 1.8,
            textTransform: "uppercase",
          }}
        >
          Key Detail
        </div>
        <div
          style={{
            marginTop: 12,
            color: variant.foreground,
            fontFamily: stylePack.fonts.display,
            fontSize: weight.dataSize,
            lineHeight: 0.98,
        }}
      >
          <HighlightedText text={value} event={event} accent={variant.accent} />
        </div>
        {label ? (
          <div
            style={{
              marginTop: 10,
              color: stylePack.colors.paper,
              fontFamily: stylePack.fonts.body,
              fontSize: 24,
              lineHeight: 1.15,
            }}
          >
            <HighlightedText text={label} event={event} accent={variant.accent} />
          </div>
        ) : null}
      </div>
    </OverlayShell>
  );
};

const EvidenceRailOverlay = ({event, props, stylePack}: OverlayProps) => {
  const title = textProp(props, ["title", "caption"], "Evidence");
  const items = textItems(props.items);
  const frame = useCurrentFrame();
  const weight = weightProfile(event.weight);
  const variant = variantProfile(event.variant ?? "evidence", stylePack);
  const placement = placementStyle(event.placement ?? "right_rail", {
    width: event.weight === "climax" ? 720 : 650,
  });

  return (
    <OverlayShell
      event={event}
      accent={variant.accent}
      shade={event.placement === "lower_left" || event.placement === "lower_right" ? "bottom" : "right"}
      style={placement}
    >
      <div
        style={{
          color: stylePack.colors.paper,
          backgroundColor: "rgba(11,10,9,0.72)",
          borderLeft: `4px solid ${variant.accent}`,
          padding: "32px 36px",
          boxShadow: "0 20px 64px rgba(0,0,0,0.42)",
          opacity: weight.opacity,
        }}
      >
        <div
          style={{
            color: variant.accent,
            fontFamily: stylePack.fonts.mono,
            fontSize: 18,
            letterSpacing: 1.4,
            textTransform: "uppercase",
          }}
        >
          <HighlightedText text={title} event={event} accent={variant.accent} />
        </div>
        <div style={{marginTop: 24}}>
          {items.map((item, index) => (
            <EvidenceItem
              key={`${item.text}-${index}`}
              event={event}
              item={item}
              index={index}
              frame={frame}
              stylePack={stylePack}
              weight={weight}
              accent={variant.accent}
            />
          ))}
        </div>
      </div>
    </OverlayShell>
  );
};

const EvidenceItem = ({
  event,
  item,
  index,
  frame,
  stylePack,
  weight,
  accent,
}: {
  event: PresentationEvent;
  item: TextItem;
  index: number;
  frame: number;
  stylePack: StylePack;
  weight: ReturnType<typeof weightProfile>;
  accent: string;
}) => {
  const timing = event.childTimings.find(
    (candidate) => candidate.key === `items.${index}` || candidate.index === index,
  );
  const from = timing?.from_frame ?? index * 14;
  const opacity = interpolate(frame, [from, from + 12], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });
  const x = interpolate(frame, [from, from + 12], [18, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.16, 1, 0.3, 1),
  });

  return (
    <div
              style={{
                display: "grid",
                gridTemplateColumns: "34px 1fr",
                gap: 16,
                marginTop: index === 0 ? 0 : 18,
        opacity,
        transform: `translateX(${x}px)`,
              }}
            >
              <span
                style={{
                  color: stylePack.colors.accent,
                  fontFamily: stylePack.fonts.mono,
                  fontSize: 18,
                }}
              >
                {String(index + 1).padStart(2, "0")}
              </span>
              <span
                style={{
                  fontFamily: stylePack.fonts.display,
                  fontSize: weight.evidenceSize,
                  lineHeight: 1.12,
                  textShadow: "0 3px 12px rgba(0,0,0,0.65)",
                }}
              >
        <HighlightedText
          text={item.text}
          event={event}
          accent={accent}
          anchor={item.anchor}
        />
              </span>
            </div>
  );
};

const TransitionStripOverlay = ({event, props, stylePack}: OverlayProps) => {
  const title = textProp(props, ["title", "caption"], "A shift in the story");
  const caption = textProp(props, ["caption"], "");
  const weight = weightProfile(event.weight);
  const variant = variantProfile(event.variant ?? "chapter", stylePack);

  return (
    <OverlayShell
      event={event}
      accent={variant.accent}
      shade="bottom"
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        bottom: 0,
        padding: "30px 98px 42px",
        background:
          "linear-gradient(90deg, rgba(0,0,0,0.72), rgba(0,0,0,0.38), transparent)",
      }}
    >
      <div style={{display: "flex", alignItems: "center", gap: 26}}>
        <div style={{width: weight.ruleWidth, height: 3, backgroundColor: variant.accent}} />
        <div>
          <div
            style={{
              color: variant.foreground,
              fontFamily: variant.fontFamily,
              fontSize: weight.bridgeSize,
              lineHeight: 1.05,
            }}
          >
            <HighlightedText text={title} event={event} accent={variant.accent} />
          </div>
          {caption && caption !== title ? (
            <div
              style={{
                marginTop: 6,
                color: stylePack.colors.signal,
                fontFamily: stylePack.fonts.mono,
                fontSize: 16,
                letterSpacing: 1.1,
              }}
            >
              <HighlightedText text={caption} event={event} accent={variant.accent} />
            </div>
          ) : null}
        </div>
      </div>
    </OverlayShell>
  );
};

const EventCueRail = ({
  event,
  accent,
}: {
  event: PresentationEvent;
  accent: string;
}) => {
  const frame = useCurrentFrame();
  const progress = interpolate(
    frame,
    [0, Math.max(1, event.durationInFrames)],
    [0, 1],
    {extrapolateLeft: "clamp", extrapolateRight: "clamp"},
  );
  const timings = event.childTimings.slice(0, 5);
  return (
    <div
      style={{
        width: 180,
        height: 3,
        backgroundColor: "rgba(255,255,255,0.18)",
        marginBottom: 16,
        position: "relative",
      }}
    >
      <div
        style={{
          width: `${progress * 100}%`,
          height: "100%",
          backgroundColor: accent,
          boxShadow: `0 0 18px ${accent}88`,
        }}
      />
      {timings.map((timing) => {
        const left = (timing.from_frame / Math.max(1, event.durationInFrames)) * 100;
        const active = frame >= timing.from_frame;
        return (
          <div
            key={`${timing.key}-${timing.from_frame}`}
            style={{
              position: "absolute",
              left: `${left}%`,
              top: -5,
              width: 3,
              height: 13,
              backgroundColor: active ? accent : "rgba(255,255,255,0.38)",
              boxShadow: active ? `0 0 14px ${accent}` : "none",
            }}
          />
        );
      })}
    </div>
  );
};

const useEventPulse = (event: PresentationEvent) => {
  const frame = useCurrentFrame();
  const pulseFrame = firstBeatFrame(event);
  if (pulseFrame === null) {
    return 1;
  }
  return interpolate(frame, [pulseFrame, pulseFrame + 8, pulseFrame + 20], [1, 1.035, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
};

const firstBeatFrame = (event: PresentationEvent) => {
  if (event.childTimings.length > 0) {
    return event.childTimings[0].from_frame;
  }
  if (typeof event.metadata.start_sec === "number") {
    return 0;
  }
  return null;
};

const HighlightedText = ({
  text,
  event,
  accent,
  anchor,
}: {
  text: string;
  event: PresentationEvent;
  accent: string;
  anchor?: string;
}) => {
  const resolvedAnchor = anchor || highlightAnchor(event);
  if (!resolvedAnchor) {
    return <>{text}</>;
  }

  const normalizedText = text.toLocaleLowerCase();
  const normalizedAnchor = resolvedAnchor.toLocaleLowerCase();
  const index = normalizedText.indexOf(normalizedAnchor);
  if (index < 0) {
    return <>{text}</>;
  }

  const before = text.slice(0, index);
  const highlighted = text.slice(index, index + resolvedAnchor.length);
  const after = text.slice(index + resolvedAnchor.length);

  return (
    <>
      {before}
      <span
        style={{
          color: accent,
          textShadow: `0 0 18px ${accent}66, 0 4px 18px rgba(0,0,0,0.72)`,
        }}
      >
        {highlighted}
      </span>
      {after}
    </>
  );
};

const highlightAnchor = (event: PresentationEvent): string => {
  const propAnchor = textFromUnknown(event.props.highlight)
    || textFromUnknown(event.props.highlightText)
    || textFromUnknown(event.props.anchor);
  if (propAnchor) {
    return propAnchor;
  }

  const metadataAnchor = textFromUnknown(event.metadata.anchor)
    || textFromUnknown(event.metadata.anchor_text)
    || textFromUnknown(event.metadata.anchorText);
  if (metadataAnchor) {
    return metadataAnchor;
  }

  const trigger = event.metadata.trigger;
  if (trigger && typeof trigger === "object" && !Array.isArray(trigger)) {
    return textFromUnknown((trigger as Record<string, unknown>).phrase);
  }
  return "";
};

const textFromUnknown = (value: unknown): string => {
  if (typeof value !== "string") {
    return "";
  }
  return value.trim();
};

const textProp = (
  props: Record<string, unknown>,
  keys: string[],
  fallback: string,
) => {
  for (const key of keys) {
    const value = props[key];
    if (typeof value === "string" && value.trim()) {
      return value;
    }
    if (typeof value === "number" && Number.isFinite(value)) {
      return String(value);
    }
  }
  return fallback;
};

type TextItem = {
  text: string;
  anchor?: string;
};

const textItems = (value: unknown): TextItem[] => {
  if (Array.isArray(value)) {
    const items = value.flatMap((item): TextItem[] => {
      if (typeof item === "string" && item.trim().length > 0) {
        return [{text: item.trim()}];
      }
      if (!item || typeof item !== "object" || Array.isArray(item)) {
        return [];
      }
      const text = (item as Record<string, unknown>).text;
      if (typeof text !== "string" || !text.trim()) {
        return [];
      }
      const anchor = (item as Record<string, unknown>).anchor;
      return [{
        text: text.trim(),
        anchor: typeof anchor === "string" && anchor.trim() ? anchor.trim() : undefined,
      }];
    });
    if (items.length > 0) {
      return items.slice(0, 4);
    }
  }
  return [{text: "Evidence point"}];
};

const placementStyle = (
  placement: PresentationEvent["placement"],
  size: Pick<CSSProperties, "maxWidth" | "width"> = {},
): CSSProperties => {
  const base: CSSProperties = {position: "absolute", ...size};
  if (placement === "lower_right") {
    return {...base, right: 96, bottom: 78};
  }
  if (placement === "center_low") {
    return {
      ...base,
      left: "50%",
      bottom: 92,
      width: size.width,
      maxWidth: size.maxWidth ?? 1180,
      transform: "translateX(-50%)",
      textAlign: "center",
    };
  }
  if (placement === "right_rail") {
    return {...base, right: 82, top: 132, width: size.width ?? 650};
  }
  if (placement === "top_right") {
    return {...base, right: 92, top: 82};
  }
  if (placement === "bottom_strip") {
    return {
      ...base,
      left: 0,
      right: 0,
      bottom: 0,
    };
  }
  return {...base, left: 96, bottom: 78};
};

const weightProfile = (weight: PresentationEvent["weight"]) => {
  if (weight === "subtle") {
    return {
      opacity: 0.86,
      quoteSize: 42,
      lowerThirdSize: 34,
      bodySize: 24,
      dataSize: 46,
      evidenceSize: 27,
      bridgeSize: 32,
      ruleWidth: 72,
    };
  }
  if (weight === "strong") {
    return {
      opacity: 1,
      quoteSize: 62,
      lowerThirdSize: 46,
      bodySize: 31,
      dataSize: 66,
      evidenceSize: 36,
      bridgeSize: 42,
      ruleWidth: 112,
    };
  }
  if (weight === "climax") {
    return {
      opacity: 1,
      quoteSize: 72,
      lowerThirdSize: 52,
      bodySize: 34,
      dataSize: 76,
      evidenceSize: 40,
      bridgeSize: 50,
      ruleWidth: 140,
    };
  }
  return {
    opacity: 0.94,
    quoteSize: 54,
    lowerThirdSize: 42,
    bodySize: 28,
    dataSize: 58,
    evidenceSize: 32,
    bridgeSize: 38,
    ruleWidth: 96,
  };
};

const variantProfile = (
  variant: PresentationEvent["variant"],
  stylePack: StylePack,
) => {
  if (variant === "scripture") {
    return {
      foreground: stylePack.colors.paper,
      accent: stylePack.colors.signal,
      panel: "rgba(246,241,229,0.94)",
      fontFamily: stylePack.fonts.display,
      lineHeight: 1.14,
      textShadow: "0 5px 24px rgba(0,0,0,0.82)",
    };
  }
  if (variant === "interrogation") {
    return {
      foreground: stylePack.colors.paper,
      accent: stylePack.colors.accent,
      panel: "rgba(18,16,14,0.9)",
      fontFamily: stylePack.fonts.display,
      lineHeight: 1.06,
      textShadow: "0 5px 18px rgba(0,0,0,0.9)",
    };
  }
  if (variant === "mourning" || variant === "whisper") {
    return {
      foreground: "rgba(246,241,229,0.9)",
      accent: "rgba(211,184,132,0.82)",
      panel: "rgba(246,241,229,0.88)",
      fontFamily: stylePack.fonts.display,
      lineHeight: 1.16,
      textShadow: "0 7px 28px rgba(0,0,0,0.9)",
    };
  }
  if (variant === "record") {
    return {
      foreground: stylePack.colors.paper,
      accent: stylePack.colors.accent,
      panel: "rgba(246,241,229,0.92)",
      fontFamily: stylePack.fonts.mono,
      lineHeight: 1.2,
      textShadow: "0 5px 22px rgba(0,0,0,0.75)",
    };
  }
  return {
    foreground: stylePack.colors.paper,
    accent: stylePack.colors.accent,
    panel: "rgba(246,241,229,0.92)",
    fontFamily: stylePack.fonts.display,
    lineHeight: 1.08,
    textShadow: "0 5px 22px rgba(0,0,0,0.8)",
  };
};
