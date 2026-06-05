export const firstText = (
  props: Record<string, unknown>,
  keys: string[],
  fallback = "",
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

export const textItems = (props: Record<string, unknown>) => {
  const items = props.items;
  if (!Array.isArray(items)) {
    return [];
  }
  return items.flatMap((item): string[] => {
    if (typeof item === "string" && item.trim()) {
      return [item.trim()];
    }
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      return [];
    }
    const text = (item as Record<string, unknown>).text;
    return typeof text === "string" && text.trim() ? [text.trim()] : [];
  });
};

export const sourceLine = (props: Record<string, unknown>) =>
  firstText(props, ["source", "attribution", "context"], "");
