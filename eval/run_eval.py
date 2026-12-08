#!/usr/bin/env python
"""Measure the pipeline against the evaluation corpus.

**Error catch rate is the headline number.** It answers the question the product
actually makes a claim about: when a value is wrong, does the system know? A
system with 91% field accuracy and a 97% error catch rate is far more valuable
than one with 95% accuracy that fails silently, because the first one's mistakes
land in front of a person and the second one's land in a ledger.

Two modes:

  ``--mode replay`` (default) drives the pipeline with the recorded responses in
  ``dataset/*.response.json``. Those recordings contain deliberate, realistic
  errors, so this mode measures the **detection layer** — grounding, validation,
  confidence — under exactly reproducible conditions, with no API key and no
  variance between runs. Field accuracy in this mode reflects the recordings,
  not a live model, and is reported as such.

  ``--mode live`` calls the configured provider for real. This is the mode whose
  field accuracy is a statement about a model. It costs money and its numbers
  move between runs.

Read the mode line at the top of the report before reading the numbers.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

DATASET = Path(__file__).parent / "dataset"
REPORTS = Path(__file__).parent / "reports"


# ── comparison ──────────────────────────────────────────────────────────────


def canonical(value: Any, data_type: str) -> str | None:
    """Reduce a value to the form two correct answers must share.

    Comparison happens after normalisation, so ``1.234,56`` and ``1,234.56``
    count as the same figure and ``14 Mar 2026`` matches ``2026-03-14``. Judging
    a transcription wrong because it kept the document's own punctuation would
    measure the wrong thing entirely.
    """
    from app.pipeline.normalize import (
        normalize_amount,
        normalize_currency,
        normalize_ws,
        parse_date,
    )

    if value is None or not str(value).strip():
        return None
    if data_type == "currency":
        amount = normalize_amount(value)
        return str(amount) if amount is not None else normalize_ws(value).casefold()
    if data_type == "date":
        parsed = parse_date(value)
        return parsed.value.isoformat() if parsed.value else normalize_ws(value).casefold()
    if data_type == "number":
        amount = normalize_amount(value)
        return str(amount) if amount is not None else normalize_ws(value).casefold()
    return normalize_ws(value).casefold()


def currency_equivalent(predicted: str | None, expected: str | None) -> bool:
    """``$`` and ``USD`` name the same currency."""
    from app.pipeline.normalize import normalize_currency

    return normalize_currency(predicted) == normalize_currency(expected)


# ── result records ──────────────────────────────────────────────────────────


@dataclass
class FieldOutcome:
    document: str
    name: str
    expected: str | None
    predicted: str | None
    correct: bool
    flagged: bool
    grounded: bool
    confidence: float


@dataclass
class DocumentOutcome:
    slug: str
    status: str
    latency_ms: float
    scanned: bool = False
    stage_timings: dict[str, float] = field(default_factory=dict)
    fields: list[FieldOutcome] = field(default_factory=list)
    line_item_tp: int = 0
    line_item_fp: int = 0
    line_item_fn: int = 0
    flagged_fields: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    failure_reason: str | None = None


# ── harness ─────────────────────────────────────────────────────────────────


def prepare_environment(mode: str, db_path: Path, storage_path: Path) -> None:
    import os

    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ["STORAGE_BACKEND"] = "local"
    os.environ["STORAGE_LOCAL_PATH"] = str(storage_path)
    os.environ["QUEUE_BACKEND"] = "inline"
    os.environ["APP_ENV"] = "test"
    if mode == "replay":
        os.environ["LLM_PROVIDER"] = "mock"


def build_schema(engine) -> None:
    from app.db.models import Base

    Base.metadata.create_all(engine)


def run_document(db, org_id: uuid.UUID, user_id: uuid.UUID, pdf: Path, mode: str) -> Any:
    from app.db.models import Document
    from app.db.models.enums import DocStatus, DocType
    from app.pipeline.orchestrator import process_document
    from app.services import storage

    content = pdf.read_bytes()
    document = Document(
        org_id=org_id,
        uploaded_by=user_id,
        original_filename=pdf.name,
        storage_path="",
        mime_type="application/pdf",
        file_hash=storage.sha256_bytes(content),
        file_size=len(content),
        status=DocStatus.uploaded,
        doc_type=DocType.unknown,
        flags=[],
    )
    db.add(document)
    db.flush()
    key = storage.document_key(org_id, document.id, pdf.name)
    storage.get_storage().write(key, content)
    document.storage_path = key
    db.commit()

    if mode == "replay":
        from app.services.llm import get_provider

        recorded = pdf.with_suffix("").with_suffix("")
        response_path = DATASET / f"{pdf.stem}.response.json"
        provider = get_provider()
        provider.set_default(response_path.read_text(encoding="utf-8"))
        provider.set_classification("invoice")

    return process_document(db, document.id)


def score_document(db, document, truth: dict[str, Any], elapsed_ms: float) -> DocumentOutcome:
    from app.db.models.enums import DocStatus
    from app.pipeline.schema import FIELD_ORDER, spec_for

    outcome = DocumentOutcome(
        slug=document.original_filename.replace(".pdf", ""),
        status=document.status.value,
        latency_ms=elapsed_ms,
        scanned=bool(truth.get("scanned")),
        stage_timings=document.stage_timings or {},
        failure_reason=document.failure_reason,
    )
    if document.status is DocStatus.failed:
        return outcome

    for extraction in document.extractions:
        usage = extraction.token_usage or {}
        for stage in ("classify", "extract"):
            stats = usage.get(stage) or {}
            outcome.input_tokens += int(stats.get("input_tokens", 0))
            outcome.output_tokens += int(stats.get("output_tokens", 0))
            outcome.cost_usd += float(stats.get("estimated_cost_usd", 0.0))

    expected_fields = truth["fields"]
    by_name = {row.field_name: row for row in document.fields}

    for name in FIELD_ORDER:
        row = by_name.get(name)
        if row is None:
            continue
        data_type = spec_for(name).data_type
        expected = canonical(expected_fields.get(name), data_type)
        predicted = canonical(row.effective_value, data_type)

        if name == "currency":
            correct = currency_equivalent(row.effective_value, expected_fields.get(name))
        else:
            correct = expected == predicted

        outcome.fields.append(
            FieldOutcome(
                document=outcome.slug,
                name=name,
                expected=expected,
                predicted=predicted,
                correct=correct,
                flagged=row.needs_review,
                grounded=row.grounded,
                confidence=float(row.confidence),
            )
        )

    outcome.flagged_fields = sum(1 for f in outcome.fields if f.flagged)

    # Line-item matching: a row counts as found when its description and amount
    # both match. Matching on description alone would score a row with the wrong
    # money on it as correct, which is the opposite of what matters here.
    expected_rows = [
        (canonical(r["description"], "string"), canonical(r["amount"], "currency"))
        for r in truth["line_items"]
    ]
    predicted_rows = [
        (canonical(r.description, "string"), canonical(str(r.amount) if r.amount else None, "currency"))
        for r in document.line_items
    ]
    remaining = list(expected_rows)
    for candidate in predicted_rows:
        if candidate in remaining:
            remaining.remove(candidate)
            outcome.line_item_tp += 1
        else:
            outcome.line_item_fp += 1
    outcome.line_item_fn = len(remaining)
    return outcome


# ── aggregation ─────────────────────────────────────────────────────────────


@dataclass
class Report:
    mode: str
    generated_at: str
    model: str
    prompt_version: str
    documents: list[DocumentOutcome]

    @property
    def processed(self) -> list[DocumentOutcome]:
        return [d for d in self.documents if d.status != "failed"]

    def metrics(self) -> dict[str, Any]:
        fields = [f for d in self.processed for f in d.fields]
        evaluated = [f for f in fields if not (f.expected is None and f.predicted is None)]
        correct = [f for f in evaluated if f.correct]
        wrong = [f for f in evaluated if not f.correct]

        # The headline. Of the values that are genuinely wrong, how many did the
        # system route to a human?
        caught = [f for f in wrong if f.flagged]
        # The cost of that vigilance: correct values needlessly flagged.
        false_flags = [f for f in correct if f.flagged]

        non_null = [f for f in fields if f.predicted is not None]
        grounded = [f for f in non_null if f.grounded]

        tp = sum(d.line_item_tp for d in self.processed)
        fp = sum(d.line_item_fp for d in self.processed)
        fn = sum(d.line_item_fn for d in self.processed)
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0

        auto_pass = [d for d in self.processed if d.flagged_fields == 0]
        latencies = [d.latency_ms for d in self.processed]

        stage_totals: dict[str, list[float]] = defaultdict(list)
        for document in self.processed:
            for stage, ms in (document.stage_timings or {}).items():
                stage_totals[stage].append(float(ms))

        per_field: dict[str, dict[str, Any]] = {}
        by_name: dict[str, list[FieldOutcome]] = defaultdict(list)
        for outcome in evaluated:
            by_name[outcome.name].append(outcome)
        for name, items in sorted(by_name.items()):
            hits = sum(1 for i in items if i.correct)
            per_field[name] = {
                "n": len(items),
                "accuracy": round(hits / len(items), 4),
                "flagged": sum(1 for i in items if i.flagged),
            }

        # Split digital from scanned. Grounding depends on a text layer, and a
        # scan without OCR available has none — so every value on it is
        # correctly unverifiable and correctly flagged. Blending the two into
        # one false-flag number hides which of the two is being measured.
        def slice_for(scanned: bool) -> dict[str, Any]:
            subset = [d for d in self.processed if d.scanned is scanned]
            subset_fields = [f for d in subset for f in d.fields]
            evaluated_ = [
                f for f in subset_fields if not (f.expected is None and f.predicted is None)
            ]
            correct_ = [f for f in evaluated_ if f.correct]
            wrong_ = [f for f in evaluated_ if not f.correct]
            non_null_ = [f for f in subset_fields if f.predicted is not None]
            return {
                "documents": len(subset),
                "field_accuracy": round(len(correct_) / len(evaluated_), 4) if evaluated_ else 0.0,
                "error_catch_rate": round(
                    sum(1 for f in wrong_ if f.flagged) / len(wrong_), 4
                )
                if wrong_
                else 1.0,
                "false_flag_rate": round(
                    sum(1 for f in correct_ if f.flagged) / len(correct_), 4
                )
                if correct_
                else 0.0,
                "grounding_rate": round(
                    sum(1 for f in non_null_ if f.grounded) / len(non_null_), 4
                )
                if non_null_
                else 0.0,
                "auto_pass_rate": round(
                    sum(1 for d in subset if d.flagged_fields == 0) / len(subset), 4
                )
                if subset
                else 0.0,
            }

        return {
            "documents": len(self.documents),
            "processed": len(self.processed),
            "digital": slice_for(False),
            "scanned": slice_for(True),
            "failed": len(self.documents) - len(self.processed),
            "field_accuracy": round(len(correct) / len(evaluated), 4) if evaluated else 0.0,
            "fields_evaluated": len(evaluated),
            "fields_wrong": len(wrong),
            "error_catch_rate": round(len(caught) / len(wrong), 4) if wrong else 1.0,
            "errors_caught": len(caught),
            "errors_missed": len(wrong) - len(caught),
            "false_flag_rate": round(len(false_flags) / len(correct), 4) if correct else 0.0,
            "false_flags": len(false_flags),
            "auto_pass_rate": round(len(auto_pass) / len(self.processed), 4)
            if self.processed
            else 0.0,
            "grounding_rate": round(len(grounded) / len(non_null), 4) if non_null else 0.0,
            "line_item_precision": round(precision, 4),
            "line_item_recall": round(recall, 4),
            "line_item_f1": round(f1, 4),
            "line_items_expected": tp + fn,
            "mean_latency_ms": round(statistics.fmean(latencies), 1) if latencies else 0.0,
            "median_latency_ms": round(statistics.median(latencies), 1) if latencies else 0.0,
            "stage_latency_ms": {
                stage: round(statistics.fmean(values), 1)
                for stage, values in sorted(stage_totals.items())
            },
            "total_input_tokens": sum(d.input_tokens for d in self.processed),
            "total_output_tokens": sum(d.output_tokens for d in self.processed),
            "cost_per_document_usd": round(
                sum(d.cost_usd for d in self.processed) / len(self.processed), 5
            )
            if self.processed
            else 0.0,
            "per_field": per_field,
            "missed_errors": [
                {"document": f.document, "field": f.name, "expected": f.expected,
                 "predicted": f.predicted, "confidence": f.confidence}
                for f in wrong
                if not f.flagged
            ],
        }


def render_markdown(report: Report, metrics: dict[str, Any]) -> str:
    mode_note = {
        "replay": (
            "**Mode: replay.** The pipeline ran against recorded model responses in "
            "`eval/dataset/*.response.json`, which contain deliberately injected, "
            "realistic extraction errors. These numbers measure the **detection "
            "layer** — grounding, validation and confidence — not a live model's "
            "transcription accuracy. Field accuracy here is a property of the "
            "recordings; error catch rate is a property of this system."
        ),
        "live": (
            "**Mode: live.** The pipeline called the configured model for real. "
            "Every number below, field accuracy included, describes that model on "
            "this corpus."
        ),
    }[report.mode]

    lines = [
        "# Attest — evaluation report",
        "",
        f"Generated {report.generated_at} · model `{report.model}` · "
        f"prompt `{report.prompt_version}`",
        "",
        mode_note,
        "",
        "## Headline",
        "",
        "| Metric | Value | What it means |",
        "|---|---:|---|",
        f"| **Error catch rate** | **{metrics['error_catch_rate']:.1%}** | "
        f"Of {metrics['fields_wrong']} genuinely wrong values, "
        f"{metrics['errors_caught']} were flagged for review. |",
        f"| False flag rate | {metrics['false_flag_rate']:.1%} | "
        f"{metrics['false_flags']} correct values were flagged unnecessarily. |",
        f"| Field accuracy | {metrics['field_accuracy']:.1%} | "
        f"Exact match after normalisation, over {metrics['fields_evaluated']} fields. |",
        f"| Grounding rate | {metrics['grounding_rate']:.1%} | "
        "Non-null values located in the document's text layer. |",
        f"| Auto-pass rate | {metrics['auto_pass_rate']:.1%} | "
        "Documents where nothing needed a human. |",
        f"| Line-item F1 | {metrics['line_item_f1']:.3f} | "
        f"P {metrics['line_item_precision']:.3f} · R {metrics['line_item_recall']:.3f} "
        f"over {metrics['line_items_expected']} rows. |",
        "",
        "## Digital PDFs vs scans",
        "",
        "Grounding needs a text layer. A digital PDF has one; a scan only has "
        "whatever OCR recovers, and where OCR is unavailable a scan has none at "
        "all — so every value on it is correctly unverifiable, and correctly "
        "flagged. Reporting one blended false-flag number would hide that.",
        "",
        "| | Documents | Field accuracy | Error catch | False flag | Grounding | Auto-pass |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| Digital | {metrics['digital']['documents']} | "
        f"{metrics['digital']['field_accuracy']:.1%} | "
        f"{metrics['digital']['error_catch_rate']:.1%} | "
        f"{metrics['digital']['false_flag_rate']:.1%} | "
        f"{metrics['digital']['grounding_rate']:.1%} | "
        f"{metrics['digital']['auto_pass_rate']:.1%} |",
        f"| Scanned | {metrics['scanned']['documents']} | "
        f"{metrics['scanned']['field_accuracy']:.1%} | "
        f"{metrics['scanned']['error_catch_rate']:.1%} | "
        f"{metrics['scanned']['false_flag_rate']:.1%} | "
        f"{metrics['scanned']['grounding_rate']:.1%} | "
        f"{metrics['scanned']['auto_pass_rate']:.1%} |",
        "",
        "## Throughput and cost",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Documents | {metrics['documents']} ({metrics['failed']} failed) |",
        f"| Mean latency | {metrics['mean_latency_ms']:.0f} ms |",
        f"| Median latency | {metrics['median_latency_ms']:.0f} ms |",
        f"| Input tokens | {metrics['total_input_tokens']:,} |",
        f"| Output tokens | {metrics['total_output_tokens']:,} |",
        f"| Cost per document | ${metrics['cost_per_document_usd']:.5f} |",
        "",
        "### Latency by stage",
        "",
        "| Stage | Mean (ms) |",
        "|---|---:|",
    ]
    for stage, ms in metrics["stage_latency_ms"].items():
        lines.append(f"| {stage} | {ms:.0f} |")

    lines += ["", "## Accuracy by field", "", "| Field | n | Accuracy | Flagged |", "|---|---:|---:|---:|"]
    for name, stats in metrics["per_field"].items():
        lines.append(
            f"| `{name}` | {stats['n']} | {stats['accuracy']:.1%} | {stats['flagged']} |"
        )

    lines += ["", "## Per document", "", "| Document | Status | Flagged | Latency (ms) |", "|---|---|---:|---:|"]
    for document in report.documents:
        lines.append(
            f"| `{document.slug}` | {document.status} | {document.flagged_fields} | "
            f"{document.latency_ms:.0f} |"
        )

    if metrics["missed_errors"]:
        lines += [
            "",
            "## Errors that were not caught",
            "",
            "The failures that matter. Each is a wrong value the system did not "
            "route to a human.",
            "",
            "| Document | Field | Expected | Got | Confidence |",
            "|---|---|---|---|---:|",
        ]
        for miss in metrics["missed_errors"]:
            lines.append(
                f"| `{miss['document']}` | `{miss['field']}` | {miss['expected']} | "
                f"{miss['predicted']} | {miss['confidence']:.2f} |"
            )
    else:
        lines += [
            "",
            "## Errors that were not caught",
            "",
            "None. Every wrong value in this run was flagged for review.",
        ]

    return "\n".join(lines) + "\n"


# ── entry point ─────────────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Attest evaluation harness.")
    parser.add_argument("--mode", choices=["replay", "live"], default="replay")
    parser.add_argument("--limit", type=int, default=0, help="Only the first N documents.")
    parser.add_argument("--out", type=Path, default=REPORTS)
    args = parser.parse_args()

    manifest_path = DATASET / "manifest.json"
    if not manifest_path.is_file():
        print("No dataset found. Run: python eval/generate_dataset.py", file=sys.stderr)
        return 1

    import tempfile

    workdir = Path(tempfile.mkdtemp(prefix="attest-eval-"))
    prepare_environment(args.mode, workdir / "eval.db", workdir / "storage")

    from app.config import reload_settings

    settings = reload_settings()

    from app.db.session import SessionLocal, engine
    from app.db.models import Organization, Role, User
    from app.pipeline.extract import prompt_version
    from app.services.storage import reset_storage

    reset_storage()
    build_schema(engine)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if args.limit:
        manifest = manifest[: args.limit]

    outcomes: list[DocumentOutcome] = []
    with SessionLocal() as db:
        org = Organization(name="Eval Org")
        db.add(org)
        db.flush()
        user = User(
            org_id=org.id,
            email="eval@attest.local",
            password_hash="x",
            role=Role.admin,
            is_active=True,
        )
        db.add(user)
        db.commit()

        print(f"Running {len(manifest)} documents in {args.mode} mode…\n")
        for entry in manifest:
            pdf = DATASET / entry["pdf"]
            truth = json.loads(
                (DATASET / f"{entry['slug']}.truth.json").read_text(encoding="utf-8")
            )
            started = time.perf_counter()
            document = run_document(db, org.id, user.id, pdf, args.mode)
            elapsed = (time.perf_counter() - started) * 1000
            db.refresh(document)

            outcome = score_document(db, document, truth, elapsed)
            outcomes.append(outcome)

            correct = sum(1 for f in outcome.fields if f.correct)
            total = len(outcome.fields)
            mark = "ok  " if outcome.status != "failed" else "FAIL"
            print(
                f"  {mark} {entry['slug']:26} {correct:2}/{total:2} fields  "
                f"{outcome.flagged_fields:2} flagged  {elapsed:6.0f} ms"
                + (f"  — {outcome.failure_reason}" if outcome.failure_reason else "")
            )

    report = Report(
        mode=args.mode,
        generated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        model="recorded responses" if args.mode == "replay" else settings.LLM_EXTRACTION_MODEL,
        prompt_version=prompt_version(),
        documents=outcomes,
    )
    metrics = report.metrics()

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "latest.json").write_text(
        json.dumps({"mode": args.mode, "generated_at": report.generated_at,
                    "model": report.model, "metrics": metrics}, indent=2),
        encoding="utf-8",
    )
    markdown = render_markdown(report, metrics)
    (args.out / "latest.md").write_text(markdown, encoding="utf-8")

    print(f"\n{'─' * 62}")
    print(f"  Error catch rate   {metrics['error_catch_rate']:>8.1%}   ← headline")
    print(f"  False flag rate    {metrics['false_flag_rate']:>8.1%}")
    print(f"  Field accuracy     {metrics['field_accuracy']:>8.1%}")
    print(f"  Grounding rate     {metrics['grounding_rate']:>8.1%}")
    print(f"  Auto-pass rate     {metrics['auto_pass_rate']:>8.1%}")
    print(f"  Line-item F1       {metrics['line_item_f1']:>8.3f}")
    print(f"  Mean latency       {metrics['mean_latency_ms']:>7.0f}ms")
    print(f"{'─' * 62}")
    print(f"\nReport written to {args.out / 'latest.md'}")

    if metrics["missed_errors"]:
        print(f"\n{len(metrics['missed_errors'])} wrong values were NOT flagged:")
        for miss in metrics["missed_errors"]:
            print(f"  {miss['document']}.{miss['field']}: "
                  f"expected {miss['expected']!r}, got {miss['predicted']!r} "
                  f"(confidence {miss['confidence']:.2f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
