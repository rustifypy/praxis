import type { ButtonHTMLAttributes } from "react";

import { Icon, type IconName } from "./Icon";

type Props = ButtonHTMLAttributes<HTMLButtonElement>;

/**
 * Every button, styled by `.btn` in `styles.css` so a container never restyles its controls.
 *
 * One `primary` per view: the action the view exists for. Everything else is `default`, or
 * `subtle` in a toolbar dense enough that borders would be noise. `danger` is for what deletes,
 * and belongs in a menu or a confirm sheet rather than beside the actions used every day.
 */
export function Button({
  variant = "default",
  size = "md",
  icon = false,
  className = "",
  ...rest
}: {
  /** `primary` fills with accent; `subtle` drops the border; `link` is inline underlined text. */
  variant?: "primary" | "default" | "subtle" | "danger" | "link";
  size?: "sm" | "md";
  /** A shape, not a variant: square, glyph, no label. Prefer `IconButton`, which names it. */
  icon?: boolean;
} & Props) {
  const classes = ["btn", `btn-${variant}`];
  if (size === "sm") classes.push("btn-sm");
  if (icon) classes.push("btn-icon");
  if (className) classes.push(className);
  return <button type="button" className={classes.join(" ")} {...rest} />;
}

/**
 * A square button that is only an icon. `label` is required because it is the only name the
 * button has: it becomes both the accessible name and the hover title.
 */
export function IconButton({
  name,
  label,
  variant = "subtle",
  size = "md",
  ...rest
}: {
  name: IconName;
  label: string;
  variant?: "default" | "subtle" | "danger";
  size?: "sm" | "md";
} & Omit<Props, "children">) {
  return (
    <Button icon variant={variant} size={size} aria-label={label} title={label} {...rest}>
      <Icon name={name} size={size === "sm" ? 12 : 14} />
    </Button>
  );
}
