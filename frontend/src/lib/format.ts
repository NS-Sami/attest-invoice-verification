/** Presentation helpers.
 *
 * The verification-margin state resolution lives here rather than in each
 * component, so a field row, a line-item row and an upload row can never
 * disagree about what amber means.
 */

import type { Field, LineItem, MarginState, ValidationError } from "./types";

const CURRENCY_SYMBOLS: Record<string, string> = {
  USD: "$",
  EUR: "€",
  GBP: "£",
  JPY: "¥",
  BDT: "৳",
  INR: "₹",
  AUD: "$",
  CAD: "$",
  NZD: "$",
  CHF: "CHF",
  SEK: "kr",
  NOK: "kr",
  DKK: "kr",
  PLN: "zł",
  BRL: "R$",
  SGD: "S$",
  HKD: "HK$",
};

export function currencySymbol(code: string | null | undefined): string {
  if (!code) return "";
  return CURRENCY_SYMBOLS[code] ?? code;
}

/** Group digits without changing the value. Never used on an input's value. */
export function formatAmount(
  raw: string | number | null | undefined,
  currency?: string | null,
): string {
  if (raw === null || raw === undefined || raw === "") return "";
  const value = typeof raw === "number" ? raw : Number.parseFloat(raw);
  if (Number.isNaN(value)) return String(raw);

  const formatted = value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  const symbol = currencySymbol(currency);
  if (!symbol) return formatted;
  return /^[A-Za-z]/.test(symbol) ? `${symbol} ${formatted}` : `${symbol}${formatted}`;
}

/** Bare grouped digits — for the reconciliation strip, where the currency is
 * stated once in the label rather than on every term. */
export function formatBare(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || raw === "") return "—";
  const value = typeof raw === "number" ? raw : Number.parseFloat(raw);
  if (Number.isNaN(value)) return String(raw);
  return value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function hasError(errors: ValidationError[]): boolean {
  return errors.some((error) => error.severity === "error");
}

/**
 * Resolve a row's verification state.
 *
 * Order matters and encodes the product's priorities: a violated rule outranks
 * everything, because the arithmetic not holding is the most actionable thing
 * on the screen. A human correction outranks machine verification, because the
 * two are different claims and the interface should not blur them.
 */
export function marginState(row: Field | LineItem): MarginState {
  if (hasError(row.validation_errors)) return "violated";
  if (row.was_corrected || ("added_by_reviewer" in row && row.added_by_reviewer)) {
    return "corrected";
  }
  if (row.needs_review) return "queried";
  return "verified";
}

export function stateLabel(state: MarginState): string {
  switch (state) {
    case "verified":
      return "Verified";
    case "queried":
      return "Queried";
    case "violated":
      return "Rule violated";
    case "corrected":
      return "Corrected by a reviewer";
    default:
      return "";
  }
}

/** Status words, not chips. Sentence case, stated as an outcome. */
export function statusWord(status: string, flagged: number): string {
  switch (status) {
    case "uploaded":
      return "Queued";
    case "processing":
      return "Reading";
    case "needs_review":
      return flagged === 0 ? "Ready" : `${flagged} queried`;
    case "approved":
      return "Approved";
    case "failed":
      return "Could not be read";
    default:
      return status;
  }
}

export function statusState(status: string, flagged: number): MarginState {
  switch (status) {
    case "approved":
      return "verified";
    case "failed":
      return "violated";
    case "needs_review":
      return flagged === 0 ? "verified" : "queried";
    default:
      return "none";
  }
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function docTypeLabel(type: string): string {
  switch (type) {
    case "purchase_order":
      return "Purchase order";
    case "invoice":
      return "Invoice";
    case "receipt":
      return "Receipt";
    default:
      return "Unknown";
  }
}
