/**
 * Read-only view of an approved document, with the full audit trail.
 *
 * The timeline is the point of this screen. Accounting requires provenance:
 * who changed what, from what, to what, when — with the old value struck
 * through rather than discarded.
 */

import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import ReconciliationStrip from "../components/review/ReconciliationStrip";
import {
  AuthedImage,
  Button,
  ErrorNote,
  GroupHeading,
  Loading,
  MarginBar,
} from "../components/primitives";
import { ApiError, authedObjectUrl, documents } from "../lib/api";
import { docTypeLabel, formatDateTime, marginState } from "../lib/format";
import type { AuditEntry, DocumentDetail } from "../lib/types";
import "./detail.css";

const ACTION_LABELS: Record<string, string> = {
  "document.uploaded": "Uploaded",
  "document.processed": "Read",
  "document.failed": "Failed to read",
  "document.reprocessed": "Reprocessed",
  "document.approved": "Approved",
  "document.deleted": "Deleted",
  "field.corrected": "Corrected",
  "line_item.corrected": "Row corrected",
  "line_item.added": "Row added",
  "line_item.deleted": "Row removed",
  "flag.dismissed": "Flag dismissed",
  "export.csv": "Exported as CSV",
  "export.json": "Exported as JSON",
};

function valueOf(payload: Record<string, unknown> | null): string | null {
  if (!payload) return null;
  const value = payload.value ?? payload.description ?? payload.amount;
  return value === null || value === undefined ? null : String(value);
}

export default function DocumentDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();

  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [trail, setTrail] = useState<AuditEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([documents.get(id), documents.audit(id)])
      .then(([body, entries]) => {
        setDetail(body);
        setTrail(entries);
      })
      .catch((caught) =>
        setError(caught instanceof ApiError ? caught.message : "Could not load this document."),
      )
      .finally(() => setLoading(false));
  }, [id]);

  /**
   * `window.open` on the API path would issue an anonymous request and land on
   * a 401 JSON body — the same flaw as a bare `<img src>`. Fetch the bytes with
   * the token, then open the blob.
   */
  const openOriginal = async () => {
    try {
      const url = await authedObjectUrl(documents.fileUrl(id));
      window.open(url, "_blank", "noopener");
      // Give the new tab time to claim the blob before releasing it.
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch {
      setError("Could not open the original document.");
    }
  };

  if (loading) return <Loading label="Loading document" />;
  if (!detail) return <ErrorNote>{error ?? "That document does not exist."}</ErrorNote>;

  const { document: meta, fields, line_items, reconciliation } = detail;

  return (
    <div className="page detail">
      <div className="page__head">
        <div>
          <h1 className="page__title">{detail.vendor?.name ?? meta.filename}</h1>
          <p className="page__sub">
            {docTypeLabel(meta.doc_type)} · {meta.filename} ·{" "}
            {meta.approved_at
              ? `approved ${formatDateTime(meta.approved_at)} by ${meta.approved_by_email ?? "—"}`
              : "not yet approved"}
          </p>
        </div>
        <div className="dash__actions">
          {meta.status !== "approved" ? (
            <Button onClick={() => navigate(`/documents/${id}/review`)}>Open review</Button>
          ) : null}
          <Button onClick={openOriginal}>Original document</Button>
        </div>
      </div>

      <div className="detail__grid">
        <section className="detail__data" aria-label="Extracted data">
          <div className="review__group">
            <GroupHeading>Extracted values</GroupHeading>
            <dl className="detail__fields">
              {fields
                .filter((field) => field.value)
                .map((field) => (
                  <div className="detail__field" key={field.id}>
                    <MarginBar state={marginState(field)} />
                    <dt className="micro">{field.label}</dt>
                    <dd
                      className={
                        field.data_type === "currency" || field.data_type === "date"
                          ? "mono detail__value detail__value--num"
                          : "detail__value"
                      }
                    >
                      {field.display_value || field.value}
                    </dd>
                  </div>
                ))}
            </dl>
            <ReconciliationStrip reconciliation={reconciliation} />
          </div>

          <div className="review__group">
            <GroupHeading>Line items</GroupHeading>
            <table className="detail__items">
              <thead>
                <tr>
                  <th>Description</th>
                  <th className="ledger__num">Qty</th>
                  <th className="ledger__num">Unit price</th>
                  <th className="ledger__num">Amount</th>
                </tr>
              </thead>
              <tbody>
                {line_items.map((item) => (
                  <tr key={item.id}>
                    <td>{item.description ?? "—"}</td>
                    <td className="ledger__num num">{item.quantity ?? "—"}</td>
                    <td className="ledger__num num">{item.unit_price ?? "—"}</td>
                    <td className="ledger__num num">{item.display_amount || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="detail__doc" aria-label="Original document">
          {detail.page_images.length === 0 ? (
            <p className="micro">No pages were rendered for this document.</p>
          ) : (
            detail.page_images.map((url, index) => (
              <AuthedImage
                key={url}
                src={url}
                alt={`Page ${index + 1}`}
                className="detail__page"
              />
            ))
          )}
        </section>
      </div>

      <section className="detail__audit" aria-label="Audit trail">
        <GroupHeading>Audit trail</GroupHeading>
        <ol className="timeline">
          {trail.map((entry) => {
            const before = valueOf(entry.before);
            const after = valueOf(entry.after);
            return (
              <li className="timeline__row" key={entry.id}>
                <span className="mono timeline__time">{formatDateTime(entry.created_at)}</span>
                <span className="timeline__action">
                  {ACTION_LABELS[entry.action] ?? entry.action}
                </span>
                <span className="timeline__target mono">{entry.target}</span>
                <span className="timeline__actor">{entry.actor_email ?? "system"}</span>
                <span className="timeline__change">
                  {before !== null ? <s className="timeline__before">{before}</s> : null}
                  {before !== null && after !== null ? (
                    <span aria-hidden="true"> → </span>
                  ) : null}
                  {after !== null ? <span className="timeline__after">{after}</span> : null}
                </span>
              </li>
            );
          })}
        </ol>
      </section>
    </div>
  );
}
