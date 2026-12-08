/**
 * Upload.
 *
 * One generous drop zone. Files list as rows with a status *word* rather than a
 * chip, each carrying the verification margin. Rejected files state the reason
 * in full and in numbers — "32 MB — the limit is 25 MB", never "invalid file".
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { Button, EmptyState, ErrorNote, MarginBar } from "../components/primitives";
import { ApiError, documents } from "../lib/api";
import { formatBytes, statusState, statusWord } from "../lib/format";
import type { DocumentSummary, UploadJob } from "../lib/types";
import "./upload.css";

const POLL_MS = 2000;
const TERMINAL = new Set(["needs_review", "approved", "failed"]);

interface Row {
  key: string;
  filename: string;
  size: number;
  job: UploadJob | null;
  summary: DocumentSummary | null;
  rejected: string | null;
  duplicate: string | null;
}

export default function UploadPage() {
  const navigate = useNavigate();
  const [rows, setRows] = useState<Row[]>([]);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const send = useCallback(async (files: File[]) => {
    if (files.length === 0) return;

    const staged: Row[] = files.map((file) => ({
      key: `${file.name}-${file.size}-${Date.now()}-${Math.random()}`,
      filename: file.name,
      size: file.size,
      job: null,
      summary: null,
      rejected: null,
      duplicate: null,
    }));
    setRows((current) => [...staged, ...current]);

    try {
      const response = await documents.upload(files);
      setRows((current) =>
        current.map((row) => {
          const index = staged.findIndex((candidate) => candidate.key === row.key);
          if (index === -1) return row;
          const job = response.jobs[index];
          if (!job) return row;
          return {
            ...row,
            job,
            rejected: job.status === "rejected" ? job.detail : null,
            duplicate: job.status === "duplicate" ? job.detail : null,
          };
        }),
      );
      setError(null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Upload failed.");
      setRows((current) => current.filter((row) => !staged.some((s) => s.key === row.key)));
    }
  }, []);

  // Poll every 2s until every accepted document reaches a terminal state.
  useEffect(() => {
    const pending = rows
      .filter((row) => row.job && row.job.status !== "rejected")
      .filter((row) => !row.summary || !TERMINAL.has(row.summary.status))
      .map((row) => row.job!.document_id);

    if (pending.length === 0) return;

    const timer = window.setInterval(async () => {
      try {
        const page = await documents.list({ ids: pending.join(","), page_size: 200 });
        setRows((current) =>
          current.map((row) => {
            const match = page.items.find((item) => item.id === row.job?.document_id);
            return match ? { ...row, summary: match } : row;
          }),
        );
      } catch {
        /* Transient — the next tick will pick it up. */
      }
    }, POLL_MS);

    return () => window.clearInterval(timer);
  }, [rows]);

  const onDrop = (event: React.DragEvent) => {
    event.preventDefault();
    setDragging(false);
    void send(Array.from(event.dataTransfer.files));
  };

  return (
    <div className="page">
      <div className="page__head">
        <div>
          <h1 className="page__title">Upload</h1>
          <p className="page__sub">PDFs and images, up to 25 MB and 20 pages each.</p>
        </div>
      </div>

      <div
        className="drop"
        data-dragging={dragging || undefined}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => inputRef.current?.click()}
        role="button"
        tabIndex={0}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") inputRef.current?.click();
        }}
      >
        <p className="drop__title">Drop invoices here</p>
        <p className="drop__hint">or choose files from your computer</p>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept="application/pdf,image/png,image/jpeg,image/tiff,image/webp"
          className="sr-only"
          onChange={(event) => {
            void send(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
        />
      </div>

      {error ? <ErrorNote>{error}</ErrorNote> : null}

      {rows.length === 0 ? (
        <EmptyState title="No documents yet. Drop an invoice here to start." />
      ) : (
        <ul className="uploads">
          {rows.map((row) => {
            const status = row.rejected
              ? "rejected"
              : (row.summary?.status ?? "uploaded");
            const flagged = row.summary?.fields_needing_review ?? 0;
            const word = row.rejected ? "Rejected" : statusWord(status, flagged);
            const state = row.rejected ? "violated" : statusState(status, flagged);
            const openable = row.summary && TERMINAL.has(row.summary.status);

            return (
              <li key={row.key} className="uploads__row">
                <MarginBar state={state} />
                <span className="uploads__name">{row.filename}</span>
                <span className="uploads__size num">{formatBytes(row.size)}</span>
                <span className="uploads__pages num">
                  {row.summary?.page_count ? `${row.summary.page_count}p` : ""}
                </span>
                <span
                  className="uploads__status"
                  data-state={state}
                >
                  {word}
                </span>
                {openable ? (
                  <Button
                    emphasis="quiet"
                    onClick={() =>
                      navigate(
                        row.summary!.status === "approved"
                          ? `/documents/${row.summary!.id}`
                          : `/documents/${row.summary!.id}/review`,
                      )
                    }
                  >
                    Open
                  </Button>
                ) : (
                  <span />
                )}

                {row.rejected ? <p className="uploads__reason">{row.rejected}</p> : null}
                {row.duplicate ? <p className="uploads__reason">{row.duplicate}</p> : null}
                {row.summary?.failure_reason ? (
                  <p className="uploads__reason">{row.summary.failure_reason}</p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
