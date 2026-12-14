import type { PreviewPart } from "../DiscordPreview";
export function componentsPreview(
  value: unknown,
  formatText: (text: string) => string = (text) => text,
): PreviewPart[] {
  if (value && typeof value === "object" && "components" in value)
    return componentsPreview(value.components, formatText);
  if (!Array.isArray(value)) return [];
  return value.flatMap((raw): PreviewPart[] => {
    if (!raw || typeof raw !== "object") return [];
    const part = raw as Record<string, unknown>;
    const children = componentsPreview(part.components, formatText);
    if (part.type === 10 && typeof part.content === "string")
      return [{ type: "text", text: formatText(part.content) }];
    if (part.type === 17)
      return [
        {
          type: "container",
          children,
          accent:
            typeof part.accent_color === "number"
              ? `#${part.accent_color.toString(16).padStart(6, "0")}`
              : undefined,
        },
      ];
    if (part.type === 14)
      return [
        {
          type: "separator",
          divider: part.divider !== false,
          spacing: part.spacing === 2 ? 2 : 1,
        },
      ];
    if (part.type === 1) return [{ type: "row", children }];
    if (part.type === 2)
      return [
        {
          type: "button",
          label: typeof part.label === "string" ? part.label : "Button",
          style: typeof part.style === "number" ? part.style : undefined,
          url: typeof part.url === "string" ? part.url : undefined,
        },
      ];
    if (part.type === 9) return [{ type: "section", children }];
    if (part.type === 12 && Array.isArray(part.items))
      return [
        {
          type: "media",
          items: part.items.flatMap((item) => {
            if (!item || typeof item !== "object") return [];
            const media = item as {
              media?: { url?: unknown };
              description?: unknown;
            };
            return [
              {
                url:
                  typeof media.media?.url === "string" ? media.media.url : null,
                ...(media.media?.url === "attachment://Gold_Footer.png"
                  ? { bundledImage: "gold-footer" as const }
                  : {}),
                description:
                  typeof media.description === "string"
                    ? media.description
                    : undefined,
              },
            ];
          }),
        },
      ];
    return [];
  });
}
