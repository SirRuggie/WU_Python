import { closeRosterActionMenus } from "./rosterUi/actionMenuState";
import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type CSSProperties,
} from "react";
import { createPortal } from "react-dom";
import "./ActionPanel.css";
import {
  backOutOfPanelEntry,
  installPanelBackHandler,
  isTopActionPanel,
  panelHistoryState,
  registerActionPanel,
} from "./actionPanelHistory";
import { cycleDialogTab } from "./actionPanelFocus";
import { ActionPanelPortalContext } from "./actionPanelPortal";

type Props = {
  title: string;
  style?: CSSProperties;
  children: ReactNode;
  footer?: ReactNode;
  className?: string;
  onClose: () => void | boolean;
  /** Optional immediate Back path for a panel with an explicit-dismiss exit. */
  onHistoryClose?: () => void | boolean;
  busy?: boolean;
  ariaBusy?: boolean;
  trigger: HTMLElement | null;
  expandOnSearchFocus?: boolean;
  variant?: "default" | "side";
};

function focusFallback() {
  const heading = document.querySelector<HTMLElement>(
    '[data-dashboard-focus-fallback], main h1, main [tabindex="-1"]',
  );
  if (!heading) return;
  if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
  heading.focus({ preventScroll: true });
}

function canRestoreFocus(element: HTMLElement | null) {
  if (!element?.isConnected || element.matches(":disabled")) return false;
  if (element.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
  return (
    element.getClientRects().length > 0 &&
    getComputedStyle(element).display !== "none" &&
    getComputedStyle(element).visibility !== "hidden"
  );
}

export default function ActionPanel({
  title,
  style,
  children,
  footer,
  className = "",
  onClose,
  onHistoryClose,
  busy = false,
  ariaBusy,
  trigger,
  expandOnSearchFocus = false,
  variant = "default",
}: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [portalContainer, setPortalContainer] = useState<Element>();
  const closeButton = useRef<HTMLButtonElement>(null);
  const busyRef = useRef(busy);
  const onCloseRef = useRef(onClose);
  const onHistoryCloseRef = useRef(onHistoryClose);
  const panelId = useId();
  const marker = `action-panel:${panelId}`;
  const [searchFocused, setSearchFocused] = useState(false);
  const pressStartedOnBackdrop = useRef(false);
  busyRef.current = busy;
  onCloseRef.current = onClose;
  onHistoryCloseRef.current = onHistoryClose;

  useLayoutEffect(() => {
    closeRosterActionMenus();
    const modal = dialog.current;
    if (!modal) return;
    setPortalContainer(modal);
    const unregisterPanel = registerActionPanel(marker);
    const panelState = panelHistoryState(history.state, marker);
    history.pushState(panelState, "", location.href);
    modal.showModal();
    // Focus the explicit close control. Search inputs remain unfocused on open.
    closeButton.current?.focus({ preventScroll: true });

    let removeBackHandler = () => {};
    removeBackHandler = installPanelBackHandler({
      windowPort: window,
      historyPort: history,
      marker,
      panelState,
      isBusy: () => busyRef.current,
      isTop: () => isTopActionPanel(marker),
      close: () => {
        const historyClose = onHistoryCloseRef.current;
        if (!historyClose) return onCloseRef.current();
        const result = historyClose();
        // This path must not keep consuming later Back entries during React's
        // unmount commit. Other panels retain their existing close contract.
        if (result !== false) removeBackHandler();
        return result;
      },
    });

    return () => {
      removeBackHandler();
      if (modal.open) modal.close();
      const current =
        history.state && typeof history.state === "object"
          ? (history.state as Record<string, unknown>)
          : {};
      if (current.wuActionPanel === marker) {
        backOutOfPanelEntry({
          windowPort: window,
          historyPort: history,
          marker,
        });
      }
      unregisterPanel();
      window.requestAnimationFrame(() => {
        // A menu may hand off to another modal in the same render. Its initial
        // focus belongs to that modal, not to the now-inert menu trigger.
        if (
          document.querySelector("dialog[open]") &&
          !trigger?.closest("dialog[open]")
        )
          return;
        if (canRestoreFocus(trigger)) trigger?.focus({ preventScroll: true });
        else focusFallback();
      });
    };
    // Deliberately bind this entry to mount/unmount; prop changes must not add history entries.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const close = () => {
    if (!busy) onClose();
  };

  return createPortal(
    <ActionPanelPortalContext.Provider value={portalContainer}>
      <dialog
        ref={dialog}
        style={style}
        className={`action-panel action-panel-${variant}${searchFocused ? " is-search-focused" : ""}${className ? ` ${className}` : ""}`}
        aria-labelledby={`${panelId}-title`}
        onKeyDown={(event) => {
          if (
            isTopActionPanel(marker) &&
            dialog.current?.contains(event.target as Node)
          )
            cycleDialogTab(dialog.current, event, document.activeElement);
        }}
        onCancel={(event) => {
          // React portal events from a nested native dialog are not this panel's cancel.
          if (event.target !== dialog.current) return;
          if (!isTopActionPanel(marker)) {
            event.preventDefault();
            event.stopPropagation();
            return;
          }
          event.preventDefault();
          close();
        }}
        onPointerDownCapture={(event) => {
          pressStartedOnBackdrop.current = event.target === dialog.current;
        }}
        onClick={(event) => {
          // A press that began on a control must never close the panel, even if
          // the layout moved under the pointer before release.
          if (
            isTopActionPanel(marker) &&
            event.target === dialog.current &&
            pressStartedOnBackdrop.current
          )
            close();
        }}
        onFocusCapture={(event) => {
          if (!isTopActionPanel(marker)) return;
          if (
            expandOnSearchFocus &&
            (event.target as HTMLElement).matches(
              'input[type="search"], [data-action-panel-search]',
            )
          ) {
            setSearchFocused(true);
          }
        }}
      >
        <header className="action-panel-heading">
          <h2 id={`${panelId}-title`}>{title}</h2>
          <button
            ref={closeButton}
            type="button"
            className="action-panel-close"
            onClick={close}
            disabled={busy}
            aria-label="Close panel"
          >
            Close
          </button>
        </header>
        <div className="action-panel-content" aria-busy={ariaBusy || undefined}>
          {children}
        </div>
        {footer != null && (
          <footer className="action-panel-footer">{footer}</footer>
        )}
      </dialog>
    </ActionPanelPortalContext.Provider>,
    document.body,
  );
}
