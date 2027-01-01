import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { cwlDialogReturnTarget } from "./cwlDialogFocus";

export default function AnnouncementPreviewDialog({
  title,
  children,
  onClose,
  opener,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  opener?: HTMLElement | null;
}) {
  const titleId = useId();
  const ref = useRef<HTMLDialogElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    const previouslyFocused = document.activeElement;
    const returnTo =
      opener ??
      (previouslyFocused instanceof HTMLElement &&
      previouslyFocused !== document.body
        ? previouslyFocused
        : null);
    dialog.showModal();
    close.current?.focus();
    return () => {
      dialog.close();
      cwlDialogReturnTarget(returnTo)?.focus({ preventScroll: true });
    };
  }, [opener]);
  return createPortal(
    <dialog
      className="announcement-preview-dialog"
      ref={ref}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      aria-labelledby={titleId}
    >
      <header>
        <h2 id={titleId}>{title}</h2>
        <button type="button" ref={close} onClick={onClose}>
          Close ×
        </button>
      </header>
      <div className="announcement-preview-body">{children}</div>
    </dialog>,
    document.body,
  );
}
