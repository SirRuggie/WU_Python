import type { ComponentProps } from "react";
import { SlidersHorizontal } from "lucide-react";
import { Button } from "./primitives";
import "./FiltersTrigger.css";

type Props = Omit<ComponentProps<typeof Button>, "children" | "icon"> & {
  count: number;
  open: boolean;
};

/** The page owns the ActionPanel and passes its current expanded state. */
export default function FiltersTrigger({
  count,
  open,
  className = "",
  ...props
}: Props) {
  const name = count > 0 ? `Filters, ${count} active` : "Filters";
  return (
    <Button
      {...props}
      className={`roster-filters-trigger${className ? ` ${className}` : ""}`}
      icon={SlidersHorizontal}
      aria-label={name}
      label={name}
      title={name}
      aria-expanded={open}
      data-filter-count={count > 0 ? count : undefined}
    />
  );
}
