export type DeclarationMiss = {
  cycle: string;
  revision: number;
  removed_at?: string | null;
  remove_reason?: string | null;
};
export type DeclarationMisses = {
  count: number;
  months: string[];
  items?: DeclarationMiss[];
};

export function declarationMonth(cycle: string) {
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(cycle)) return cycle;
  return new Date(cycle + "-01T00:00:00Z").toLocaleDateString("en-US", {
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function declarationMonths(data: DeclarationMisses) {
  return [...new Set(data.months)]
    .sort()
    .reverse()
    .map(declarationMonth)
    .join(", ");
}

export function isDeclarationMisses(
  value: unknown,
): value is DeclarationMisses {
  if (!value || typeof value !== "object") return false;
  const data = value as Record<string, unknown>;
  return (
    Number.isInteger(data.count) &&
    Number(data.count) >= 0 &&
    Array.isArray(data.months) &&
    data.months.every(
      (month) =>
        typeof month === "string" && /^\d{4}-(0[1-9]|1[0-2])$/.test(month),
    ) &&
    (data.items === undefined ||
      (Array.isArray(data.items) &&
        data.items.every(
          (item) =>
            item &&
            typeof item === "object" &&
            typeof item.cycle === "string" &&
            Number.isInteger(item.revision) &&
            (item.removed_at == null || typeof item.removed_at === "string") &&
            (item.remove_reason == null ||
              typeof item.remove_reason === "string"),
        )))
  );
}
