import { useEffect, useState } from "react";
import { ApiError, api } from "./api";
import DeclarationMisses from "./DeclarationMisses";
import {
  isDeclarationMisses,
  declarationMonth,
  type DeclarationMisses as Summary,
} from "./declarationMisses";

type Props = {
  tag: string;
  canRemove: boolean;
  busy: boolean;
  removeId: string;
  removeReason: string;
  setRemoveId: (id: string) => void;
  setRemoveReason: (reason: string) => void;
  leaveDraft: (action: () => void) => void;
  run: (
    action: () => Promise<unknown>,
    success: string,
    after?: () => void | Promise<void>,
  ) => Promise<void>;
};

export default function DeclarationMissHistory({
  tag,
  canRemove,
  busy,
  removeId,
  removeReason,
  setRemoveId,
  setRemoveReason,
  leaveDraft,
  run,
}: Props) {
  const [result, setResult] = useState<{ tag: string; data: Summary } | null>(
    null,
  );
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    setResult(null);
    setError("");
    void api<Summary>(
      `/strikes/accounts/${encodeURIComponent(tag)}/declaration-misses`,
      "GET",
      undefined,
      { signal: controller.signal },
    )
      .then((data) => {
        if (!isDeclarationMisses(data) || !Array.isArray(data.items))
          throw new Error("Invalid declaration summary");
        if (current) setResult({ tag, data });
      })
      .catch(() => {
        if (current && !controller.signal.aborted)
          setError("Missed declarations unavailable.");
      });
    return () => {
      current = false;
      controller.abort();
    };
  }, [tag, retry]);
  const data = result?.tag === tag ? result.data : null;
  const items = [...(data?.items || [])].sort((a, b) =>
    b.cycle.localeCompare(a.cycle),
  );
  return (
    <section className="declaration-misses-history">
      {error && (
        <p role="alert">
          {error}{" "}
          <button type="button" onClick={() => setRetry((value) => value + 1)}>
            Retry
          </button>
        </p>
      )}
      <DeclarationMisses data={data || undefined} />
      {items.length > 0 && (
        <details>
          <summary>Missed declaration history</summary>
          <ul>
            {items.map((item) => {
              const id = `declaration:${tag}:${item.cycle}`;
              return (
                <li key={item.cycle}>
                  <span>
                    {declarationMonth(item.cycle)}
                    {item.removed_at ? " · Removed" : ""}
                  </span>
                  {item.removed_at && item.remove_reason && (
                    <p>Removed · {item.remove_reason}</p>
                  )}
                  {canRemove && !item.removed_at && removeId !== id && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        leaveDraft(() => {
                          setRemoveId(id);
                          setRemoveReason("");
                        })
                      }
                    >
                      Remove {declarationMonth(item.cycle)}
                    </button>
                  )}
                  {canRemove && !item.removed_at && removeId === id && (
                    <form
                      onSubmit={(event) => {
                        event.preventDefault();
                        if (busy || !removeReason.trim()) return;
                        void run(
                          () =>
                            api("/strikes/declaration-misses/remove", "POST", {
                              tag,
                              cycle: item.cycle,
                              revision: item.revision,
                              reason: removeReason.trim(),
                            }).catch((cause: unknown) => {
                              if (
                                cause instanceof ApiError &&
                                cause.status === 409
                              )
                                setRetry((value) => value + 1);
                              if (
                                cause instanceof ApiError &&
                                [401, 403].includes(cause.status)
                              ) {
                                setResult(null);
                                setError("Missed declarations unavailable.");
                              }
                              throw cause;
                            }),
                          "Missed declaration removed.",
                          () => {
                            setRemoveId("");
                            setRemoveReason("");
                            setRetry((value) => value + 1);
                          },
                        );
                      }}
                    >
                      <label>
                        Why remove?
                        <input
                          required
                          maxLength={500}
                          disabled={busy}
                          value={removeReason}
                          onChange={(event) =>
                            setRemoveReason(event.target.value)
                          }
                        />
                      </label>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setRemoveId("");
                          setRemoveReason("");
                        }}
                      >
                        Cancel
                      </button>
                      <button disabled={busy || !removeReason.trim()}>
                        Confirm removal
                      </button>
                    </form>
                  )}
                </li>
              );
            })}
          </ul>
        </details>
      )}
    </section>
  );
}
