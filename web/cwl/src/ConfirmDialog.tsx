import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import "./ConfirmDialog.css";
export default function ConfirmDialog({
  text,
  onCancel,
  onConfirm,
  heading = "Confirm change",
  confirmLabel = "Confirm",
  confirmContent,
  cancelDisabled = false,
  disabled = false,
  danger = false,
  preserveLines = false,
  cancelLabel = "Cancel",
  hideCancel = false,
  cancelOnBackdrop = false,
  focusCancelOnOpen = false,
  returnFocus,
  describeChildren = false,
  children,
  retryOnFailure = false,
  error,
}: {
  text: string;
  heading?: string;
  confirmLabel?: string;
  confirmContent?: ReactNode;
  cancelDisabled?: boolean;
  disabled?: boolean;
  danger?: boolean;
  preserveLines?: boolean;
  cancelLabel?: string;
  hideCancel?: boolean;
  cancelOnBackdrop?: boolean;
  focusCancelOnOpen?: boolean;
  returnFocus?: () => HTMLElement | null;
  describeChildren?: boolean;
  children?: ReactNode;
  onCancel: () => void;
  onConfirm: () => void | Promise<boolean | void>;
  retryOnFailure?: boolean;
  error?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  const submitted = useRef(false);
  const errorElement = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => {
    if (error) errorElement.current?.focus();
  }, [error]);
  const title = useId(),
    description = useId(),
    supplementalDescription = useId();
  useLayoutEffect(() => {
    const opener = document.activeElement;
    const modal = dialog.current!;
    modal.showModal();
    if (focusCancelOnOpen) cancelButton.current?.focus();
    return () => {
      modal.close();
      const requested = returnFocus?.();
      const target = requested?.isConnected ? requested : opener;
      if (target instanceof HTMLElement && target.isConnected)
        target.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(
    <dialog
      ref={dialog}
      className="confirm-dialog"
      onKeyDown={(event) => {
        if (event.key !== "Tab") return;
        const controls = Array.from(
          dialog.current!.querySelectorAll<HTMLElement>(
            "button, a[href], input, select, textarea, summary, [tabindex]",
          ),
        ).filter(
          (element) =>
            element.tabIndex >= 0 &&
            !element.matches(":disabled") &&
            element.getClientRects().length > 0 &&
            !element.closest("[hidden], [inert]"),
        );
        const first = controls[0],
          last = controls[controls.length - 1];
        if (!first || !last) return;
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }}
      aria-labelledby={title}
      aria-describedby={
        describeChildren && children
          ? `${description} ${supplementalDescription}`
          : description
      }
      onClick={(event) => {
        if (
          !cancelDisabled &&
          cancelOnBackdrop &&
          event.target === dialog.current
        )
          onCancel();
      }}
      onCancel={(event) => {
        event.preventDefault();
        if (!cancelDisabled) onCancel();
      }}
    >
      <h2 id={title}>{heading}</h2>
      <p
        id={description}
        style={preserveLines ? { whiteSpace: "pre-line" } : undefined}
      >
        {text}
      </p>
      {describeChildren ? (
        <div id={supplementalDescription}>{children}</div>
      ) : (
        children
      )}
      {error && (
        <p
          role="alert"
          tabIndex={-1}
          ref={errorElement}
          className={retryOnFailure ? "confirm-dialog-error" : undefined}
        >
          {error}
        </p>
      )}
      <div className="confirm-dialog-actions">
        {!hideCancel && (
          <button
            ref={cancelButton}
            autoFocus
            disabled={cancelDisabled}
            onClick={onCancel}
          >
            {cancelLabel}
          </button>
        )}
        <button
          autoFocus={hideCancel}
          className={danger ? "confirm-danger" : "primary"}
          disabled={disabled}
          onClick={() => {
            if (disabled || submitted.current) return;
            submitted.current = true;
            const result = onConfirm();
            if (retryOnFailure)
              void Promise.resolve(result).then(
                (saved) => {
                  if (saved === false) submitted.current = false;
                },
                () => {
                  submitted.current = false;
                },
              );
          }}
        >
          {confirmContent ?? confirmLabel}
        </button>
      </div>
    </dialog>,
    document.body,
  );
}
