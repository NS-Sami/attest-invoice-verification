/** Editable line-item table. Each row carries the verification margin. */

import { useEffect, useRef, useState } from "react";

import { Button, MarginBar } from "../primitives";
import { hasError, marginState } from "../../lib/format";
import type { LineItem } from "../../lib/types";
import "./line-items.css";

type Cell = "description" | "quantity" | "unit_price" | "amount";

interface Props {
  items: LineItem[];
  disabled?: boolean;
  activeId: string | null;
  onFocus: (id: string) => void;
  onCommit: (id: string, cell: Cell, value: string) => void;
  onAdd: () => void;
  onDelete: (id: string) => void;
}

function CellInput({
  item,
  cell,
  numeric,
  disabled,
  onFocus,
  onCommit,
}: {
  item: LineItem;
  cell: Cell;
  numeric: boolean;
  disabled: boolean;
  onFocus: () => void;
  onCommit: (value: string) => void;
}) {
  const serverValue = (item[cell] as string | null) ?? "";
  const [draft, setDraft] = useState(serverValue);
  const [dirty, setDirty] = useState(false);
  // See FieldRow: Enter calls commit() then blur(), and blur re-enters commit()
  // before the `dirty` state has flushed. The ref closes that window.
  const pending = useRef(false);

  useEffect(() => {
    if (!dirty) setDraft(serverValue);
  }, [serverValue, dirty]);

  const commit = () => {
    if (!pending.current) return;
    pending.current = false;
    setDirty(false);
    if (draft === serverValue) return;
    onCommit(draft);
  };

  return (
    <input
      className={`li__input ${numeric ? "li__input--num" : ""}`}
      value={draft}
      disabled={disabled}
      spellCheck={false}
      autoComplete="off"
      aria-label={cell.replace("_", " ")}
      onChange={(event) => {
        setDraft(event.target.value);
        setDirty(true);
        pending.current = true;
      }}
      onFocus={onFocus}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          commit();
          (event.target as HTMLInputElement).blur();
        }
        if (event.key === "Escape") {
          setDraft(serverValue);
          setDirty(false);
          pending.current = false;
        }
      }}
    />
  );
}

export default function LineItemTable({
  items,
  disabled = false,
  activeId,
  onFocus,
  onCommit,
  onAdd,
  onDelete,
}: Props) {
  return (
    <div className="li">
      <div className="li__head">
        <span className="micro li__col-desc">Description</span>
        <span className="micro li__col-num">Qty</span>
        <span className="micro li__col-num">Unit price</span>
        <span className="micro li__col-num">Amount</span>
        <span className="li__col-action" />
      </div>

      {items.length === 0 ? (
        <p className="li__empty">No line items were found on this document.</p>
      ) : (
        items.map((item) => (
          <div
            key={item.id}
            className="li__row"
            data-active={item.id === activeId || undefined}
            data-violated={hasError(item.validation_errors) || undefined}
          >
            <MarginBar state={marginState(item)} />

            <div className="li__cells">
              <CellInput
                item={item}
                cell="description"
                numeric={false}
                disabled={disabled}
                onFocus={() => onFocus(item.id)}
                onCommit={(value) => onCommit(item.id, "description", value)}
              />
              <CellInput
                item={item}
                cell="quantity"
                numeric
                disabled={disabled}
                onFocus={() => onFocus(item.id)}
                onCommit={(value) => onCommit(item.id, "quantity", value)}
              />
              <CellInput
                item={item}
                cell="unit_price"
                numeric
                disabled={disabled}
                onFocus={() => onFocus(item.id)}
                onCommit={(value) => onCommit(item.id, "unit_price", value)}
              />
              <CellInput
                item={item}
                cell="amount"
                numeric
                disabled={disabled}
                onFocus={() => onFocus(item.id)}
                onCommit={(value) => onCommit(item.id, "amount", value)}
              />
              <button
                type="button"
                className="li__delete"
                disabled={disabled}
                aria-label={`Remove row ${item.row_index + 1}`}
                title="Remove this row"
                onClick={() => onDelete(item.id)}
              >
                ×
              </button>
            </div>

            {item.validation_errors[0] ? (
              <p className="li__message">{item.validation_errors[0].message}</p>
            ) : null}
          </div>
        ))
      )}

      {!disabled ? (
        <div className="li__add">
          <Button emphasis="quiet" onClick={onAdd}>
            Add a row
          </Button>
        </div>
      ) : null}
    </div>
  );
}
