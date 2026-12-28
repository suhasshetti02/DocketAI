"""Validate all required deployment assets (FAISS indexes, graphs, statutes, checklists, clause banks)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
EXPECTED_COUNTS = {"india": 1313, "uk": 1233}
EXPECTED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EXPECTED_DIM = 384


def main() -> int:
    import faiss  # type: ignore

    errors: list[str] = []
    for region, expected_n in EXPECTED_COUNTS.items():
        idx_path = DATA_DIR / "faiss_indexes" / f"{region}.index"
        meta_path = DATA_DIR / "faiss_indexes" / f"{region}.index_meta.json"
        rows_path = DATA_DIR / "faiss_indexes" / f"{region}.metadata.json"
        for p in (idx_path, meta_path, rows_path):
            if not p.is_file():
                errors.append(f"Missing {p}")
        if errors:
            continue

        index = faiss.read_index(str(idx_path))
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        rows = json.loads(rows_path.read_text(encoding="utf-8"))

        if index.ntotal != expected_n or len(rows) != expected_n:
            errors.append(f"{region}: expected {expected_n} vectors/rows, got index={index.ntotal}, rows={len(rows)}")
        if index.d != EXPECTED_DIM or meta.get("dimensions") != EXPECTED_DIM:
            errors.append(f"{region}: expected dim {EXPECTED_DIM}, got index.d={index.d}, meta={meta.get('dimensions')}")
        if meta.get("embedding_model") != EXPECTED_MODEL:
            errors.append(f"{region}: model mismatch {meta.get('embedding_model')!r}")
        if not all(str(r.get("jurisdiction", "")).lower() == region for r in rows):
            errors.append(f"{region}: cross-jurisdiction row found in metadata")
        if not all(isinstance(r.get("node_id") or r.get("id"), str) for r in rows):
            errors.append(f"{region}: missing node_id in metadata row")

        # Verify graph, statutes, checklists, clause banks
        required_files = [
            DATA_DIR / "graphs" / f"{region}.graph.json",
            DATA_DIR / "checklists" / f"{region}__nda_service.json",
            DATA_DIR / "checklists" / f"{region}__rental_tenancy.json",
            DATA_DIR / "clause_bank" / f"{region}__nda_service.json",
            DATA_DIR / "clause_bank" / f"{region}__rental_tenancy.json",
        ]
        for rf in required_files:
            if not rf.is_file():
                errors.append(f"Missing {rf}")
        stat_dir = DATA_DIR / "statutes" / region
        if not stat_dir.is_dir() or not any(stat_dir.glob("*.json")):
            errors.append(f"Missing statute JSON files in {stat_dir}")

        print(f"[validate_assets] {region.upper()}: ntotal={index.ntotal}, d={index.d}, model={meta.get('embedding_model')}")

    if errors:
        for e in errors:
            print(f"[validate_assets] ERROR: {e}", file=sys.stderr)
        return 1
    print("[validate_assets] All deployment assets validated successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
