import {AbsoluteFill} from "remotion";
import type {ReactNode} from "react";
import type {PresentationEvent, StylePack} from "../../schema";
import {NewsPanel, firstText, textItems} from "./shared";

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

const NewsHeadlineOverlay = ({event, stylePack}: OverlayProps) => (
  <Shell>
    <NewsPanel style={{maxWidth: 1340, padding: "28px 34px", background: "rgba(17,20,24,0.88)", borderLeft: `8px solid ${stylePack.colors.accent}`}}>
      <Eyebrow stylePack={stylePack} text="Latest" />
      <div style={{fontFamily: stylePack.fonts.display, fontSize: 72, fontWeight: 900, lineHeight: 0.98}}>
        {firstText(event.props, ["title", "headline"], "Developing story")}
      </div>
    </NewsPanel>
  </Shell>
);

const NewsSourceOverlay = ({event, stylePack}: OverlayProps) => (
  <Shell>
    <NewsPanel style={{maxWidth: 920, padding: "18px 24px", background: "rgba(17,20,24,0.9)", borderLeft: `7px solid ${stylePack.colors.accent}`}}>
      <Eyebrow stylePack={stylePack} text="Source" />
      <div style={{fontFamily: stylePack.fonts.display, fontSize: 40, fontWeight: 800}}>
        {firstText(event.props, ["source", "title"], "Source")}
      </div>
      <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 18, marginTop: 6}}>
        {firstText(event.props, ["context", "date", "caption"], "")}
      </div>
    </NewsPanel>
  </Shell>
);

const NewsFactOverlay = ({event, stylePack}: OverlayProps) => (
  <Shell align="right">
    <NewsPanel style={{width: 490, padding: "24px 28px", background: "rgba(17,20,24,0.92)", borderTop: `7px solid ${stylePack.colors.accent}`}}>
      <Eyebrow stylePack={stylePack} text="Fact Check" />
      <div style={{fontFamily: stylePack.fonts.display, fontSize: 78, fontWeight: 900, lineHeight: 0.9}}>
        {firstText(event.props, ["value"], "0")}
      </div>
      <div style={{fontFamily: stylePack.fonts.body, fontSize: 24, marginTop: 14}}>
        {firstText(event.props, ["label", "caption", "title"], "Reported fact")}
      </div>
    </NewsPanel>
  </Shell>
);

const NewsComparisonOverlay = ({event, stylePack}: OverlayProps) => {
  const items = textItems(event.props);
  return (
    <Shell align="right">
      <NewsPanel style={{width: 690, padding: "24px 28px", background: "rgba(17,20,24,0.92)", borderTop: `7px solid ${stylePack.colors.accent}`}}>
        <Eyebrow stylePack={stylePack} text="Comparison" />
        {[items[0] ?? "Earlier", items[1] ?? "Latest"].map((item, index) => (
          <div key={`${item}-${index}`} style={{borderTop: "1px solid rgba(255,255,255,0.18)", fontFamily: stylePack.fonts.display, fontSize: 31, fontWeight: 800, marginTop: 12, paddingTop: 12}}>
            <span style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 17, marginRight: 18}}>{index === 0 ? "EARLIER" : "LATEST"}</span>
            {item}
          </div>
        ))}
      </NewsPanel>
    </Shell>
  );
};

const NewsChartOverlay = ({event, stylePack}: OverlayProps) => (
  <Shell align="right">
    <NewsPanel style={{width: 640, padding: "24px 28px", background: "rgba(17,20,24,0.92)", borderTop: `7px solid ${stylePack.colors.accent}`}}>
      <Eyebrow stylePack={stylePack} text="Data" />
      <div style={{fontFamily: stylePack.fonts.display, fontSize: 36, fontWeight: 800}}>
        {firstText(event.props, ["title", "caption"], "Reported trend")}
      </div>
      <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 19, marginTop: 16}}>
        Renderer-controlled chart
      </div>
    </NewsPanel>
  </Shell>
);

type OverlayProps = {event: PresentationEvent; stylePack: StylePack};

const Shell = ({children, align = "left"}: {children: ReactNode; align?: "left" | "right"}) => (
  <AbsoluteFill style={{justifyContent: "flex-end", alignItems: align === "right" ? "flex-end" : "flex-start", padding: "0 84px 72px", pointerEvents: "none"}}>
    {children}
  </AbsoluteFill>
);

const Eyebrow = ({stylePack, text}: {stylePack: StylePack; text: string}) => (
  <div style={{color: stylePack.colors.accent, fontFamily: stylePack.fonts.mono, fontSize: 17, fontWeight: 800, letterSpacing: 2.5, marginBottom: 10, textTransform: "uppercase"}}>
    {text}
  </div>
);
