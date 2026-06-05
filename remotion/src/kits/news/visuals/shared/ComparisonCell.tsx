import type {StylePack} from "../../../../schema";

export const ComparisonCell = ({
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
  <div style={{background: "rgba(10,12,15,0.5)", border: "1px solid rgba(255,255,255,0.14)", borderTop: `3px solid ${emphasis ? stylePack.colors.accent : stylePack.colors.signal}`, padding: "16px 18px 18px", minHeight: 116}}>
    <div style={{color: emphasis ? stylePack.colors.accent : stylePack.colors.signal, fontFamily: `${stylePack.fonts.body}, Aptos, "Segoe UI", Inter, Arial, sans-serif`, fontSize: 13, fontWeight: 850, textTransform: "uppercase"}}>{label}</div>
    <div style={{fontFamily: `${stylePack.fonts.body}, Aptos, "Segoe UI", Inter, Arial, sans-serif`, fontSize: 24, fontWeight: 760, lineHeight: 1.08, marginTop: 10}}>{limitText(text, 66)}</div>
  </div>
);

const limitText = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, Math.max(0, max - 1)).trim()}...` : text;
