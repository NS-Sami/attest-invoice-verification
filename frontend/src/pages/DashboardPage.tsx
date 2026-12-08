/**
 * Dashboard — a dense table, not a card grid.
 *
 * The four figures above it are one horizontal strip separated by vertical
 * hairlines. Small and factual: "passed without correction" counts approved
 * documents nobody had to change, which is a narrower and more honest claim
 * than "accuracy".
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { Button, EmptyState, ErrorNote, Input, Loading, MarginBar } from "../components/primitives";
import { ApiError, documents, exports, vendors as vendorsApi } from "../lib/api";
import { formatDate, statusState, statusWord } from "../lib/format";
import type { DashboardStats, DocumentSummary, Vendor } from "../lib/types";
import "./dashboard.css";

const STATUSES = [
  { value: "", label: "Any status" },
  { value: "needs_review", label: "Needs review" },
  { value: "approved", label: "Approved" },
  { value: "failed", label: "Failed" },
  { value: "processing", label: "Reading" },
];

export default function DashboardPage() {
  const navigate = useNavigate();

  const [items, setItems] = useState<DocumentSummary[]>([]);
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [vendorList, setVendorList] = useState<Vendor[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [exporting, setExporting] = useState<"csv" | "json" | null>(null);

  const [status, setStatus] = useState("");
  const [vendorId, setVendorId] = useState("");
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(search), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  const load = useCallback(async () => {
    try {
      const [page, summary] = await Promise.all([
        documents.list({
          status: status || undefined,
          vendor_id: vendorId || undefined,
          q: debounced || undefined,
          page_size: 100,
        }),
        documents.stats(),
      ]);
      setItems(page.items);
      setStats(summary);
      setError(null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not load documents.");
    } finally {
      setLoading(false);
    }
  }, [status, vendorId, debounced]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    vendorsApi.list().then(setVendorList).catch(() => undefined);
  }, []);

  const approvedSelected = useMemo(
    () =>
      items.filter((item) => selected.has(item.id) && item.status === "approved").map((i) => i.id),
    [items, selected],
  );

  const toggle = (id: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  /**
   * Run an export and surface any failure.
   *
   * Without this a rejected promise is unhandled: the user clicks Export,
   * nothing downloads, and nothing explains why — indistinguishable from a
   * dead button.
   */
  const runExport = async (kind: "csv" | "json") => {
    setExporting(kind);
    setError(null);
    try {
      await exports[kind]({ document_ids: approvedSelected });
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "That export could not be produced.",
      );
    } finally {
      setExporting(null);
    }
  };

  const open = (item: DocumentSummary) => {
    navigate(item.status === "approved" ? `/documents/${item.id}` : `/documents/${item.id}/review`);
  };

  if (loading) return <Loading label="Loading documents" />;

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">Documents</h1>
        </div>
        <div className="dash__actions">
          <Button
            onClick={() => runExport("csv")}
            disabled={approvedSelected.length === 0 || exporting !== null}
            title={
              approvedSelected.length === 0
                ? "Select approved documents to export."
                : `Export ${approvedSelected.length} documents as CSV`
            }
          >
            {exporting === "csv" ? "Exporting" : "Export CSV"}
          </Button>
          <Button
            onClick={() => runExport("json")}
            disabled={approvedSelected.length === 0 || exporting !== null}
            title={
              approvedSelected.length === 0
                ? "Select approved documents to export."
                : `Export ${approvedSelected.length} documents as JSON`
            }
          >
            {exporting === "json" ? "Exporting" : "Export JSON"}
          </Button>
        </div>
      </div>

      {/* Four figures, one strip, vertical hairlines. Not four cards. */}
      {stats ? (
        <div className="figures">
          <div className="figures__item">
            <span className="micro">Processed</span>
            <span className="figures__value num">{stats.processed}</span>
          </div>
          <div className="figures__item">
            <span className="micro">Awaiting review</span>
            <span className="figures__value num">{stats.awaiting_review}</span>
          </div>
          <div className="figures__item">
            <span className="micro">Passed without correction</span>
            <span className="figures__value num">
              {stats.passed_without_correction}
              <span className="figures__aside">
                {stats.processed
                  ? ` ${(stats.passed_without_correction_rate * 100).toFixed(0)}%`
                  : ""}
              </span>
            </span>
          </div>
          <div className="figures__item">
            <span className="micro">Hours saved</span>
            <span className="figures__value num">{stats.hours_saved.toFixed(1)}</span>
          </div>
        </div>
      ) : null}

      <div className="filters">
        <select
          className="input"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
          aria-label="Filter by status"
        >
          {STATUSES.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>

        <select
          className="input"
          value={vendorId}
          onChange={(event) => setVendorId(event.target.value)}
          aria-label="Filter by supplier"
        >
          <option value="">Any supplier</option>
          {vendorList.map((vendor) => (
            <option key={vendor.id} value={vendor.id}>
              {vendor.name}
            </option>
          ))}
        </select>

        <Input
          placeholder="Search filename, supplier or invoice number"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          aria-label="Search"
        />
      </div>

      {error ? <ErrorNote>{error}</ErrorNote> : null}

      {items.length === 0 ? (
        <EmptyState
          title="No documents match this view."
          action={<Button onClick={() => navigate("/upload")}>Upload documents</Button>}
        />
      ) : (
        <table className="ledger">
          <thead>
            <tr>
              <th className="ledger__select" aria-label="Select" />
              <th>Supplier</th>
              <th>Invoice no.</th>
              <th>Issued</th>
              <th className="ledger__num">Total</th>
              <th>Status</th>
              <th className="ledger__num">Queried</th>
              <th>Uploaded</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => {
              const state = statusState(item.status, item.fields_needing_review);
              return (
                <tr
                  key={item.id}
                  className="ledger__row"
                  onClick={() => open(item)}
                  tabIndex={0}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") open(item);
                  }}
                >
                  <td className="ledger__select" onClick={(event) => event.stopPropagation()}>
                    <MarginBar state={state} />
                    <input
                      type="checkbox"
                      checked={selected.has(item.id)}
                      onChange={() => toggle(item.id)}
                      aria-label={`Select ${item.filename}`}
                    />
                  </td>
                  <td className="ledger__vendor">
                    {item.vendor_name ?? item.filename}
                    {item.is_duplicate ? <span className="ledger__dup"> duplicate</span> : null}
                  </td>
                  <td className="mono ledger__ref">{item.invoice_number ?? "—"}</td>
                  <td className="mono">{item.issue_date ?? "—"}</td>
                  <td className="ledger__num num">{item.display_total || "—"}</td>
                  <td className="ledger__status" data-state={state}>
                    {statusWord(item.status, item.fields_needing_review)}
                  </td>
                  <td className="ledger__num num">
                    {item.fields_needing_review || ""}
                  </td>
                  <td className="mono ledger__date">{formatDate(item.created_at)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
