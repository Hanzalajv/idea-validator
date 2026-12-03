import type { ButtonHTMLAttributes } from "react";

interface KineticButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
}

export function KineticButton({
  label,
  className = "btn btn-primary",
  type = "button",
  ...rest
}: KineticButtonProps) {
  return (
    <button type={type} className={className} {...rest}>
      <span className="roll-label" data-label={label}>
        <span className="roll-label-text">{label}</span>
      </span>
    </button>
  );
}
