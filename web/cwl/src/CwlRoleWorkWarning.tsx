import { useEffect, useRef } from "react";
import AttentionSummary from "./AttentionSummary";
import "./CwlRoleWorkWarning.css";

export type RoleWorkState = "ok" | "paused" | "unavailable";
export type RoleWorkStatus = {
  state: RoleWorkState;
  waiting: number | null;
  restart?: () => void;
  restarting?: boolean;
  notice?: string;
  error?: string;
};

export default function CwlRoleWorkWarning({
  status,
}: {
  status: RoleWorkStatus | null;
}) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!status?.error) return;
    const active = document.activeElement;
    if (active !== document.body && !container.current?.contains(active))
      return;
    const button = container.current?.querySelector<HTMLButtonElement>(
      "button:not(:disabled)",
    );
    (
      button ||
      container.current?.querySelector<HTMLElement>("[data-restart-error]")
    )?.focus({ preventScroll: true });
  }, [status?.error, status?.restarting, status?.state]);
  if (!status || (status.state === "ok" && !status.notice && !status.error))
    return null;
  return (
    <div ref={container} className="cwl-role-work-notices">
      {status.notice && (
        <p
          className={
            status.notice === "Role work restarted."
              ? "notice success"
              : "notice"
          }
          role="status"
        >
          {status.notice}
        </p>
      )}
      {status.state === "ok" && status.error && (
        <p
          className="notice error cwl-role-work-error"
          role="alert"
          tabIndex={-1}
          data-restart-error
        >
          {status.error}
        </p>
      )}
      {status.state !== "ok" && (
        <AttentionSummary
          urgent
          tone="danger"
          items={[
            {
              title:
                status.state === "paused"
                  ? "CWL role updates are stopped"
                  : "CWL role updates are not running",
              action:
                status.state === "paused" && status.restart
                  ? {
                      label: "Restart role work",
                      onClick: status.restart,
                      disabled: status.restarting,
                    }
                  : undefined,
              detail: (
                <>
                  <span>
                    New signups do not get their role. Signups are safe.
                    {status.waiting !== null && status.waiting > 0
                      ? status.waiting === 1
                        ? " 1 update waits."
                        : ` ${status.waiting} updates wait.`
                      : ""}
                  </span>
                  {status.error && (
                    <span
                      role="alert"
                      tabIndex={-1}
                      data-restart-error
                      className="cwl-role-work-error"
                    >
                      {status.error}
                    </span>
                  )}
                </>
              ),
            },
          ]}
        />
      )}
    </div>
  );
}
