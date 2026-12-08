/**
 * The reconciliation strip — the one memorable moment in the interface.
 *
 * Everything else in this product stays deliberately quiet so this can be loud.
 * It renders the document's arithmetic as a live equation and shifts from
 * violated to verified the instant it balances.
 *
 * Constraints it holds to:
 *   - the only element permitted a state animation
 *   - the only transition longer than 120ms (180ms here)
 *   - no checkmark, no confetti, no sound; the colour change and the glyph
 *     change from `≠` to `=` are the whole moment
 *   - `prefers-reduced-motion` still changes state, it just does not animate
 */

import { useEffect, useRef, useState } from "react";

import { formatBare } from "../../lib/format";
import type { Reconciliation } from "../../lib/types";
import "./reconciliation.css";

interface Term {
  key: string;
  value: string | null;
  label: string;
  /** Rendered before the term: `+` or `−`. */
  operator?: string;
}

function buildTerms(reconciliation: Reconciliation): Term[] {
  const terms: Term[] = [
    {
      key: "base",
      value:
        reconciliation.basis === "subtotal"
          ? reconciliation.subtotal
          : reconciliation.line_items_sum,
      label: reconciliation.basis === "subtotal" ? "subtotal" : "line items",
    },
  ];

  // Only terms the document actually states appear. An invoice with no
  // discount should not display a `− 0.00` the reviewer has to read past.
  if (reconciliation.tax_amount) {
    terms.push({ key: "tax", value: reconciliation.tax_amount, label: "tax", operator: "+" });
  }
  if (reconciliation.discount_amount) {
    terms.push({
      key: "discount",
      value: reconciliation.discount_amount,
      label: "discount",
      operator: "−",
    });
  }
  if (reconciliation.shipping_amount) {
    terms.push({
      key: "shipping",
      value: reconciliation.shipping_amount,
      label: "shipping",
      operator: "+",
    });
  }
  return terms;
}

export default function ReconciliationStrip({
  reconciliation,
}: {
  reconciliation: Reconciliation;
}) {
  const { balances, checkable, difference } = reconciliation;
  const previousBalanced = useRef(balances);
  const [justBalanced, setJustBalanced] = useState(false);

  useEffect(() => {
    if (balances && !previousBalanced.current) {
      setJustBalanced(true);
      const timer = window.setTimeout(() => setJustBalanced(false), 400);
      return () => window.clearTimeout(timer);
    }
    previousBalanced.current = balances;
    return undefined;
  }, [balances]);

  useEffect(() => {
    previousBalanced.current = balances;
  }, [balances]);

  if (!checkable) {
    return (
      <div className="recon recon--inert" data-state="inert">
        <p className="recon__note">
          {reconciliation.total_amount
            ? "There is nothing on this document to check the total against."
            : "No total was found on this document."}
        </p>
      </div>
    );
  }

  const terms = buildTerms(reconciliation);
  const state = balances ? "balanced" : "unbalanced";

  return (
    <div
      className={`recon ${justBalanced ? "recon--settled" : ""}`}
      data-state={state}
      role="status"
      aria-live="polite"
      aria-label={
        balances
          ? "The document's arithmetic balances."
          : `The document's arithmetic is off by ${formatBare(difference)}.`
      }
    >
      <div className="recon__equation">
        {terms.map((term, index) => (
          <div className="recon__term" key={term.key}>
            {index > 0 ? (
              <span className="recon__operator" aria-hidden="true">
                {term.operator}
              </span>
            ) : null}
            <div className="recon__cell">
              <span className="recon__value num">{formatBare(term.value)}</span>
              <span className="recon__rule" aria-hidden="true" />
              <span className="recon__label">{term.label}</span>
            </div>
          </div>
        ))}

        <div className="recon__term">
          <span className="recon__operator recon__operator--equals" aria-hidden="true">
            {balances ? "=" : "≠"}
          </span>
          <div className="recon__cell">
            <span className="recon__value num">{formatBare(reconciliation.total_amount)}</span>
            <span className="recon__rule" aria-hidden="true" />
            <span className="recon__label">total</span>
          </div>
        </div>
      </div>

      {/* Reserved height: the outcome line never shifts the layout when it
          changes between the two states. */}
      <p className="recon__outcome">
        {balances ? "balanced" : `off by ${formatBare(difference)}`}
      </p>
    </div>
  );
}
