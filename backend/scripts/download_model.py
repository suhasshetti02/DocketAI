"""
Download and validate the pinned sentence-transformers/all-MiniLM-L6-v2 ONNX
assets from Hugging Face without PyTorch.

- Skips download if all required files already exist and pass validation
  (e.g., when tracked in the repository or cached locally).
- Never runs per-request; intended for Render/CI build time only.
"""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

REPO_ID = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
EXPECTED_ONNX_SHA256 = "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452"

# (repo_filename, local_filename)
REQUIRED_FILES: tuple[tuple[str, str], ...] = (
    ("onnx/model.onnx", "model.onnx"),
    ("tokenizer.json", "tokenizer.json"),
    ("tokenizer_config.json", "tokenizer_config.json"),
)


def _target_dir() -> Path:
    env_dir = os.getenv("DOCKET_LOCAL_MODEL_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path(__file__).resolve().parents[1] / "data" / "models" / "all-MiniLM-L6-v2"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_dir(target: Path) -> tuple[bool, str]:
    for _, local_name in REQUIRED_FILES:
        p = target / local_name
        if not p.is_file() or p.stat().st_size == 0:
            return False, f"Missing or empty: {p.name}"
    onnx_path = target / "model.onnx"
    actual = _sha256(onnx_path)
    if actual != EXPECTED_ONNX_SHA256:
        return False, f"SHA-256 mismatch on model.onnx (got {actual[:16]}...)"
    return True, "OK"


def _verify_runtime(target: Path) -> None:
    import onnxruntime as ort  # type: ignore
    from tokenizers import Tokenizer  # type: ignore

    Tokenizer.from_file(str(target / "tokenizer.json"))
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    ort.InferenceSession(str(target / "model.onnx"), sess_options=opts, providers=["CPUExecutionProvider"])


def main() -> int:
    target = _target_dir()
    target.mkdir(parents=True, exist_ok=True)
    ok, msg = _validate_dir(target)
    if ok:
        print(f"[download_model] Validated existing local ONNX assets in {target}")
        if "--skip-runtime-check" not in sys.argv:
            _verify_runtime(target)
            print("[download_model] ONNX Runtime CPU session check passed.")
        return 0

    if "--verify-only" in sys.argv:
        print(f"[download_model] Validation failed: {msg}", file=sys.stderr)
        return 1

    print(f"[download_model] {msg} — downloading pinned revision {REVISION[:12]} from {REPO_ID}...")
    try:
        import shutil
        from huggingface_hub import hf_hub_download  # type: ignore
    except ImportError as exc:
        print(f"[download_model] Missing huggingface_hub: {exc}", file=sys.stderr)
        return 1

    for repo_file, local_name in REQUIRED_FILES:
        downloaded = Path(
            hf_hub_download(
                repo_id=REPO_ID,
                filename=repo_file,
                revision=REVISION,
            )
        )
        dest = target / local_name
        shutil.copyfile(downloaded, dest)
        print(f"[download_model] Saved {local_name} ({dest.stat().st_size} bytes)")

    ok, msg = _validate_dir(target)
    if not ok:
        print(f"[download_model] Post-download validation failed: {msg}", file=sys.stderr)
        return 1

    if "--skip-runtime-check" not in sys.argv:
        _verify_runtime(target)
        print("[download_model] ONNX Runtime CPU session check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
