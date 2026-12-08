/**
 * Component tests for the three things the review screen depends on being
 * right: the reconciliation strip's state transitions, the field row's
 * verification states, and the bbox coordinate mapping.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthedImage } from "../primitives";
import { tokens } from "../../lib/api";

import DocumentPane, { bboxToStyle } from "./DocumentPane";
import FieldRow from "./FieldRow";
import ReconciliationStrip from "./ReconciliationStrip";
import { marginState } from "../../lib/format";
import type { BBox, Field, LineItem, Reconciliation } from "../../lib/types";

// ── shared stubs ──────────────────────────────────────────────────────────

/**
 * `AuthedImage` fetches page bytes with the bearer token, so anything that
 * renders a document pane needs `fetch` and the object-URL APIs stubbed —
 * jsdom implements neither of the latter.
 */
const objectUrls: string[] = [];
const revoked: string[] = [];

function stubImageFetch(response?: () => Response): void {
  objectUrls.length = 0;
  revoked.length = 0;
  tokens.set("test-access-token");

  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      response
        ? response()
        : new Response(new Blob(["png-bytes"], { type: "image/png" }), {
            status: 200,
            headers: { "content-type": "image/png" },
          }),
    ),
  );
  URL.createObjectURL = ((): string => {
    const url = `blob:mock-${objectUrls.length}`;
    objectUrls.push(url);
    return url;
  }) as typeof URL.createObjectURL;
  URL.revokeObjectURL = ((url: string): void => {
    revoked.push(url);
  }) as typeof URL.revokeObjectURL;
}

beforeEach(() => stubImageFetch());

afterEach(() => {
  tokens.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  // The object-URL stubs are deliberately left in place: Testing Library's own
  // afterEach unmounts components *after* this one runs, and those unmounts
  // call revokeObjectURL. Removing it here would throw during cleanup.
});

// ── fixtures ──────────────────────────────────────────────────────────────

function reconciliation(overrides: Partial<Reconciliation> = {}): Reconciliation {
  return {
    line_items_sum: "4760.00",
    subtotal: "4760.00",
    tax_amount: "60.00",
    discount_amount: null,
    shipping_amount: null,
    total_amount: "4820.00",
    expected_total: "4820.00",
    difference: "0.00",
    balances: true,
    basis: "line_items",
    checkable: true,
    currency: "USD",
    ...overrides,
  };
}

function field(overrides: Partial<Field> = {}): Field {
  return {
    id: "f1",
    field_name: "total_amount",
    label: "Total",
    group: "amounts",
    value: "4820.00",
    display_value: "$4,820.00",
    data_type: "currency",
    confidence: 1,
    needs_review: false,
    grounded: true,
    was_corrected: false,
    source_snippet: "Total Due 4,820.00",
    bbox: { page: 1, x: 0.71, y: 0.83, w: 0.18, h: 0.03 },
    validation_errors: [],
    corrected_value: null,
    corrected_at: null,
    confidence_reasons: ["Found in the document text and consistent with every rule."],
    ...overrides,
  };
}

// ── reconciliation strip ──────────────────────────────────────────────────

describe("ReconciliationStrip", () => {
  it("renders the equation with an equals sign when it balances", () => {
    render(<ReconciliationStrip reconciliation={reconciliation()} />);
    expect(screen.getByText("balanced")).toBeInTheDocument();
    expect(screen.getByText("=")).toBeInTheDocument();
    expect(screen.queryByText("≠")).not.toBeInTheDocument();
  });

  it("states the discrepancy in words when it does not balance", () => {
    render(
      <ReconciliationStrip
        reconciliation={reconciliation({
          balances: false,
          total_amount: "4880.00",
          difference: "60.00",
        })}
      />,
    );
    expect(screen.getByText("off by 60.00")).toBeInTheDocument();
  });

  it("changes the glyph from = to ≠ when unbalanced", () => {
    render(
      <ReconciliationStrip
        reconciliation={reconciliation({ balances: false, difference: "60.00" })}
      />,
    );
    expect(screen.getByText("≠")).toBeInTheDocument();
    expect(screen.queryByText("=")).not.toBeInTheDocument();
  });

  it("carries the state on a data attribute, not only in colour", () => {
    const { container, rerender } = render(
      <ReconciliationStrip reconciliation={reconciliation()} />,
    );
    expect(container.querySelector(".recon")).toHaveAttribute("data-state", "balanced");

    rerender(
      <ReconciliationStrip reconciliation={reconciliation({ balances: false })} />,
    );
    expect(container.querySelector(".recon")).toHaveAttribute("data-state", "unbalanced");
  });

  it("omits terms the document does not state", () => {
    render(
      <ReconciliationStrip
        reconciliation={reconciliation({ discount_amount: null, shipping_amount: null })}
      />,
    );
    expect(screen.queryByText("discount")).not.toBeInTheDocument();
    expect(screen.queryByText("shipping")).not.toBeInTheDocument();
    expect(screen.getByText("tax")).toBeInTheDocument();
  });

  it("includes discount and shipping when they are present", () => {
    render(
      <ReconciliationStrip
        reconciliation={reconciliation({
          discount_amount: "100.00",
          shipping_amount: "50.00",
        })}
      />,
    );
    expect(screen.getByText("discount")).toBeInTheDocument();
    expect(screen.getByText("shipping")).toBeInTheDocument();
    expect(screen.getByText("−")).toBeInTheDocument();
  });

  it("says so plainly when there is nothing to reconcile", () => {
    render(
      <ReconciliationStrip
        reconciliation={reconciliation({ checkable: false, basis: "none" })}
      />,
    );
    expect(
      screen.getByText(/nothing on this document to check the total against/i),
    ).toBeInTheDocument();
  });

  it("labels the first term from the basis the backend used", () => {
    const { rerender } = render(
      <ReconciliationStrip reconciliation={reconciliation({ basis: "line_items" })} />,
    );
    expect(screen.getByText("line items")).toBeInTheDocument();

    rerender(<ReconciliationStrip reconciliation={reconciliation({ basis: "subtotal" })} />);
    expect(screen.getByText("subtotal")).toBeInTheDocument();
  });

  it("announces the outcome to assistive technology", () => {
    render(
      <ReconciliationStrip
        reconciliation={reconciliation({ balances: false, difference: "60.00" })}
      />,
    );
    expect(screen.getByRole("status")).toHaveAttribute(
      "aria-label",
      expect.stringContaining("off by 60.00"),
    );
  });
});

// ── field row ─────────────────────────────────────────────────────────────

describe("FieldRow", () => {
  const noop = () => undefined;

  it("shows a verified margin for a clean field", () => {
    const { container } = render(
      <FieldRow field={field()} active={false} onFocus={noop} onCommit={noop} />,
    );
    expect(container.querySelector(".margin-bar")).toHaveAttribute("data-state", "verified");
  });

  it("shows a queried margin for a flagged field", () => {
    const { container } = render(
      <FieldRow
        field={field({ needs_review: true, grounded: false })}
        active={false}
        onFocus={noop}
        onCommit={noop}
      />,
    );
    expect(container.querySelector(".margin-bar")).toHaveAttribute("data-state", "queried");
  });

  it("shows a violated margin when a rule is broken", () => {
    const { container } = render(
      <FieldRow
        field={field({
          needs_review: true,
          validation_errors: [
            {
              field_name: "total_amount",
              message: "line items sum to 4,760.00 — off by 60.00",
              severity: "error",
              rule: "subtotal_plus_tax_equals_total",
            },
          ],
        })}
        active={false}
        onFocus={noop}
        onCommit={noop}
      />,
    );
    expect(container.querySelector(".margin-bar")).toHaveAttribute("data-state", "violated");
  });

  it("distinguishes a human correction from machine verification", () => {
    const { container } = render(
      <FieldRow
        field={field({ was_corrected: true, corrected_at: "2026-03-14T10:00:00Z" })}
        active={false}
        onFocus={noop}
        onCommit={noop}
      />,
    );
    expect(container.querySelector(".margin-bar")).toHaveAttribute("data-state", "corrected");
  });

  it("renders the validation message with its numbers", () => {
    render(
      <FieldRow
        field={field({
          validation_errors: [
            {
              field_name: "total_amount",
              message: "line items sum to 4,760.00 — off by 60.00",
              severity: "error",
              rule: "r",
            },
          ],
        })}
        active={false}
        onFocus={noop}
        onCommit={noop}
      />,
    );
    expect(screen.getByText(/off by 60\.00/)).toBeInTheDocument();
  });

  it("never displays the confidence score on the row itself", () => {
    render(
      <FieldRow
        field={field({ confidence: 0.62, needs_review: true })}
        active={false}
        onFocus={noop}
        onCommit={noop}
      />,
    );
    // It lives in the tooltip, not as a badge competing with the margin bar.
    expect(screen.queryByText("0.62")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Total")).toHaveAttribute(
      "title",
      expect.stringContaining("Confidence 0.62"),
    );
  });

  it("commits on blur, not on every keystroke", async () => {
    const onCommit = vi.fn();
    render(<FieldRow field={field()} active onFocus={noop} onCommit={onCommit} />);

    const input = screen.getByLabelText("Total");
    await userEvent.clear(input);
    await userEvent.type(input, "5000.00");
    expect(onCommit).not.toHaveBeenCalled();

    await userEvent.tab();
    expect(onCommit).toHaveBeenCalledWith("f1", "5000.00");
  });

  it("does not commit when the value is unchanged", async () => {
    const onCommit = vi.fn();
    render(<FieldRow field={field()} active onFocus={noop} onCommit={onCommit} />);
    await userEvent.click(screen.getByLabelText("Total"));
    await userEvent.tab();
    expect(onCommit).not.toHaveBeenCalled();
  });

  it("reverts the draft on Escape", async () => {
    render(<FieldRow field={field()} active onFocus={noop} onCommit={vi.fn()} />);
    const input = screen.getByLabelText("Total") as HTMLInputElement;
    await userEvent.clear(input);
    await userEvent.type(input, "999");
    await userEvent.keyboard("{Escape}");
    expect(input.value).toBe("4820.00");
  });

  it("renders currency fields in the mono, right-aligned face", () => {
    render(<FieldRow field={field()} active={false} onFocus={noop} onCommit={vi.fn()} />);
    expect(screen.getByLabelText("Total").className).toContain("field-row__input--num");
  });

  it("is read-only when the document cannot be edited", () => {
    render(<FieldRow field={field()} active={false} disabled onFocus={noop} onCommit={vi.fn()} />);
    expect(screen.getByLabelText("Total")).toBeDisabled();
  });
});

// ── bbox mapping ──────────────────────────────────────────────────────────

describe("bboxToStyle", () => {
  it("maps normalised coordinates to percentages", () => {
    const bbox: BBox = { page: 1, x: 0.71, y: 0.83, w: 0.18, h: 0.03 };
    expect(bboxToStyle(bbox)).toEqual({
      left: "71%",
      top: "83%",
      width: "18%",
      height: "3%",
    });
  });

  it("does not leak floating-point noise into the DOM", () => {
    const style = bboxToStyle({ page: 1, x: 0.29, y: 0.07, w: 0.18, h: 0.03 });
    for (const value of Object.values(style)) {
      expect(value).not.toMatch(/\d{6,}%/);
    }
  });

  it("maps the origin", () => {
    expect(bboxToStyle({ page: 1, x: 0, y: 0, w: 1, h: 1 })).toEqual({
      left: "0%",
      top: "0%",
      width: "100%",
      height: "100%",
    });
  });

  it("is zoom-independent — percentages never reference pixels", () => {
    const style = bboxToStyle({ page: 2, x: 0.5, y: 0.25, w: 0.1, h: 0.05 });
    for (const value of Object.values(style)) {
      expect(value.endsWith("%")).toBe(true);
    }
  });
});

// ── document pane ─────────────────────────────────────────────────────────

describe("DocumentPane", () => {
  const lineItems: LineItem[] = [];

  it("states the absence when the active field has no bbox", async () => {
    render(
      <DocumentPane
        pageUrls={["/page1.png"]}
        fields={[field({ id: "f9", bbox: null, needs_review: true })]}
        lineItems={lineItems}
        activeId="f9"
        filename="invoice.pdf"
      />,
    );
    expect(await screen.findByText("Not found on this page.")).toBeInTheDocument();
  });

  it("says nothing when the active field is grounded", async () => {
    render(
      <DocumentPane
        pageUrls={["/page1.png"]}
        fields={[field()]}
        lineItems={lineItems}
        activeId="f1"
        filename="invoice.pdf"
      />,
    );
    expect(await screen.findByAltText("invoice.pdf, page 1")).toBeInTheDocument();
    expect(screen.queryByText("Not found on this page.")).not.toBeInTheDocument();
  });

  it("draws the active field's box distinctly", async () => {
    const { container } = render(
      <DocumentPane
        pageUrls={["/page1.png"]}
        fields={[field({ id: "a" }), field({ id: "b", needs_review: true })]}
        lineItems={lineItems}
        activeId="a"
        filename="invoice.pdf"
      />,
    );
    await screen.findByAltText("invoice.pdf, page 1");
    const boxes = container.querySelectorAll(".doc-pane__box");
    expect(boxes).toHaveLength(2);
    expect(container.querySelectorAll(".doc-pane__box[data-active]")).toHaveLength(1);
  });

  it("only shows a pager for multi-page documents", async () => {
    const { rerender } = render(
      <DocumentPane
        pageUrls={["/p1.png"]}
        fields={[]}
        lineItems={[]}
        activeId={null}
        filename="a.pdf"
      />,
    );
    await screen.findByAltText("a.pdf, page 1");
    expect(screen.queryByLabelText("Next page")).not.toBeInTheDocument();

    rerender(
      <DocumentPane
        pageUrls={["/p1.png", "/p2.png"]}
        fields={[]}
        lineItems={[]}
        activeId={null}
        filename="a.pdf"
      />,
    );
    expect(await screen.findByLabelText("Next page")).toBeInTheDocument();
  });
});

// ── authenticated images ──────────────────────────────────────────────────

/**
 * Regression tests for a bug that shipped: page images were rendered with a
 * plain `<img src>`, which cannot carry the Authorization header the endpoint
 * requires. The browser issued an anonymous GET, got a 401, and drew a broken
 * image icon.
 */
describe("AuthedImage", () => {
  it("sends the bearer token that a plain <img> could not", async () => {
    render(<AuthedImage src="/api/v1/documents/abc/pages/1.png" alt="page 1" />);

    await waitFor(() => expect(fetch).toHaveBeenCalled());
    const [, init] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0] as [
      string,
      RequestInit,
    ];
    expect((init.headers as Record<string, string>).Authorization).toBe(
      "Bearer test-access-token",
    );
  });

  it("renders the fetched bytes as an object URL", async () => {
    render(<AuthedImage src="/api/v1/documents/abc/pages/1.png" alt="page 1" />);
    const image = await screen.findByAltText("page 1");
    expect(image).toHaveAttribute("src", "blob:mock-0");
  });

  it("strips an absolute origin so the dev proxy is not bypassed", async () => {
    render(
      <AuthedImage
        src="http://localhost:8000/api/v1/documents/abc/pages/1.png"
        alt="page 1"
      />,
    );
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    const [url] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0] as [string];
    expect(url).toBe("/api/v1/documents/abc/pages/1.png");
  });

  it("revokes the object URL on unmount", async () => {
    const { unmount } = render(
      <AuthedImage src="/api/v1/documents/abc/pages/1.png" alt="page 1" />,
    );
    await screen.findByAltText("page 1");
    unmount();
    expect(revoked).toContain("blob:mock-0");
  });

  it("states the failure rather than showing a broken image", async () => {
    stubImageFetch(
      () =>
        new Response(
          JSON.stringify({ type: "not_found", detail: "That page is missing." }),
          { status: 404, headers: { "content-type": "application/problem+json" } },
        ),
    );
    render(<AuthedImage src="/api/v1/documents/abc/pages/9.png" alt="page 9" />);
    expect(await screen.findByText("That page is missing.")).toBeInTheDocument();
    expect(screen.queryByAltText("page 9")).not.toBeInTheDocument();
  });
});

// ── margin state resolution ───────────────────────────────────────────────

describe("marginState", () => {
  it("ranks a violated rule above everything else", () => {
    expect(
      marginState(
        field({
          was_corrected: true,
          needs_review: true,
          validation_errors: [
            { field_name: "f", message: "m", severity: "error", rule: "r" },
          ],
        }),
      ),
    ).toBe("violated");
  });

  it("ranks a human correction above machine verification", () => {
    expect(marginState(field({ was_corrected: true, needs_review: false }))).toBe("corrected");
  });

  it("treats a warning as queried, not violated", () => {
    expect(
      marginState(
        field({
          needs_review: true,
          validation_errors: [
            { field_name: "f", message: "m", severity: "warning", rule: "r" },
          ],
        }),
      ),
    ).toBe("queried");
  });
});
