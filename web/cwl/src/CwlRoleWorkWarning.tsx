import AttentionSummary from "./AttentionSummary";

export type RoleWorkState = "ok" | "paused" | "unavailable";
export type RoleWorkStatus = {
  state: RoleWorkState;
  waiting: number | null;
  restart?: () => void;
  restarting?: boolean;
  notice?: string;
};

export default function CwlRoleWorkWarning({
  status,
}: {
  status: RoleWorkStatus | null;
}) {
  if (!status) return null;
  return (
    <>
      {status.notice && (
        <p className="notice" role="status">
          {status.notice}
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
              detail:
                "New signups do not get their role. Signups are safe." +
                (status.waiting !== null && status.waiting > 0
                  ? ` ${status.waiting} updates wait.`
                  : ""),
            },
          ]}
        />
      )}
    </>
  );
}
