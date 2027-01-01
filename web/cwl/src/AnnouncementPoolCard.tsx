import { announcementPoolLabel as poolLabel } from "./announcementPoolLabel";
import {
  createContext,
  useState,
  type MouseEventHandler,
  type ReactNode,
} from "react";
export const AnnouncementMoreContext = createContext<HTMLElement | null>(null);
import {
  CheckCircle2,
  Circle,
  CircleAlert,
  Clock3,
  Eye,
  Pencil,
  TriangleAlert,
} from "lucide-react";
import { Button } from "./rosterUi/primitives";
import type { AnnouncementStatus } from "./announcementDelivery";
import type { Pool } from "./api";

export default function AnnouncementPoolCard({
  pool,
  showMore = true,
  status,
  statusAction,
  channel,
  roles,
  enabled,
  changed,
  editable,
  editDisabled = false,
  editAction,
  sequence,
  onPreview,
  onEdit,
}: {
  pool: Pool;
  showMore?: boolean;
  status: AnnouncementStatus;
  statusAction?: ReactNode;
  channel: string;
  roles: ReactNode;
  enabled: boolean;
  changed: boolean;
  editable: boolean;
  editDisabled?: boolean;
  editAction?: ReactNode;
  sequence?: ReactNode;
  onPreview: MouseEventHandler<HTMLButtonElement>;
  onEdit: (trigger: HTMLElement) => void;
}) {
  const [moreTarget, setMoreTarget] = useState<HTMLDivElement | null>(null);
  const Icon = {
    neutral: Circle,
    info: Clock3,
    success: CheckCircle2,
    warning: TriangleAlert,
    danger: CircleAlert,
  }[status.tone];
  return (
    <article className="announcement-pool-card" aria-label={poolLabel(pool)}>
      <h2>{poolLabel(pool)}</h2>
      <div className={`announcement-pool-status is-${status.tone}`}>
        <div className="announcement-status-line">
          <span role="status">
            <Icon size={18} aria-hidden="true" />
            {status.label}
          </span>
          {statusAction}
        </div>
        {status.reason && (
          <details className="announcement-status-details">
            <summary>Details</summary>
            <p>{status.reason}</p>
          </details>
        )}
      </div>
      <AnnouncementMoreContext.Provider value={moreTarget}>
        {sequence}
      </AnnouncementMoreContext.Provider>
      {!enabled && <p>Disabled in CWL settings</p>}
      {changed && (
        <p className="announcement-muted">
          Unsaved changes. Save before sending.
        </p>
      )}
      <p>{channel}</p>
      <p>{roles}</p>
      <div className="announcement-card-actions">
        <Button icon={Eye} onClick={onPreview}>
          Preview
        </Button>
        {editAction ||
          (editable && (
            <Button
              disabled={editDisabled}
              icon={Pencil}
              onClick={(event) => onEdit(event.currentTarget)}
            >
              Edit
            </Button>
          ))}
      </div>
      <details className="announcement-more" hidden={!showMore}>
        <summary>More</summary>
        <div ref={setMoreTarget} />
      </details>
    </article>
  );
}
