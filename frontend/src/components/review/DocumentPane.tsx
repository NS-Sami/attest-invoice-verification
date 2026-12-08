/**
 * The document pane.
 *
 * Highlight positions come from normalised 0–1 bboxes, so zooming is pure CSS
 * and never re-requests anything from the server. That is the whole reason the
 * backend normalises coordinates in the first place.
 *
 * When a selected field has no bbox, the pane says `not found on this page`
 * rather than showing nothing — the absence *is* the signal, and hiding it
 * would throw away the most useful thing the system knows about that value.
 */

import { useEffect, useMemo, useRef, useState } from "react";

import { AuthedImage, Button } from "../primitives";
import type { BBox, Field, LineItem } from "../../lib/types";
import "./document-pane.css";

export type Zoom = "fit" | "100" | "150";

interface Highlight {
  id: string;
  bbox: BBox;
  active: boolean;
}

/**
 * Convert a normalised bbox to CSS percentages. Pure — unit tested.
 *
 * Rounded to four decimals: `0.18 * 100` is `18.000000000000004` in binary
 * floating point, and there is no display on earth where the difference is
 * visible. Emitting it would just be noise in the DOM.
 */
export function bboxToStyle(bbox: BBox): {
  left: string;
  top: string;
  width: string;
  height: string;
} {
  const percent = (value: number): string => `${Number((value * 100).toFixed(4))}%`;
  return {
    left: percent(bbox.x),
    top: percent(bbox.y),
    width: percent(bbox.w),
    height: percent(bbox.h),
  };
}

interface Props {
  pageUrls: string[];
  fields: Field[];
  lineItems: LineItem[];
  activeId: string | null;
  filename: string;
}

export default function DocumentPane({ pageUrls, fields, lineItems, activeId, filename }: Props) {
  const [zoom, setZoom] = useState<Zoom>("fit");
  const [page, setPage] = useState(1);
  const scrollRef = useRef<HTMLDivElement>(null);
  const activeRef = useRef<HTMLDivElement>(null);

  const rows = useMemo(() => [...fields, ...lineItems], [fields, lineItems]);
  const active = useMemo(
    () => rows.find((row) => row.id === activeId) ?? null,
    [rows, activeId],
  );

  // Selecting a field turns to its page and scrolls its region into view.
  useEffect(() => {
    if (!active?.bbox) return;
    setPage(active.bbox.page);
  }, [active]);

  useEffect(() => {
    const target = activeRef.current;
    // Feature-detected rather than assumed: not every environment that renders
    // this component implements scrollIntoView, and failing to scroll is a far
    // better outcome than throwing during a commit.
    if (!target || typeof target.scrollIntoView !== "function") return;
    target.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [activeId, page]);

  const highlights = useMemo<Highlight[]>(() => {
    return rows
      .filter((row) => row.bbox?.page === page)
      .filter((row) => row.needs_review || row.id === activeId)
      .map((row) => ({
        id: row.id,
        bbox: row.bbox as BBox,
        active: row.id === activeId,
      }));
  }, [rows, page, activeId]);

  const pageUrl = pageUrls[page - 1];
  const ungrounded = active !== null && active.bbox === null;

  return (
    <section className="doc-pane" aria-label="Document">
      <div className="doc-pane__scroll" ref={scrollRef}>
        {pageUrl ? (
          <div className={`doc-pane__sheet doc-pane__sheet--${zoom}`}>
            <AuthedImage
              src={pageUrl}
              alt={`${filename}, page ${page}`}
              className="doc-pane__image"
            />
            <div className="doc-pane__overlay" aria-hidden="true">
              {highlights.map((highlight) => (
                <div
                  key={highlight.id}
                  ref={highlight.active ? activeRef : undefined}
                  className="doc-pane__box"
                  data-active={highlight.active || undefined}
                  style={bboxToStyle(highlight.bbox)}
                />
              ))}
            </div>
          </div>
        ) : (
          <div className="doc-pane__missing">
            <p className="micro">This page has not been rendered.</p>
          </div>
        )}
      </div>

      {ungrounded ? (
        <p className="doc-pane__absent" role="status">
          Not found on this page.
        </p>
      ) : null}

      <div className="doc-pane__controls">
        <div className="doc-pane__zoom" role="group" aria-label="Zoom">
          {(["fit", "100", "150"] as const).map((level) => (
            <button
              key={level}
              type="button"
              className="doc-pane__zoom-btn"
              data-active={zoom === level || undefined}
              aria-pressed={zoom === level}
              onClick={() => setZoom(level)}
            >
              {level === "fit" ? "Fit" : `${level}%`}
            </button>
          ))}
        </div>

        {pageUrls.length > 1 ? (
          <div className="doc-pane__pager">
            <Button
              emphasis="quiet"
              onClick={() => setPage((n) => Math.max(1, n - 1))}
              disabled={page <= 1}
              aria-label="Previous page"
            >
              ‹
            </Button>
            <span className="mono doc-pane__count">
              {page} / {pageUrls.length}
            </span>
            <Button
              emphasis="quiet"
              onClick={() => setPage((n) => Math.min(pageUrls.length, n + 1))}
              disabled={page >= pageUrls.length}
              aria-label="Next page"
            >
              ›
            </Button>
          </div>
        ) : null}
      </div>
    </section>
  );
}
