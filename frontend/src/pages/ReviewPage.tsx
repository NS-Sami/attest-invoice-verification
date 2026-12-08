/**
 * The review screen. This is the product.
 *
 * Two behaviours here matter more than anything visual:
 *
 *   1. `Tab` moves to the next *queried* field, skipping verified ones. A
 *      reviewer is triaging exceptions, not reading a form. On a clean invoice
 *      with three flags, this is the difference between three keystrokes and
 *      seventeen.
 *   2. Editing anything revalidates the whole document server-side, so the
 *      reconciliation strip and every other field's state stay true. Patching
 *      one field and updating one field would leave the screen showing
 *      arithmetic that no longer holds.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import DocumentPane from "../components/review/DocumentPane";
import FieldRow from "../components/review/FieldRow";
import LineItemTable from "../components/review/LineItemTable";
import ReconciliationStrip from "../components/review/ReconciliationStrip";
import { Banner, Button, ErrorNote, GroupHeading, Loading } from "../components/primitives";
import { ApiError, documents, fields as fieldsApi, lineItems as lineItemsApi } from "../lib/api";
import { useAuth } from "../lib/auth";
import { docTypeLabel } from "../lib/format";
import type { DocumentDetail, Field } from "../lib/types";
import "./review.css";

const GROUP_ORDER = ["vendor", "invoice_details", "amounts"] as const;
const GROUP_TITLES: Record<string, string> = {
  vendor: "Vendor",
  invoice_details: "Invoice details",
  amounts: "Amounts",
};

export default function ReviewPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { canWrite } = useAuth();

  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [approving, setApproving] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);

  const inputRefs = useRef(new Map<string, HTMLInputElement>());
  const pendingEdits = useRef(0);

  const load = useCallback(async () => {
    try {
      setDetail(await documents.get(id));
      setError(null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not load this document.");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  // A document still being read has no fields yet; poll until it lands.
  useEffect(() => {
    const status = detail?.document.status;
    if (status !== "uploaded" && status !== "processing") return;
    const timer = window.setInterval(() => void load(), 2000);
    return () => window.clearInterval(timer);
  }, [detail?.document.status, load]);

  // Unsaved edits block navigation.
  useEffect(() => {
    const handler = (event: BeforeUnloadEvent) => {
      if (pendingEdits.current > 0) event.preventDefault();
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, []);

  const registerRef = useCallback((fieldId: string, element: HTMLInputElement | null) => {
    if (element) inputRefs.current.set(fieldId, element);
    else inputRefs.current.delete(fieldId);
  }, []);

  const queriedFieldIds = useMemo(
    () => (detail?.fields ?? []).filter((f) => f.needs_review).map((f) => f.id),
    [detail],
  );

  /** Tab moves to the next queried field, not the next field in DOM order. */
  const focusNextQueried = useCallback(
    (backwards: boolean) => {
      if (queriedFieldIds.length === 0) return false;
      const current = document.activeElement as HTMLElement | null;
      const currentId = current?.dataset?.fieldId ?? null;
      const index = currentId ? queriedFieldIds.indexOf(currentId) : -1;

      const next = backwards
        ? queriedFieldIds[(index <= 0 ? queriedFieldIds.length : index) - 1]
        : queriedFieldIds[(index + 1) % queriedFieldIds.length];

      if (!next) return false;
      const element = inputRefs.current.get(next);
      if (!element) return false;
      element.focus();
      element.select();
      setActiveId(next);
      return true;
    },
    [queriedFieldIds],
  );

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Tab" && queriedFieldIds.length > 0) {
        const inField = (event.target as HTMLElement)?.dataset?.fieldId !== undefined;
        // Only hijack Tab while inside the field pane, so the header and footer
        // stay reachable by keyboard.
        if (inField && focusNextQueried(event.shiftKey)) event.preventDefault();
      }
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
        event.preventDefault();
        if (detail?.can_approve) void approve();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusNextQueried, queriedFieldIds, detail?.can_approve]);

  const applyPatch = useCallback(
    (next: Partial<DocumentDetail> & { fields?: Field[] }) => {
      setDetail((current) => (current ? { ...current, ...next } : current));
    },
    [],
  );

  const commitField = useCallback(
    async (fieldId: string, value: string) => {
      pendingEdits.current += 1;
      setSavingId(fieldId);
      try {
        const response = await fieldsApi.patch(fieldId, value.trim() || null);
        applyPatch({
          fields: response.affected_fields,
          line_items: response.line_items,
          reconciliation: response.reconciliation,
          fields_needing_review: response.fields_needing_review,
          can_approve: response.can_approve,
        });
        setError(null);
        // approve_blocked_reason is derived server-side; refresh it cheaply.
        void documents.get(id).then(setDetail).catch(() => undefined);
      } catch (caught) {
        setError(caught instanceof ApiError ? caught.message : "Could not save that change.");
      } finally {
        pendingEdits.current -= 1;
        setSavingId(null);
      }
    },
    [applyPatch, id],
  );

  const commitLineItem = useCallback(
    async (itemId: string, cell: string, value: string) => {
      pendingEdits.current += 1;
      try {
        const response = await lineItemsApi.patch(id, itemId, { [cell]: value.trim() || null });
        applyPatch({
          fields: response.fields,
          line_items: response.line_items,
          reconciliation: response.reconciliation,
          fields_needing_review: response.fields_needing_review,
          can_approve: response.can_approve,
        });
        setError(null);
        void documents.get(id).then(setDetail).catch(() => undefined);
      } catch (caught) {
        setError(caught instanceof ApiError ? caught.message : "Could not save that change.");
      } finally {
        pendingEdits.current -= 1;
      }
    },
    [applyPatch, id],
  );

  const addRow = useCallback(async () => {
    try {
      const response = await lineItemsApi.create(id, { description: "" });
      applyPatch({
        line_items: response.line_items,
        fields: response.fields,
        reconciliation: response.reconciliation,
        fields_needing_review: response.fields_needing_review,
        can_approve: response.can_approve,
      });
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not add a row.");
    }
  }, [applyPatch, id]);

  const deleteRow = useCallback(
    async (itemId: string) => {
      try {
        const response = await lineItemsApi.remove(id, itemId);
        applyPatch({
          line_items: response.line_items,
          fields: response.fields,
          reconciliation: response.reconciliation,
          fields_needing_review: response.fields_needing_review,
          can_approve: response.can_approve,
        });
      } catch (caught) {
        setError(caught instanceof ApiError ? caught.message : "Could not remove that row.");
      }
    },
    [applyPatch, id],
  );

  const reprocess = useCallback(async () => {
    setReprocessing(true);
    setError(null);
    try {
      await documents.reprocess(id);
      await load();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "This document could not be reprocessed.",
      );
    } finally {
      setReprocessing(false);
    }
  }, [id, load]);

  const approve = useCallback(async () => {
    setApproving(true);
    try {
      await documents.approve(id);
      navigate("/documents");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not approve this document.");
    } finally {
      setApproving(false);
    }
  }, [id, navigate]);

  const dismiss = useCallback(
    async (code: string) => {
      try {
        setDetail(await documents.dismissFlag(id, code));
      } catch {
        setError("Could not dismiss that.");
      }
    },
    [id],
  );

  if (loading) return <Loading label="Opening document" />;
  if (!detail) return <ErrorNote>{error ?? "That document does not exist."}</ErrorNote>;

  const { document: meta, fields, line_items, reconciliation, flags } = detail;
  const editable = canWrite && meta.status === "needs_review";
  const outstanding = detail.fields_needing_review;
  const activeFlags = flags.filter((flag) => !flag.dismissed_at);

  if (meta.status === "uploaded" || meta.status === "processing") {
    return (
      <div className="review review--waiting">
        <p className="micro">Reading {meta.filename}…</p>
      </div>
    );
  }

  return (
    <div className="review">
      <header className="review__header">
        <button
          type="button"
          className="review__back"
          onClick={() => navigate("/documents")}
          aria-label="Back to documents"
        >
          ←
        </button>
        <span className="review__filename">{meta.filename}</span>
        <span className="review__vendor">{detail.vendor?.name ?? "Unknown supplier"}</span>
        <span className="micro review__type">{docTypeLabel(meta.doc_type)}</span>

        <span className="review__spacer" />

        <span className="review__count" data-clear={outstanding === 0 || undefined}>
          {outstanding === 0 ? "nothing queried" : `${outstanding} queried`}
        </span>
        {canWrite ? (
          <Button
            emphasis="quiet"
            onClick={reprocess}
            disabled={meta.status === "approved" || reprocessing}
          >
            {reprocessing ? "Reading" : "Reprocess"}
          </Button>
        ) : null}
      </header>

      <div className="review__body">
        <DocumentPane
          pageUrls={detail.page_images}
          fields={fields}
          lineItems={line_items}
          activeId={activeId}
          filename={meta.filename}
        />

        <section className="review__fields" aria-label="Extracted fields">
          {meta.status === "failed" ? (
            <Banner severity="error">{meta.failure_reason}</Banner>
          ) : null}

          {activeFlags.map((flag) => (
            <Banner
              key={flag.code}
              severity={flag.severity}
              onDismiss={canWrite ? () => dismiss(flag.code) : undefined}
            >
              {flag.message}
            </Banner>
          ))}

          {error ? <ErrorNote>{error}</ErrorNote> : null}

          {GROUP_ORDER.map((group) => {
            const groupFields = fields.filter((field) => field.group === group);
            if (groupFields.length === 0) return null;
            return (
              <div key={group} className="review__group">
                <GroupHeading>{GROUP_TITLES[group]}</GroupHeading>
                {groupFields.map((field) => (
                  <FieldRow
                    key={field.id}
                    field={field}
                    active={field.id === activeId}
                    disabled={!editable}
                    saving={savingId === field.id}
                    onFocus={setActiveId}
                    onCommit={commitField}
                    registerRef={registerRef}
                  />
                ))}
                {/* The strip sits immediately below the Amounts group. */}
                {group === "amounts" ? (
                  <ReconciliationStrip reconciliation={reconciliation} />
                ) : null}
              </div>
            );
          })}

          <div className="review__group">
            <GroupHeading>Line items</GroupHeading>
            <LineItemTable
              items={line_items}
              disabled={!editable}
              activeId={activeId}
              onFocus={setActiveId}
              onCommit={commitLineItem}
              onAdd={addRow}
              onDelete={deleteRow}
            />
          </div>
        </section>
      </div>

      <footer className="review__footer">
        <span className="review__footer-count">
          {outstanding === 0
            ? "Everything on this document has been checked."
            : `${outstanding} ${outstanding === 1 ? "field needs" : "fields need"} checking.`}
        </span>
        <Button
          emphasis="solid"
          disabled={!detail.can_approve || !canWrite || approving}
          title={detail.approve_blocked_reason ?? "Approve this document (Ctrl+Enter)"}
          onClick={approve}
        >
          {approving ? "Approving" : "Approve"}
        </Button>
      </footer>
    </div>
  );
}
