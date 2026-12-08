/** Shared primitives.
 *
 * Buttons are ink. There is no `variant="primary"` that turns something blue —
 * the design rule is that colour means verification state and nothing else, and
 * the easiest way to keep that rule is to give no component an API for breaking
 * it.
 */

import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";
import { forwardRef, useEffect, useState } from "react";

import { authedObjectUrl } from "../../lib/api";
import type { MarginState } from "../../lib/types";
import { stateLabel } from "../../lib/format";
import "./primitives.css";

// ── verification margin ───────────────────────────────────────────────────

export function MarginBar({ state }: { state: MarginState }): ReactNode {
  const label = stateLabel(state);
  return (
    <span
      className="margin-bar"
      data-state={state}
      aria-hidden={label ? undefined : true}
      role={label ? "img" : undefined}
      aria-label={label || undefined}
    />
  );
}

// ── buttons ───────────────────────────────────────────────────────────────

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  emphasis?: "solid" | "outline" | "quiet";
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { emphasis = "outline", className = "", type = "button", ...rest },
  ref,
) {
  return (
    <button ref={ref} type={type} className={`btn btn--${emphasis} ${className}`} {...rest} />
  );
});

// ── inputs ────────────────────────────────────────────────────────────────

type InputProps = InputHTMLAttributes<HTMLInputElement> & {
  /** Figures use the mono, tabular face and align right. */
  numeric?: boolean;
  invalid?: boolean;
};

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { numeric = false, invalid = false, className = "", ...rest },
  ref,
) {
  return (
    <input
      ref={ref}
      className={`input ${numeric ? "input--num" : ""} ${className}`}
      aria-invalid={invalid || undefined}
      spellCheck={false}
      autoComplete="off"
      {...rest}
    />
  );
});

// ── authenticated images ──────────────────────────────────────────────────

/**
 * An `<img>` for a resource behind bearer auth.
 *
 * Fetches the bytes with the Authorization header the plain tag cannot send,
 * then renders the resulting object URL — and revokes it on unmount, because a
 * multi-page document left un-revoked holds every rendered page in memory.
 */
export function AuthedImage({
  src,
  alt,
  className,
  onError,
}: {
  src: string;
  alt: string;
  className?: string;
  onError?: (message: string) => void;
}) {
  const [objectUrl, setObjectUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let created: string | null = null;
    let cancelled = false;

    setObjectUrl(null);
    setFailed(null);

    authedObjectUrl(src, controller.signal)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        created = url;
        setObjectUrl(url);
      })
      .catch((error: unknown) => {
        if (cancelled || (error as Error).name === "AbortError") return;
        const message =
          error instanceof Error ? error.message : "This page could not be loaded.";
        setFailed(message);
        onError?.(message);
      });

    return () => {
      cancelled = true;
      controller.abort();
      if (created) URL.revokeObjectURL(created);
    };
    // `onError` is intentionally excluded — an inline callback would re-fetch
    // the image on every render of the parent.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [src]);

  if (failed) {
    return (
      <div className="authed-image__failed" role="status">
        <p className="micro">{failed}</p>
      </div>
    );
  }

  if (!objectUrl) {
    return <div className={`authed-image__pending ${className ?? ""}`} aria-hidden="true" />;
  }

  return <img src={objectUrl} alt={alt} className={className} draggable={false} />;
}

// ── labels and groups ─────────────────────────────────────────────────────

export function MicroLabel({ children, htmlFor }: { children: ReactNode; htmlFor?: string }) {
  return (
    <label className="micro" htmlFor={htmlFor}>
      {children}
    </label>
  );
}

export function GroupHeading({ children }: { children: ReactNode }) {
  return <h2 className="group-heading micro">{children}</h2>;
}

// ── banners ───────────────────────────────────────────────────────────────

export function Banner({
  severity,
  children,
  onDismiss,
}: {
  severity: "error" | "warning";
  children: ReactNode;
  onDismiss?: () => void;
}) {
  return (
    <div className="banner" data-severity={severity} role="status">
      <div className="banner__body">{children}</div>
      {onDismiss ? (
        <button type="button" className="banner__dismiss" onClick={onDismiss}>
          Dismiss
        </button>
      ) : null}
    </div>
  );
}

// ── empty and loading states ──────────────────────────────────────────────

export function EmptyState({ title, action }: { title: string; action?: ReactNode }) {
  return (
    <div className="empty">
      <p className="empty__title">{title}</p>
      {action}
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="loading" role="status">
      <span className="micro">{label}…</span>
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p className="error-note" role="alert">
      {children}
    </p>
  );
}

// ── validation message ────────────────────────────────────────────────────

/**
 * Space is reserved whether or not a message is present, so a message
 * appearing while a reviewer types never shifts the rows below it.
 */
export function ValidationMessage({ message }: { message?: string | null }) {
  return (
    <div className="validation-message" aria-live="polite">
      {message ? <span>{message}</span> : null}
    </div>
  );
}
