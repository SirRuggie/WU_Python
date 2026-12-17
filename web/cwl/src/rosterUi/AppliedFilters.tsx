import { Children, isValidElement, type ReactNode } from "react";
import { Button } from "./primitives";
import "./AppliedFilters.css";

export default function AppliedFilters({
  children,
  onClear,
  disabled = false,
  label = "Applied filters",
}: {
  children: ReactNode;
  onClear?: () => void;
  disabled?: boolean;
  label?: string;
}) {
  const chips = Children.toArray(children).filter(isValidElement);
  if (!chips.length) return null;
  return (
    <div className="roster-ui applied-filters" aria-label={label}>
      {chips}
      {chips.length >= 2 && onClear && (
        <Button disabled={disabled} onClick={onClear}>
          Clear all
        </Button>
      )}
    </div>
  );
}
