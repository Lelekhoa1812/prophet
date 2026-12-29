import { cva, type VariantProps } from "class-variance-authority";
import { AlertCircle, CheckCircle2, Loader2, MessageCircleQuestion } from "lucide-react";
import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode, Ref } from "react";
import { cn, statusInfo, type Tone } from "../lib/utils";

// One button shape (8 px radius, 40 px high), three weights. Every action in the console uses one of these.
export const buttonVariants = cva(
  "inline-flex min-h-10 shrink-0 items-center justify-center gap-2 rounded-lg px-4 text-base font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-45",
  {
    variants: {
      variant: {
        primary: "bg-ember text-night-0 hover:bg-ember-strong",
        secondary: "border border-sand-2/50 text-sand-0 hover:border-sand-1 hover:bg-night-2",
        ghost: "text-sand-1 hover:bg-night-2 hover:text-sand-0",
      },
      size: { default: "", sm: "min-h-10 px-3 text-caption sm:min-h-9", icon: "size-10 px-0" },
    },
    defaultVariants: { variant: "primary", size: "default" },
  },
);

export function Button({
  className,
  variant,
  size,
  ref,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof buttonVariants> & { ref?: Ref<HTMLButtonElement> }) {
  return <button ref={ref} type="button" className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}

const iconControlBase =
  "grid size-10 place-items-center transition-[background-color,color,border-color,transform] duration-150 ease-out active:scale-95 disabled:cursor-not-allowed disabled:opacity-45 disabled:active:scale-100 motion-reduce:transition-none motion-reduce:active:scale-100";

// The tooltip on an icon-only control. It shows on hover and on keyboard focus, never on touch-only devices. Above the
// control for controls near the bottom of the screen (the message box), below it everywhere else.
function IconTip({ text, placement = "below" }: { text: string; placement?: "above" | "below" }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "pointer-events-none absolute left-1/2 z-50 w-max max-w-60 -translate-x-1/2 rounded-md border border-sand-2/30 bg-night-3 px-2 py-1 text-left text-micro whitespace-normal text-sand-0 opacity-0 shadow-lg transition-opacity duration-150 group-hover/tip:opacity-100 group-focus-within/tip:opacity-100 motion-reduce:transition-none [@media(hover:none)]:hidden",
        placement === "below" ? "top-full mt-1.5" : "bottom-full mb-1.5",
      )}
    >
      {text}
    </span>
  );
}

// Icon-only action. The label is both the accessible name and the visible tooltip, so a sighted person and a screen
// reader user get the same words. The tooltip appears on hover and on keyboard focus, never on touch-only devices.
export function IconButton({
  label,
  icon,
  tone = "neutral",
  className,
  disabled,
  ref,
  ...props
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  label: string;
  icon: ReactNode;
  tone?: "neutral" | "danger" | "primary";
  ref?: Ref<HTMLButtonElement>;
}) {
  return (
    <span className="group/tip relative inline-flex shrink-0">
      <button
        ref={ref}
        type="button"
        aria-label={label}
        disabled={disabled}
        className={cn(
          "rounded-lg",
          iconControlBase,
          tone === "neutral" && "text-sand-1 hover:bg-night-2 hover:text-sand-0",
          tone === "danger" && "text-sand-1 hover:bg-bad/15 hover:text-bad",
          tone === "primary" && "bg-ember text-night-0 hover:bg-ember-strong",
          className,
        )}
        {...props}
      >
        {icon}
      </button>
      <IconTip text={label} />
    </span>
  );
}

// Icon-only link, for a download or an export. Same size, tooltip and focus ring as IconButton, so a file action in a
// header reads like any other icon action.
export function IconLink({
  label,
  icon,
  href,
  download,
  className,
}: {
  label: string;
  icon: ReactNode;
  href: string;
  download?: boolean;
  className?: string;
}) {
  return (
    <span className={cn("group/tip relative inline-flex shrink-0", className)}>
      <a href={href} download={download} aria-label={label} className={cn("rounded-lg text-sand-1 hover:bg-night-2 hover:text-sand-0", iconControlBase)}>
        {icon}
      </a>
      <IconTip text={label} />
    </span>
  );
}

// Icon-only on/off switch (a role="switch" button), for the options under a message box. The icon names the option;
// the coloured fill and aria-checked say whether it is on, so the state never depends on colour alone. `tip` is the
// tooltip and the accessible description: the option, its state and what pressing does.
export function IconToggle({
  label,
  tip,
  icon,
  on,
  disabled,
  onChange,
  className,
}: {
  label: string;
  tip: string;
  icon: ReactNode;
  on: boolean;
  disabled?: boolean;
  onChange: (on: boolean) => void;
  className?: string;
}) {
  return (
    <span className={cn("group/tip relative inline-flex shrink-0", className)}>
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!on)}
        className={cn(
          "rounded-full border",
          iconControlBase,
          on ? "border-sand-0/60 bg-sand-0/10 text-sand-0" : "border-sand-2/30 text-sand-1 hover:bg-night-2 hover:text-sand-0",
        )}
      >
        {icon}
      </button>
      <IconTip text={tip} placement="above" />
    </span>
  );
}

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-xl border border-sand-2/25 bg-night-1", className)} {...props} />;
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 aria-hidden="true" className={cn("spin size-4", className)} />;
}

const toneClass: Record<Tone, string> = {
  ok: "text-ok",
  bad: "text-bad",
  ember: "text-ember",
  sand: "text-sand-1",
};

// Icon plus word, never colour alone: the state reads the same for everyone.
export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const info = statusInfo(status);
  const Icon =
    status === "created" || status === "running"
      ? null
      : status === "waiting_user"
        ? MessageCircleQuestion
        : info.tone === "ok"
          ? CheckCircle2
          : AlertCircle;
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-caption", toneClass[info.tone], className)}>
      {Icon ? <Icon aria-hidden="true" className="size-4" /> : <Spinner />}
      {info.label}
    </span>
  );
}
