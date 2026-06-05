import type {StylePack} from "../../../../schema";

export const Eyebrow = ({stylePack, text}: {stylePack: StylePack; text: string}) => (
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

export const Caption = ({stylePack, text, compact = false}: {stylePack: StylePack; text: string; compact?: boolean}) => (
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

export const SourceTag = ({stylePack, text}: {stylePack: StylePack; text: string}) => (
  <div style={{color: stylePack.colors.signal, fontFamily: stylePack.fonts.mono, fontSize: 20, marginTop: 28}}>
    SOURCE: {text}
  </div>
);
