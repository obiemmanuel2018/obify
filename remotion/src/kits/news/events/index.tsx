import {AbsoluteFill, Easing, interpolate, useCurrentFrame} from "remotion";
import type {ReactNode} from "react";
import type {EventManifest} from "../../../registry/eventRegistry";
import type {PresentationEvent, StylePack} from "../../../schema";
import {NewsPanel, firstText, textItems} from "../visuals/shared";

export const NEWS_NATIVE_EVENT_COMPONENTS = new Set<PresentationEvent["component"]>([
  "headline_card",
  "chapter_card",
  "source_lower_third",
  "fact_card",
  "data_moment",
  "comparison_card",
  "simple_chart",
]);

export const NewsEventOverlay = ({
  event,
  stylePack,
}: {
  event: PresentationEvent;
  stylePack: StylePack;
}) => {
  if (event.component === "headline_card" || event.component === "chapter_card") {
    return <NewsHeadlineOverlay event={event} stylePack={stylePack} />;
  }
  if (event.component === "source_lower_third") {
    return <NewsSourceOverlay event={event} stylePack={stylePack} />;
  }
  if (event.component === "fact_card" || event.component === "data_moment") {
    return <NewsFactOverlay event={event} stylePack={stylePack} />;
  }
  if (event.component === "comparison_card") {
    return <NewsComparisonOverlay event={event} stylePack={stylePack} />;
  }
  if (event.component === "simple_chart") {
    return <NewsChartOverlay event={event} stylePack={stylePack} />;
  }
  return null;
};

export const newsEventManifest: EventManifest = {
  family: "news",
  components: Object.fromEntries(
    [...NEWS_NATIVE_EVENT_COMPONENTS].map((component) => [component, NewsEventOverlay]),
  ),
};

const NewsHeadlineOverlay = ({event, stylePack}: OverlayProps) => (
  <Shell align="left">
    <NewsPanel style={{maxWidth: 980, padding: "20px 24px", background: "rgba(17,20,24,0.68)", borderLeft: `5px solid ${stylePack.colors.accent}`}}>
      <NewsCueRail event={event} stylePack={stylePack} />
      <div style={{fontFamily: editorialFont(stylePack), fontSize: 42, fontWeight: 760, lineHeight: 1.02, letterSpacing: 0}}>
        {limitText(firstText(event.props, ["title", "headline"], "Developing story"), 68)}
      </div>
    </NewsPanel>
  </Shell>
);

const NewsSourceOverlay = ({event, stylePack}: OverlayProps) => (
  <Shell align="right" vertical="top">
    <NewsPanel style={{width: 520, padding: "13px 16px 14px", background: "rgba(10,12,15,0.56)", borderTop: `3px solid ${stylePack.colors.accent}`}}>
      <MiniCueRail event={event} stylePack={stylePack} />
      <div style={{fontFamily: editorialFont(stylePack), fontSize: 22, fontWeight: 760, lineHeight: 1.08, letterSpacing: 0}}>
        {limitText(firstText(event.props, ["source", "title"], "Source"), 42)}
      </div>
      <div style={{color: stylePack.colors.paper, fontFamily: editorialFont(stylePack), fontSize: 15, lineHeight: 1.18, marginTop: 5, opacity: 0.72}}>
        {limitText(firstText(event.props, ["context", "date", "caption"], ""), 58)}
      </div>
    </NewsPanel>
  </Shell>
);

const NewsFactOverlay = ({event, stylePack}: OverlayProps) => {
  const frame = useCurrentFrame();
  const beat = firstBeatFrame(event);
  const scale = beat === null ? 1 : interpolate(frame, [beat, beat + 8, beat + 18], [1, 1.07, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <Shell align="right">
      <NewsPanel style={{width: 380, padding: "16px 18px", background: "rgba(10,12,15,0.62)", borderTop: `4px solid ${stylePack.colors.accent}`}}>
        <MiniCueRail event={event} stylePack={stylePack} />
        <div style={{fontFamily: editorialFont(stylePack), fontSize: 48, fontWeight: 780, lineHeight: 0.94, transform: `scale(${scale})`, transformOrigin: "left center"}}>
          {limitText(firstText(event.props, ["value"], "0"), 12)}
        </div>
        <div style={{fontFamily: editorialFont(stylePack), fontSize: 18, lineHeight: 1.16, marginTop: 8, opacity: 0.82}}>
          {limitText(firstText(event.props, ["label", "caption", "title"], "Reported fact"), 54)}
        </div>
      </NewsPanel>
    </Shell>
  );
};

const NewsComparisonOverlay = ({event, stylePack}: OverlayProps) => {
  const items = textItems(event.props);
  return (
    <Shell align="right" vertical="center">
      <NewsPanel style={{width: 470, color: stylePack.colors.paper, padding: "15px 17px 17px", background: "rgba(10,12,15,0.58)", borderTop: `3px solid ${stylePack.colors.accent}`}}>
        <MiniCueRail event={event} stylePack={stylePack} />
        {[items[0] ?? "Earlier", items[1] ?? "Latest"].map((item, index) => (
          <NewsTimedRow key={`${item}-${index}`} event={event} index={index} stylePack={stylePack}>
            <span style={{color: index === 0 ? stylePack.colors.signal : stylePack.colors.accent, fontFamily: editorialFont(stylePack), fontSize: 12, fontWeight: 800, marginRight: 10, textTransform: "uppercase"}}>{index === 0 ? "Earlier" : "Latest"}</span>
            {limitText(item, 54)}
          </NewsTimedRow>
        ))}
      </NewsPanel>
    </Shell>
  );
};

const NewsChartOverlay = ({event, stylePack}: OverlayProps) => (
  <Shell align="right" vertical="top">
    <NewsPanel style={{width: 430, padding: "14px 16px", background: "rgba(10,12,15,0.56)", borderTop: `3px solid ${stylePack.colors.accent}`}}>
      <MiniCueRail event={event} stylePack={stylePack} />
      <div style={{fontFamily: editorialFont(stylePack), fontSize: 24, fontWeight: 760, lineHeight: 1.08}}>
        {limitText(firstText(event.props, ["title", "caption"], "Reported trend"), 52)}
      </div>
    </NewsPanel>
  </Shell>
);

type OverlayProps = {event: PresentationEvent; stylePack: StylePack};

const Shell = ({
  children,
  align = "left",
  vertical = "bottom",
}: {
  children: ReactNode;
  align?: "left" | "right";
  vertical?: "top" | "center" | "bottom";
}) => (
  <AbsoluteFill style={{justifyContent: verticalAlign(vertical), alignItems: align === "right" ? "flex-end" : "flex-start", padding: "72px 84px", pointerEvents: "none"}}>
    {children}
  </AbsoluteFill>
);

const NewsCueRail = ({event, stylePack}: {event: PresentationEvent; stylePack: StylePack}) => {
  const frame = useCurrentFrame();
  const progress = interpolate(frame, [0, Math.max(1, event.durationInFrames)], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div style={{height: 4, background: "rgba(255,255,255,0.18)", marginBottom: 14, position: "relative"}}>
      <div style={{height: "100%", width: `${progress * 100}%`, background: stylePack.colors.accent}} />
      {event.childTimings.slice(0, 5).map((timing) => (
        <div
          key={`${timing.key}-${timing.from_frame}`}
          style={{
            position: "absolute",
            top: -4,
            left: `${(timing.from_frame / Math.max(1, event.durationInFrames)) * 100}%`,
            width: 3,
            height: 12,
            background: frame >= timing.from_frame ? stylePack.colors.signal : "rgba(255,255,255,0.45)",
          }}
        />
      ))}
    </div>
  );
};

const MiniCueRail = ({event, stylePack}: {event: PresentationEvent; stylePack: StylePack}) => {
  const frame = useCurrentFrame();
  const progress = interpolate(frame, [0, Math.max(1, event.durationInFrames)], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div style={{height: 2, background: "rgba(255,255,255,0.15)", marginBottom: 9}}>
      <div style={{height: "100%", width: `${progress * 100}%`, background: stylePack.colors.accent}} />
    </div>
  );
};

const NewsTimedRow = ({
  event,
  index,
  stylePack,
  children,
}: {
  event: PresentationEvent;
  index: number;
  stylePack: StylePack;
  children: ReactNode;
}) => {
  const frame = useCurrentFrame();
  const timing = event.childTimings.find(
    (candidate) => candidate.index === index || candidate.key === `items.${index}`,
  );
  const from = timing?.from_frame ?? index * 12;
  const opacity = interpolate(frame, [from, from + 12], [0, 1], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const x = interpolate(frame, [from, from + 12], [18, 0], {
    easing: Easing.bezier(0.16, 1, 0.3, 1),
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <div
      style={{
        borderTop: "1px solid rgba(255,255,255,0.18)",
        fontFamily: editorialFont(stylePack),
        fontSize: 19,
        fontWeight: 680,
        color: stylePack.colors.paper,
        lineHeight: 1.14,
        marginTop: 9,
        paddingTop: 9,
        opacity: opacity * 0.9,
        textShadow: "0 3px 14px rgba(0,0,0,0.52)",
        transform: `translateX(${x}px)`,
      }}
    >
      {children}
    </div>
  );
};

const firstBeatFrame = (event: PresentationEvent) =>
  event.childTimings.length > 0 ? event.childTimings[0].from_frame : null;

const editorialFont = (stylePack: StylePack) =>
  `${stylePack.fonts.body}, Aptos, "Segoe UI", Inter, Arial, sans-serif`;

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;

const verticalAlign = (vertical: "top" | "center" | "bottom") => {
  if (vertical === "top") {
    return "flex-start";
  }
  if (vertical === "center") {
    return "center";
  }
  return "flex-end";
};
