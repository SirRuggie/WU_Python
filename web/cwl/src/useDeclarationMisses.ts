import { useEffect, useState } from "react";
import { api } from "./api";
import {
  isDeclarationMisses,
  type DeclarationMisses,
} from "./declarationMisses";

export default function useDeclarationMisses(
  tags: string[],
  cycle?: string | null,
) {
  const key = [...new Set(tags)].sort().join(",");
  const query = new URLSearchParams({
    tags: key,
    before_cycle: cycle || "",
  }).toString();
  const [result, setResult] = useState<{
    query: string;
    accounts: Record<string, DeclarationMisses>;
    failed: boolean;
  } | null>(null);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!key || !cycle) return;
    const controller = new AbortController();
    let active = true;
    void api<{ accounts: (DeclarationMisses & { tag: string })[] }>(
      "/strikes/declaration-misses?" + query,
      "GET",
      undefined,
      { signal: controller.signal },
    )
      .then((data) => {
        if (
          !Array.isArray(data.accounts) ||
          !data.accounts.every(
            (item) => typeof item.tag === "string" && isDeclarationMisses(item),
          )
        )
          throw new Error("Invalid declaration summary");
        if (active)
          setResult({
            query,
            failed: false,
            accounts: Object.fromEntries(
              data.accounts.map((item) => [item.tag, item]),
            ),
          });
      })
      .catch(() => {
        if (active && !controller.signal.aborted)
          setResult({ query, accounts: {}, failed: true });
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [key, cycle, query, retry]);
  return {
    cycleMissing: !!key && !cycle,
    accounts: result?.query === query ? result.accounts : {},
    failed: result?.query === query && result.failed,
    retry: () => setRetry((value) => value + 1),
  };
}
