"""Extract actual evidence from verified, size-limited local uploads."""
import logging
import os
from io import BytesIO
from functools import lru_cache
from pathlib import Path

import av
from faster_whisper import WhisperModel
from PIL import Image, ImageOps, ImageStat
from pypdf import PdfReader

from app.providers import provider
from app.weights import whisper_weights

log = logging.getLogger(__name__)
MAX_PIXELS = 24_000_000
MAX_DURATION = 300
MAX_VIDEO_DURATION = 2 * 60 * 60
MAX_TEXT = 12000


def validate_video(path: Path):
    with av.open(str(path)) as source:
        if not source.streams.video:
            raise ValueError("No video track")
        stream = source.streams.video[0]
        if stream.width < 360 or stream.height < 360:
            raise ValueError("Video resolution must be at least 360x360 for TwelveLabs analysis")
        duration = (
            source.duration / av.time_base
            if source.duration
            else stream.duration * stream.time_base
            if stream.duration and stream.time_base
            else None
        )
        if duration is None or not 1 <= duration <= MAX_VIDEO_DURATION:
            raise ValueError("Video duration must be between one second and two hours")


def create_preview(path: Path, mime: str) -> bytes:
    if mime.startswith("image/"):
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
    elif mime.startswith("video/"):
        with av.open(str(path)) as source:
            if not source.streams.video:
                raise ValueError("No video track")
            frame = next(source.decode(video=0), None)
            if frame is None:
                raise ValueError("Video has no decodable frames")
            image = frame.to_image().convert("RGB")
    else:
        raise ValueError("Evidence type does not support a visual preview")
    image.thumbnail((480, 320), Image.Resampling.LANCZOS)
    output = BytesIO()
    image.save(output, format="JPEG", quality=76, optimize=True)
    return output.getvalue()


@lru_cache(maxsize=1)
def whisper_model():
    model = os.getenv("WHISPER_MODEL", "tiny.en")
    if model == "tiny.en":
        model = str(whisper_weights())
    return WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=2)


def transcribe(path: Path) -> str:
    with av.open(str(path)) as source:
        if not source.streams.audio:
            raise ValueError("No audio track")
        duration = (source.duration or 0) / av.time_base
        if duration > MAX_DURATION:
            raise ValueError("Audio exceeds five minutes")
        # Decode with a hard sample ceiling even for inputs with missing or false duration metadata.
        import numpy as np

        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        chunks = []
        samples = 0
        for frame in source.decode(audio=0):
            for mono in resampler.resample(frame):
                samples += mono.samples
                if samples > 16000 * MAX_DURATION:
                    raise ValueError("Audio exceeds five minutes")
                chunks.append(mono.to_ndarray().reshape(-1))
        for mono in resampler.resample(None):
            samples += mono.samples
            if samples > 16000 * MAX_DURATION:
                raise ValueError("Audio exceeds five minutes")
            chunks.append(mono.to_ndarray().reshape(-1))
        if not samples:
            return ""
        audio = np.concatenate(chunks).astype(np.float32) / 32768.0
    segments, _ = whisper_model().transcribe(audio, beam_size=3, vad_filter=True, condition_on_previous_text=False)
    return " ".join(segment.text.strip() for segment in segments).strip()[:MAX_TEXT]


def _document(path: Path, mime: str) -> tuple[str, bool]:
    if mime == "text/plain":
        with path.open(encoding="utf-8-sig") as source:
            text = source.read(MAX_TEXT + 1)
        return text[:MAX_TEXT], len(text) > MAX_TEXT
    reader = PdfReader(path)
    pages = reader.pages
    truncated = len(pages) > 12
    pieces = []
    used = 0
    for i, page in enumerate(pages[:12]):
        text = page.extract_text() or ""
        remaining = MAX_TEXT - used
        pieces.append(text[:remaining])
        used += len(pieces[-1]) + 1
        if used > MAX_TEXT:
            truncated |= len(text) > remaining or i + 1 < len(pages)
            break
    return "\n".join(pieces).strip(), truncated


def inspect(item: dict, *, local_only: bool = False, claim: dict | None = None) -> dict:
    mime = item["mime"]
    kind = (
        "video" if mime.startswith("video/")
        else "image" if mime.startswith("image/")
        else "audio" if mime.startswith("audio/")
        else "document"
    )
    out = {"id": str(item["id"]), "name": item["name"], "mime": mime, "kind": kind, "text": "",
           "observations": [], "severity": "undetermined", "confidence": 0.0, "ready": False, "method": "file inspection",
           "evidence": [f"{item['name']} [{item['id']}]"], "reasoning": "", "recommendation": "Request a readable source or manual inspection."}
    if kind == "video" and local_only:
        out["observations"] = [
            "External video analysis is disabled for this local-only claim; request manual review."
        ]
        out["reasoning"] = "Video analysis is disabled for this local-only claim."
        return out
    try:
        path = Path(item["path"])
        if kind == "video":
            from app.video_analysis import analyze_video

            result = analyze_video(
                str(path), item["name"], mime, claim or {}
            )
            out["method"] = "TwelveLabs Pegasus video analysis"
            out.update(
                text=result["summary"],
                severity="undetermined",
                confidence=0.6,
                ready=True,
                observations=result["observations"],
            )
        elif kind == "image":
            with Image.open(path) as source:
                if source.width * source.height > MAX_PIXELS or getattr(source, "n_frames", 1) != 1:
                    raise ValueError("Single still image required within pixel limit")
                image = ImageOps.exif_transpose(source).convert("RGB")
            thumb = ImageOps.grayscale(image)
            thumb.thumbnail((256, 256))
            contrast = ImageStat.Stat(thumb).stddev[0]
            out["observations"] = [f"Decoded {image.width} × {image.height} pixels; luminance contrast {contrast:.1f}/255."]
            if contrast < 4 or min(image.size) < 48:
                out["text"] = "Image has inadequate contrast or resolution for a damage assessment."
                out["reasoning"] = out["text"]
                return out
            model = provider("local" if local_only else None)
            out["method"] = model.name
            result = model.assess(image)
            out.update(text=result.summary, severity=result.severity, confidence=result.confidence, ready=True)
            out["observations"].extend(result.observations)
        elif kind == "audio":
            if os.getenv("ELEVENLABS_API_KEY", "").strip() and not local_only:
                from app.elevenlabs import transcribe_audio

                out["method"] = "ElevenLabs Scribe (external)"
                out["text"] = transcribe_audio(path, mime)
            else:
                out["method"] = "Whisper local CPU"
                out["text"] = transcribe(path)
            out["ready"] = bool(out["text"])
            out["confidence"] = 0.75 if out["ready"] else 0
            out["observations"] = ["Verify names, dates, and amounts against the original recording."] if out["ready"] else ["No intelligible speech was transcribed."]
        elif mime in {"application/pdf", "text/plain"}:
            out["method"] = "PDF text extraction" if mime == "application/pdf" else "UTF-8 decoding"
            out["text"], truncated = _document(path, mime)
            out["ready"] = bool(out["text"].strip())
            out["confidence"] = 0.95 if out["ready"] else 0
            out["observations"] = ["Document contains readable text."] if out["ready"] else ["No embedded text; request a readable copy."]
            if truncated:
                out["observations"].append("Partial extraction: reviewed up to 12 PDF pages and 12,000 characters. Inspect the original for additional content.")
        else:
            out["observations"] = ["Unsupported document format."]
    except Exception as exc:
        # Provider messages can include raw payloads, URLs and secrets. Persist only the failure category.
        category = type(exc).__name__
        log.warning("Evidence %s inspection failed (%s)", out["id"], category)
        out["observations"].append(f"Inspection unavailable ({category}); request manual review.")
    out["reasoning"] = f"{out['method']}. " + " ".join(out["observations"])
    if out["ready"]:
        out["recommendation"] = {
            "image": "Compare the proposed damage assessment with the original pixels.",
            "audio": "Verify material details against the recording.",
            "document": "Confirm the referenced facts against the original document.",
            "video": "Verify the reported observations against the original footage and incident timeline.",
        }[kind]
    return out
