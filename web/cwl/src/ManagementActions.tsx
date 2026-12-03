import { Button } from "./rosterUi/primitives";
import useManagementActionRunner, {
  type ManagementActionRunnerProps,
} from "./useManagementActionRunner";
type Props = ManagementActionRunnerProps & { fwaPoints?: boolean };

export default function ManagementActions(props: Props) {
  const { fwaPoints = false, document, busy, dirty, statusUrl } = props;
  const runAction = useManagementActionRunner(props);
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
                  onClick={() => void runAction(action)}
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
