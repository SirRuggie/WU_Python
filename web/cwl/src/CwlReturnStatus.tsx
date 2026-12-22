import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { RaffleAccount } from "./bonusRaffle";

export default function CwlReturnStatus({
  account,
  seasonId,
  open = true,
  revision,
  onStrikeWarning,
}: {
  account: RaffleAccount;
  seasonId?: string;
  open?: boolean;
  revision?: number;
  onStrikeWarning?: (message: string) => void;
}) {
  const reportWarning = useRef(onStrikeWarning);
  reportWarning.current = onStrikeWarning;
  const key = `${seasonId || ""}:${account.tag}:${revision ?? ""}`;
  const [result, setResult] = useState<{
    key: string;
    status: RaffleAccount["return_status"];
  } | null>(null);
  useEffect(() => {
    if (!open || !seasonId) return;
    reportWarning.current?.("");
    const controller = new AbortController();
    let current = true;
    void api<{
      tag: string;
      revision?: number;
      strike_warning?: string;
      strike_warning_tag?: string;
      return_status: RaffleAccount["return_status"];
    }>(
      `/seasons/${encodeURIComponent(seasonId)}/bonus-raffle/return-status?tag=${encodeURIComponent(account.tag)}`,
      "GET",
      undefined,
      { signal: controller.signal },
    )
      .then((data) => {
        if (
          current &&
          data.tag === account.tag &&
          (revision === undefined || data.revision === revision)
        ) {
          setResult({ key, status: data.return_status });
          reportWarning.current?.(
            data.strike_warning_tag === account.tag
              ? data.strike_warning || ""
              : "",
          );
        }
      })
      .catch(() => {
        if (current && !controller.signal.aborted) {
          setResult({ key, status: undefined });
          reportWarning.current?.("Strike status unavailable");
        }
      });
    return () => {
      current = false;
      controller.abort();
    };
  }, [open, seasonId, account.tag, account.fwa_member, revision, key]);
  const status = result?.key === key ? result.status : account.return_status;
  if (status?.state === "home") return <p className="small">Home</p>;
  if (status?.state !== "away") return null;
  return <p className="small">Still away</p>;
}
