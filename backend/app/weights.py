"""Atomic, content-verified cache for the free models used in demo mode."""
import hashlib
import os
import tempfile
from functools import cache
from threading import Lock
from pathlib import Path
from urllib.request import urlopen

CLIP_REPO = "Xenova/clip-vit-base-patch32"
CLIP_REV = "6b7c523703ae26e39be4b03774966f8571c7f523"
WHISPER_REPO = "Systran/faster-whisper-tiny.en"
WHISPER_REV = "0d3d19a32d3338f10357c0889762bd8d64bbdeba"
WHISPER_FILES = {
    "config.json": "14b1b421a90349bc551b881461426b561a874049cb9e4c4864f2ca384f6a7cc5",
    "model.bin": "1a5afae06a4db91c975c9a9d78be5cc110ee4ea022ad57d55492e4550e936b2a",
    "tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
}


@cache
def _file_lock(repo: str, revision: str, filename: str):
    return Lock()


def cached_file(repo: str, revision: str, filename: str, digest: str) -> Path:
    # First demo entry may request the same encoder from indexing and a foreground review.
    with _file_lock(repo, revision, filename):
        return _verified_file(repo, revision, filename, digest)


def _verified_file(repo: str, revision: str, filename: str, digest: str) -> Path:
    root = Path(os.getenv("HF_HOME") or (Path.home() / ".cache" / "huggingface"))
    path = root / "claimshield" / repo.split("/")[-1] / revision / filename
    if path.is_file():
        with path.open("rb") as current:
            if hashlib.file_digest(current, "sha256").hexdigest() == digest:
                return path
    if os.getenv("HF_HUB_OFFLINE", "").lower() in {"1", "true", "yes"}:
        raise FileNotFoundError("Verified model file missing from offline cache")
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{repo}/resolve/{revision}/{filename}?download=true"
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
        tmp = Path(target.name)
        try:
            check = hashlib.sha256()
            with urlopen(url, timeout=30) as source:
                while block := source.read(1 << 20):
                    check.update(block)
                    target.write(block)
            if check.hexdigest() != digest:
                raise ValueError("Model integrity check failed")
            target.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    return path


def clip_weights():
    return cached_file(CLIP_REPO, CLIP_REV, "onnx/vision_model_quantized.onnx",
                       "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299")


def whisper_weights():
    files = [cached_file(WHISPER_REPO, WHISPER_REV, name, digest) for name, digest in WHISPER_FILES.items()]
    return files[0].parent
