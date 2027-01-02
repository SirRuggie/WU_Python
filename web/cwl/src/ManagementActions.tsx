import { useEffect, useRef } from "react";
import { api } from "./api";
import {
  sendReviewMatches,
  sendReviewText,
  sendReviewValues,
  type ReturnSendReview,
} from "./returns/model";
import { Button } from "./rosterUi/primitives";
import useManagementActionRunner, {
  type ManagementActionRunnerProps,
} from "./useManagementActionRunner";
type Props = ManagementActionRunnerProps & { fwaPoints?: boolean };

export default function ManagementActions(props: Props) {
  const { fwaPoints = false, document, busy, dirty, statusUrl } = props;
  const runAction = useManagementActionRunner(props);
  const reviewing = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const context = JSON.stringify([document.id, document.revision]);
  const currentContext = useRef(context);
  currentContext.current = context;
  const run = async (action: Parameters<typeof runAction>[0]) => {
    if (action.id !== "retry" || document.return_retry_operation !== "send")
      return runAction(action);
    if (reviewing.current || busy || statusUrl) return;
    reviewing.current = true;
    props.setBusy(true);
    props.setError("");
    try {
      const preview = await api<ReturnSendReview>(
        `${action.endpoint}/preview`,
        "POST",
        { revision: document.revision },
      );
      if (!mounted.current) return;
      if (currentContext.current !== context)
        throw new Error("Away players changed. Review again.");
      if (
        !preview ||
        !Array.isArray(preview.clans) ||
        !preview.clans.every((clan) => clan && typeof clan.key === "string") ||
        !sendReviewMatches(
          preview,
          document.revision,
          preview.clans.map((clan) => clan.key),
        )
      )
        throw new Error("Away players changed. Review again.");
      if (preview.clans.every((clan) => clan.away_count === 0)) {
        props.setActionResult({
          message: `${sendReviewText(preview.clans)}\nNobody away. Nothing sent.`,
        });
        return;
      }
      props.setBusy(false);
      await runAction(action, {
        reviewedValues: { send_preview: sendReviewValues(preview.clans) },
        confirm: sendReviewText(preview.clans),
        preserveLines: true,
        isReviewCurrent: () =>
          mounted.current && currentContext.current === context,
      });
    } catch (cause) {
      if (mounted.current)
        props.setError(
          cause instanceof Error
            ? cause.message
            : "Away players changed. Review again.",
        );
    } finally {
      reviewing.current = false;
      if (mounted.current) props.setBusy(false);
    }
  };
  const ActionButton = fwaPoints ? Button : "button";
  const enabled =
    document.fields.find((field) => field.key === "enabled")?.value === true;
  return (
    <div className={fwaPoints ? "fwa-points-monitor-action" : undefined}>
      {[false, true].map((advanced) => {
        const actions = (document.actions || []).filter(
          (action) =>
            !!action.advanced === advanced &&
            (!fwaPoints || action.id === (enabled ? "disable" : "enable")),
        );
        if (!actions.length) return null;
        const content = (
          <div>
            {actions.map((action) => (
              <div className="manage-action" key={action.id}>
                <>{action.description && <p>{action.description}</p>}</>
                {action.disabled_reason && (
                  <p id={`action-${action.id}-reason`}>
                    {action.disabled_reason}
                  </p>
                )}
                <ActionButton
                  className={action.primary ? "primary" : undefined}
                  aria-disabled={
                    busy ||
                    !!statusUrl ||
                    (dirty && !document.action_only) ||
                    !!action.disabled_reason
                  }
                  aria-describedby={
                    action.disabled_reason
                      ? `action-${action.id}-reason`
                      : undefined
                  }
                  disabled={
                    busy ||
                    !!statusUrl ||
                    (dirty && !document.action_only) ||
                    !!action.disabled_reason
                  }
                  onClick={() => void run(action)}
                >
                  {fwaPoints
                    ? enabled
                      ? "Pause monitoring"
                      : "Resume monitoring"
                    : action.label}
                </ActionButton>
              </div>
            ))}
          </div>
        );
        return advanced ? (
          <details className="manage-more-options" key="more">
            <summary>
              {document.id === "band_monitor" ? "Diagnostics" : "More options"}
            </summary>
            {content}
          </details>
        ) : (
          <div key="primary">{content}</div>
        );
      })}
    </div>
  );
}
