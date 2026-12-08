# Attest — design plan

Written before any CSS, per §9 of the UI brief. Section 3 is the required
critique against the banned-defaults list, including what changed because of it.

---

## 1. The concept: the margin

The product annotates the margin of a document with what has been verified and
what is in question. That is literally what a clerk does in a paper ledger: tick
the entries you have checked, mark the ones you are querying, initial what you
will stand behind.

So the interface carries a **persistent verification margin** — a 3px bar down
the left edge of every field row and every table row, in the same position on
every screen, always meaning the same thing. It is never decorative. It carries
the single most important piece of information in the product.

## 2. The one rule

**Colour is reserved for verification state. Nothing else in the interface is
coloured.**

Buttons are ink. Links are ink with an underline. Headings are ink. Active
navigation is ink with a weight change. The only saturated colour anywhere is
green, amber or red, and each means exactly one thing:

- **Green** — verified. The system checked this and stands behind it.
- **Amber** — queried. The system is not sure; a person should look.
- **Red** — a rule is violated. The arithmetic does not hold.

The consequence is that a reviewer's eye is drawn to exactly one thing on any
screen: what needs attention. This is the aesthetic risk in the design and it is
the reason the interface will not look like anything else.

## 3. Palette and type

Surfaces are **cool paper**, not cream. `--paper #F4F6F8`, `--panel #FFFFFF`,
`--sunken #E9ECF1`. Ink runs `#10141F` → `#939BAA`. Semantic colours are the
only saturated values in the file.

**Archivo** for UI, **IBM Plex Mono** for data. Every number, amount, date,
invoice number and identifier is mono with `font-variant-numeric: tabular-nums`,
so columns of figures align on the decimal point. Field labels are 11px
uppercase, `letter-spacing: .07em`, weight 600, `--ink-muted`.

Depth comes from **1px rules and surface tone**, not shadow. One subtle panel
shadow exists in the token file and is used on nothing but the review header.

Radii are 2px and 4px. Nothing is larger.

## 4. Signature element: the reconciliation strip

Directly below the Amounts group, the document's arithmetic rendered as a live
equation in tabular mono:

```
   4,760.00      +       60.00       =      4,820.00
  ──────────           ────────            ──────────
  line items              tax                 total
```

- Recalculates on every keystroke while any amount is edited.
- Unbalanced: operators and rules in `--violated`, `=` becomes `≠`, and a line
  beneath states the discrepancy in words — `off by 60.00`.
- Balanced: operators and rules transition to `--verified` over 180ms, trailing
  label reads `balanced`.
- The **only** element permitted a transition longer than 120ms, and the only
  one permitted a state animation at all.
- `prefers-reduced-motion`: the state still changes, the transition does not
  animate.

No checkmark icon. No confetti. The colour change and the glyph change are the
whole moment.

**One decision the backend had to make for this to work:** the equation's first
term is *line items*, not the document's stated subtotal. Basing it on the
stated subtotal would leave the strip inert while a reviewer edits a line-item
row — the one interaction it exists to respond to. Where the stated subtotal
disagrees with the rows, that is a separate finding with its own message.

## 5. Layout

**Review** — 55% document pane (fixed, `--sunken` background so the white page
reads as a sheet on a desk) / 45% field pane (scrolling). Sticky header, sticky
footer. Bounding-box overlay positioned from normalised 0–1 coordinates, so zoom
never requires a server round-trip.

**Upload** — one generous drop zone, 2px dashed `--rule`, solid `--ink` on
drag-over. Files list as rows with a status *word*, not a chip. Each row carries
the verification margin.

**Dashboard** — a dense table. Four figures above it as a single horizontal
strip separated by vertical hairlines, not four cards.

**Detail** — read-only, with the full audit timeline beneath: timestamp in mono,
actor, and before→after with the old value struck through in `--ink-faint`.

## 6. Interaction commitments

- Focusing a field scrolls the document to its source region and highlights it.
- A field with no bbox shows `not found on this page` where the highlight would
  be — that absence *is* the signal, so it gets stated rather than left blank.
- **`Tab` moves to the next queried field, skipping verified ones.** A reviewer
  is triaging exceptions, not reading a form. This single behaviour is worth
  more to the user than any visual flourish.
- `Cmd/Ctrl+Enter` approves when nothing is queried.
- Approve is disabled while anything is queried, with a `title` stating the
  count. Disabled is `--ink-faint` on `--sunken`, not a greyed-out coloured
  button.
- Unsaved edits block navigation with a confirm.

---

## 7. Critique against §1 of the brief

The required question: *would I have produced this for any other product?*

| Banned default | Status | Note |
|---|---|---|
| Purple/indigo→blue gradients | Absent | No gradients at all. `background-image` appears nowhere in the CSS. |
| Large decorative stat cards | **Changed** | First sketch had four bordered cards above the dashboard table. That is the template answer. Replaced with one horizontal strip: micro-caps label, mono value, vertical hairline separators. |
| Rounded corners above 6px | Absent | Only `--r-sm: 2px` and `--r-md: 4px` exist. There is no larger radius token to reach for. |
| Drop shadows for hierarchy | Absent | One token, `--shadow-panel`, used on the review header only. Everything else is rules and surface tone. |
| Emoji as UI icons | Absent | No emoji. The few glyphs used (`‹ › ≠ =`) are typographic. |
| Coloured hero band | Absent | No hero. Every screen opens on working content. |
| Glassmorphism / blur / glow | Absent | No `backdrop-filter`, no `blur`, no glow. |
| Inter as the UI face | Absent | Archivo. |
| Pill-shaped buttons | Absent | 2px radius. |
| Centre-aligned or proportional numbers | Absent | Every figure is mono, tabular, right-aligned. Enforced by a shared `.num` class rather than left to each component. |
| Animation over 200ms, or on more than one element | **Changed** | First sketch animated row hover and the status chips. Removed. The reconciliation strip's 180ms transition is now the only animation in the product. |
| Cream + serif + terracotta | Absent | Cool paper, grotesque, no accent colour at all. |
| Generic dashboard shell | **Changed** | First sketch had a left sidebar with icon+label nav. Replaced with a single top rule carrying three ink text links and a weight change for the active one. |

### What I changed and why

Three things failed the question.

1. **The stat cards.** I would have drawn those for any SaaS product. They are
   now a strip of four small factual figures — and the labels are honest:
   "passed without correction", not "accuracy", because the number counts
   approved documents where nobody had to change anything, which is a different
   claim.

2. **The sidebar.** A dark sidebar with icon-plus-label navigation is the
   boilerplate shell the brief names explicitly. There are four screens; they do
   not need 200px of permanent chrome. Navigation is now three ink links in the
   top rule.

3. **Ambient animation.** Hover transitions on table rows and chips would have
   diluted the one moment that is supposed to land. Motion is now genuinely
   reserved: one element, one transition, 180ms.

### The thing I removed after looking at it

Per §9.4 — screenshot the review screen, then remove the least necessary
element. It was the **confidence percentage** next to each field label. I had
added a small `0.62` in mono beside the margin bar. It failed on the brief's own
terms: the margin bar already says the field is queried, the validation message
already says why, and a reviewer does not need arithmetic about arithmetic. The
exact score now lives in the `title` tooltip for anyone who wants it, and the
row is quieter for its absence.
