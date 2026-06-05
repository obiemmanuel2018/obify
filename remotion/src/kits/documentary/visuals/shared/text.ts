export const firstText = (
  props: Record<string, unknown>,
  keys: string[],
  fallback: string,
) => {
  for (const key of keys) {
    const value = props[key];
    if (typeof value === "string" && value.trim()) {
      return value;
    }
  }
  return fallback;
};

export const textItems = (value: unknown, fallback: string[]) => {
  if (Array.isArray(value)) {
    const items = value.filter(
      (item): item is string => typeof item === "string" && item.trim().length > 0,
    );
    if (items.length > 0) {
      return items;
    }
  }
  return fallback;
};
