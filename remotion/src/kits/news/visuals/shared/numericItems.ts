import {firstText} from "./text";

export const numericItems = (props: Record<string, unknown>) => {
  const values = Array.isArray(props.values) ? props.values : Array.isArray(props.items) ? props.items : [];
  const parsed = values.flatMap((item, index): {label: string; value: number}[] => {
    if (typeof item === "number" && Number.isFinite(item)) {
      return [{label: String(index + 1), value: item}];
    }
    if (typeof item === "string" && item.trim()) {
      const match = item.match(/^(.*?)(?:\s*[:=]\s*)(-?\d+(?:\.\d+)?)$/);
      return match ? [{label: match[1].trim() || String(index + 1), value: Number(match[2])}] : [];
    }
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      return [];
    }
    const row = item as Record<string, unknown>;
    const value = typeof row.value === "number" ? row.value : Number(row.value);
    if (!Number.isFinite(value)) {
      return [];
    }
    return [{label: firstText(row, ["label"], String(index + 1)), value}];
  });
  return parsed.length > 0 ? parsed.slice(0, 6) : [{label: "Current", value: 1}];
};
