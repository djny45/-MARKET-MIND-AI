"""Export educational quant research outputs as JSON, CSV or PDF.

No third-party PDF library is required. Reports always include dataset and
provider, observation period, retrieval timestamp, model/version, parameters,
results/diagnostics, assumptions/limitations and data classification.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any

from .foundation import QuantResearchError

MODEL_VERSION = "quant-research-2.0.0"


def _metadata(result: dict[str, Any], dataset: dict[str, Any] | None) -> dict[str, Any]:
    ds = dataset or {}
    prov = ds.get("provenance") or {}
    period = ds.get("observation_period") or {}
    return {
        "report_generated_at": datetime.now(timezone.utc).isoformat(),
        "model": result.get("method") or result.get("model") or "quant_research_workflow",
        "model_version": MODEL_VERSION,
        "dataset": ds.get("symbol") or result.get("objective") or "caller_supplied",
        "provider": prov.get("provider_source") or ds.get("source") or "caller_supplied",
        "observation_period": {"start": period.get("start"), "end": period.get("end")},
        "retrieval_timestamp": ds.get("retrieval_timestamp") or result.get("generated_at"),
        "data_classification": ds.get("data_classification") or result.get("data_status") or "CALLER_SUPPLIED",
        "boundary": result.get("boundary") or "educational_research_only_no_broker_no_order_execution",
        "parameters": result.get("inputs") or {},
        "results": result,
        "assumptions_and_limitations": result.get("assumptions_and_uncertainty")
            or result.get("limitations") or result.get("model_assumptions") or [],
    }


def _flatten(value: Any, prefix: str = "", out: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
    out = out if out is not None else []
    if isinstance(value, dict):
        for key, child in value.items():
            _flatten(child, f"{prefix}.{key}" if prefix else str(key), out)
    elif isinstance(value, list):
        if len(value) <= 20 and all(not isinstance(v, (dict, list)) for v in value):
            out.append((prefix, json.dumps(value, sort_keys=True, default=str)))
        else:
            out.append((prefix, f"[{len(value)} items]"))
    elif value is not None:
        out.append((prefix, str(value)))
    return out


def _pdf_bytes(lines: list[str]) -> bytes:
    """Minimal single-font PDF writer (Helvetica, 95 chars/line)."""
    wrapped: list[str] = []
    for line in lines:
        clean = line.encode("latin-1", "replace").decode("latin-1")
        while len(clean) > 95:
            wrapped.append(clean[:95])
            clean = "  " + clean[95:]
        wrapped.append(clean)
    per_page = 48
    pages = [wrapped[i:i + per_page] for i in range(0, max(1, len(wrapped)), per_page)]

    def escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objects: list[bytes] = []
    # 1 Catalog, 2 Pages; 3 Font; then page + content pairs.
    page_ids = [4 + 2 * i for i in range(len(pages))]
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("latin-1"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, page_lines in enumerate(pages):
        pid = page_ids[i]
        stream_lines = ["BT", "/F1 9 Tf", "36 780 Td", "12 TL"]
        for line in page_lines:
            stream_lines.append(f"({escape(line)}) Tj")
            stream_lines.append("T*")
        stream_lines.append("ET")
        stream = ("\n".join(stream_lines) + "\n").encode("latin-1")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {pid + 1} 0 R >>".encode("latin-1")
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"endstream")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode("latin-1") + obj + b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def build_research_report(
    result: dict[str, Any],
    *,
    dataset: dict[str, Any] | None = None,
    fmt: str = "json",
) -> tuple[bytes, str, str]:
    fmt = fmt.lower()
    if fmt not in {"json", "csv", "pdf"}:
        raise QuantResearchError("format must be json, csv or pdf")
    meta = _metadata(result, dataset)
    model_slug = str(meta["model"]).replace("/", "_")
    if fmt == "json":
        payload = json.dumps(meta, indent=2, sort_keys=True, default=str).encode("utf-8")
        return payload, "application/json", f"quant-research-{model_slug}.json"
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["section", "key", "value"])
        for section in ("dataset", "provider", "observation_period", "retrieval_timestamp", "model", "model_version", "data_classification", "boundary"):
            writer.writerow(["metadata", section, json.dumps(meta[section], default=str)])
        for key, value in _flatten(meta["parameters"], "parameters"):
            writer.writerow(["parameters", key, value])
        for key, value in _flatten(meta["results"], "results"):
            writer.writerow(["results", key, value])
        for index, item in enumerate(meta["assumptions_and_limitations"]):
            writer.writerow(["assumptions_and_limitations", str(index), str(item)])
        return buffer.getvalue().encode("utf-8"), "text/csv; charset=utf-8", f"quant-research-{model_slug}.csv"
    lines = [
        "MARKET MIND AI - QUANTITATIVE RESEARCH REPORT",
        f"Model: {meta['model']} (version {meta['model_version']})",
        f"Dataset: {meta['dataset']}",
        f"Provider: {meta['provider']}",
        f"Observation period: {meta['observation_period']['start']} to {meta['observation_period']['end']}",
        f"Retrieval timestamp: {meta['retrieval_timestamp']}",
        f"Data classification: {meta['data_classification']}",
        f"Boundary: {meta['boundary']}",
        "",
        "PARAMETERS",
    ]
    for key, value in _flatten(meta["parameters"]):
        lines.append(f"{key}: {value}")
    lines.extend(["", "RESULTS & DIAGNOSTICS"])
    for key, value in _flatten(meta["results"]):
        lines.append(f"{key}: {value[:300]}")
    lines.extend(["", "ASSUMPTIONS & LIMITATIONS"])
    for item in meta["assumptions_and_limitations"]:
        lines.append(f"- {item}")
    return _pdf_bytes(lines), "application/pdf", f"quant-research-{model_slug}.pdf"
