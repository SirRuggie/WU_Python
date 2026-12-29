import { useId, type ReactNode } from "react";
import { TriangleAlert } from "lucide-react";
import "./AttentionSummary.css";
import DashboardLink from "./DashboardLink";

export type AttentionItem = {
  title: string;
  detail?: ReactNode;
  action?: {
    label: string;
    onClick: () => void;
    disabled?: boolean;
    href?: string;
  };
  technicalDetail?: string;
  detailsLabel?: string;
};

/** A compact recovery list for states that need a user action. */
export default function AttentionSummary({
  items,
  urgent = false,
  tone = "warning",
}: {
  items: AttentionItem[];
  urgent?: boolean;
  tone?: "warning" | "danger";
}) {
  const headingId = useId();
  if (!items.length) return null;

  return (
    <section
      className={
        tone === "danger" ? "attention-summary is-danger" : "attention-summary"
      }
      role={urgent ? "alert" : "status"}
      aria-labelledby={headingId}
    >
      <h2 id={headingId}>
        <TriangleAlert size={16} aria-hidden="true" />
        Needs attention
      </h2>
      <ul>
        {items.map((item, index) => (
          <li key={item.title + index}>
            <div className="attention-summary-copy">
              <strong>{item.title}</strong>
              {item.detail && <p>{item.detail}</p>}
              {item.technicalDetail && (
                <details>
                  <summary>{item.detailsLabel || "Technical details"}</summary>
                  <p>{item.technicalDetail}</p>
                </details>
              )}
            </div>
            {item.action &&
              (item.action.href ? (
                <DashboardLink
                  href={item.action.href}
                  onNavigate={item.action.onClick}
                  className="button"
                >
                  {item.action.label}
                </DashboardLink>
              ) : (
                <button
                  type="button"
                  disabled={item.action.disabled}
                  onClick={item.action.onClick}
                >
                  {item.action.label}
                </button>
              ))}
          </li>
        ))}
      </ul>
    </section>
  );
}
