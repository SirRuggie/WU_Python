import type { ReactNode } from "react";
import useChoiceRail from "./useChoiceRail";
import "./FilterChips.css";
import "./ChoiceGroupLayout.css";
export default function FilterChips<T extends string | number>({
  label,
  value,
  selectedValues,
  options,
  onChange,
  disabled = false,
  className = "",
  variant = "default",
  role,
  revealSelection = false,
}: {
  label: string;
  value: T | null;
  selectedValues?: readonly T[];
  options: {
    value: T;
    label: ReactNode;
    count?: number | string;
    ariaLabel?: string;
    disabled?: boolean;
  }[];
  onChange: (value: T) => void;
  disabled?: boolean;
  className?: string;
  variant?: "default" | "pill";
  role?: "group";
  revealSelection?: boolean;
}) {
  const { ref, fadeProps } = useChoiceRail<HTMLDivElement>(
    `${value}\0${options.map((option) => option.value).join("\0")}`,
    revealSelection,
  );
  return (
    <div
      {...fadeProps}
      ref={ref}
      className={
        variant === "pill"
          ? `filter-chips has-horizontal-fades ${className} filter-chips--pill`
          : `filter-chips has-horizontal-fades ${className}`
      }
      role={role}
      aria-label={label}
    >
      {options.map((option) => (
        <button
          type="button"
          key={option.value}
          aria-label={option.ariaLabel}
          aria-pressed={
            selectedValues
              ? selectedValues.includes(option.value)
              : value === option.value
          }
          disabled={disabled || option.disabled}
          onClick={() => onChange(option.value)}
        >
          {option.label}
          {option.count !== undefined && (
            <>
              {" "}
              <small>{option.count}</small>
            </>
          )}
        </button>
      ))}
    </div>
  );
}
