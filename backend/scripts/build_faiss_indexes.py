"""
CLI to build per-jurisdiction FAISS vector indexes and metadata sidecars.

Usage:
    python -m scripts.build_faiss_indexes --all [--backend gemini|local]
    python -m scripts.build_faiss_indexes --jurisdiction india [--backend gemini|local]
"""
import argparse
import json
import sys
from pathlib import Path

from app.config import FAISS_DIR, JURISDICTIONS, STATUTES_DIR
from app.graph.build_static_graph import load_statute_text
from app.llm.gemini_client import is_gemini_enabled
from app.retrieval.faiss_index import build_index_for_jurisdiction


def build_one(jurisdiction: str, backend: str | None = None) -> None:
    jur_dir = STATUTES_DIR / jurisdiction
    if not jur_dir.exists() or not any(jur_dir.glob("*.json")):
        print(f"Skipping {jurisdiction}: no statute JSON files present.", file=sys.stderr)
        return

    sections = load_statute_text(jurisdiction)
    index_path = build_index_for_jurisdiction(jurisdiction, sections, backend=backend)
    meta_path = FAISS_DIR / f"{jurisdiction}.metadata.json"
    idx_meta_path = FAISS_DIR / f"{jurisdiction}.index_meta.json"

    idx_size = index_path.stat().st_size if index_path.exists() else 0
    meta_count = len(json.loads(meta_path.read_text(encoding="utf-8"))) if meta_path.exists() else 0
    vec_count = 0
    model_name = "none"
    if idx_meta_path.exists():
        info = json.loads(idx_meta_path.read_text(encoding="utf-8"))
        vec_count = info.get("vector_count", 0)
        model_name = info.get("embedding_model", "none")

    print(
        f"{jurisdiction}: metadata={meta_count} vectors={vec_count} "
        f"model={model_name} index_bytes={idx_size}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--jurisdiction", choices=JURISDICTIONS)
    group.add_argument("--all", action="store_true")
    parser.add_argument("--backend", choices=["gemini", "local"], default=None)
    args = parser.parse_args()

    if args.backend == "gemini" and not is_gemini_enabled():
        print(
            "GEMINI_API_KEY is not set in backend/.env or environment. "
            "Configure a valid API key before running with --backend gemini.",
            file=sys.stderr,
        )
        sys.exit(1)

    targets = JURISDICTIONS if args.all else [args.jurisdiction]
    for jur in targets:
        build_one(jur, backend=args.backend)


if __name__ == "__main__":
    main()
