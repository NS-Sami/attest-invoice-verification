/**
 * One field in the review pane.
 *
 * Local state holds what the reviewer is typing; the server holds the truth.
 * Edits commit on blur and on Enter, never on every keystroke — a PATCH per
 * character would be both wasteful and, because each one revalidates the whole
 * document, visibly janky.
 *
 * There is no confidence percentage on the row. The margin bar already says the
 * field is queried and the message already says why; a reviewer does not need
 * arithmetic about arithmetic. The exact score is in the `title` tooltip.
 */

import { useEffect, useRef, useState } from "react";

import { MarginBar, ValidationMessage } from "../primitives";
import { hasError, marginState } from "../../lib/format";
import type { Field } from "../../lib/types";
import "./field-row.css";

interface Props {
  field: Field;
  active: boolean;
  disabled?: boolean;
  saving?: boolean;
  onFocus: (fieldId: string) => void;
  onCommit: (fieldId: string, value: string) => void;
  registerRef?: (fieldId: string, element: HTMLInputElement | null) => void;
}

export default function FieldRow({
  field,
  active,
  disabled = false,
  saving = false,
  onFocus,
  onCommit,
  registerRef,
}: Props) {
  const [draft, setDraft] = useState(field.value ?? "");
  const [dirty, setDirty] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  // `dirty` is React state, so it is not updated synchronously. Pressing Enter
  // calls commit() and then blur(), and blur fires commit() again before the
  // state has flushed — two PATCHes for one edit, the second rejected as a
  // no-op. A ref settles immediately and closes that window.
  const pending = useRef(false);

  // Adopt the server's value unless the reviewer is mid-edit — otherwise a
  // revalidation triggered by another field would overwrite what they are
  // currently typing.
  useEffect(() => {
    if (!dirty) setDraft(field.value ?? "");
  }, [field.value, dirty]);

  useEffect(() => {
    registerRef?.(field.id, inputRef.current);
    return () => registerRef?.(field.id, null);
  }, [field.id, registerRef]);

  const state = marginState(field);
  const message = field.validation_errors[0]?.message ?? null;
  const isNumeric = field.data_type === "currency" || field.data_type === "number";

  const commit = () => {
    if (!pending.current) return;
    pending.current = false;
    setDirty(false);
    if ((draft.trim() || null) === (field.value ?? null)) return;
    onCommit(field.id, draft);
  };

  const tooltip = [
    `Confidence ${field.confidence.toFixed(2)}`,
    ...field.confidence_reasons,
    field.source_snippet ? `Read from: “${field.source_snippet}”` : null,
  ]
    .filter(Boolean)
    .join("\n");

  return (
    <div
      className="field-row"
      data-active={active || undefined}
      data-queried={field.needs_review || undefined}
      data-violated={hasError(field.validation_errors) || undefined}
    >
      <MarginBar state={state} />

      <div className="field-row__body">
        <label className="field-row__label micro" htmlFor={`field-${field.id}`} title={tooltip}>
          {field.label}
          {field.was_corrected ? <span className="field-row__mark"> ·</span> : null}
        </label>

        <input
          id={`field-${field.id}`}
          ref={inputRef}
          className={`field-row__input ${isNumeric ? "field-row__input--num" : ""}`}
          value={draft}
          disabled={disabled}
          placeholder={field.needs_review ? "Not found" : ""}
          data-field-id={field.id}
          data-queried={field.needs_review || undefined}
          spellCheck={false}
          autoComplete="off"
          title={tooltip}
          onChange={(event) => {
            setDraft(event.target.value);
            setDirty(true);
            pending.current = true;
          }}
          onFocus={() => onFocus(field.id)}
          onBlur={commit}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              commit();
              inputRef.current?.blur();
            }
            if (event.key === "Escape") {
              setDraft(field.value ?? "");
              setDirty(false);
              pending.current = false;
            }
          }}
        />

        {saving ? <span className="field-row__saving micro">Saving</span> : null}
      </div>

      <ValidationMessage message={message} />
    </div>
  );
}
