import { useEffect, useRef } from "react";
import { TriangleAlert, Undo2, X } from "lucide-react";
import { Button, StatusPill } from "./rosterUi/primitives";
import { undoPresentation, type RosterUndoState } from "./rosterUndoModel";
import "./RosterUndoToast.css";

export default function RosterUndoToast({
  state,
  onUndo,
  bottomOffset = 0,
  onDismiss,
  disabled = false,
  announce = true,
  onAnnounced,
  allowUndo = true,
}: {
  disabled?: boolean;
  announce?: boolean;
  onAnnounced?: () => void;
  allowUndo?: boolean;
  state: RosterUndoState;
  onUndo: () => void;
  bottomOffset?: number;
  onDismiss?: () => void;
}) {
  const presentation = undoPresentation(state);
  const announcement = useRef({ state, announce });
  if (announcement.current.state !== state)
    announcement.current = { state, announce };
  const shouldAnnounce = announcement.current.announce;
  useEffect(() => {
    if (shouldAnnounce) onAnnounced?.();
  }, [state, shouldAnnounce, onAnnounced]);
  return (
    <div
      className={`roster-ui roster-undo-toast is-${state.status}`}
      role={
        shouldAnnounce
          ? presentation.live === "assertive"
            ? "alert"
            : "status"
          : undefined
      }
      aria-live={shouldAnnounce ? presentation.live : "off"}
      style={
        {
          "--roster-undo-offset": `${Math.max(0, bottomOffset)}px`,
        } as React.CSSProperties
      }
    >
      {state.status === "error" ? (
        <span className="roster-undo-error">
          <TriangleAlert aria-hidden="true" />
          <span>{presentation.message}</span>
        </span>
      ) : (
        <StatusPill tone={state.status === "available" ? "warning" : "neutral"}>
          {presentation.message}
        </StatusPill>
      )}
      {allowUndo && presentation.canUndo && (
        <Button
          icon={Undo2}
          onClick={onUndo}
          disabled={disabled || state.status !== "available"}
        >
          {presentation.actionLabel}
        </Button>
      )}
      {onDismiss && (
        <Button
          variant="icon"
          icon={X}
          className="roster-undo-dismiss"
          onClick={onDismiss}
          label="Close"
        />
      )}
    </div>
  );
}
