"""ElevenLabs speech transcription and summary narration."""
import os
import ssl
from pathlib import Path
from urllib.parse import quote

import httpx
import truststore

API_BASE = "https://api.elevenlabs.io"
MAX_TRANSCRIPT = 12000
MAX_SPEECH_TEXT = 6000


class ElevenLabsError(RuntimeError):
    pass


def _client(timeout: httpx.Timeout) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
    )


def _api_key() -> str:
    key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise ElevenLabsError("ELEVENLABS_API_KEY is not configured")
    return key


def _raise_failure(response: httpx.Response) -> None:
    raise ElevenLabsError(f"ElevenLabs request failed (HTTP {response.status_code})")


def transcribe_audio(path: Path, mime: str) -> str:
    headers = {"xi-api-key": _api_key()}
    try:
        with _client(httpx.Timeout(120, connect=15, write=120, pool=30)) as client:
            with path.open("rb") as source:
                response = client.post(
                    API_BASE + "/v1/speech-to-text",
                    headers=headers,
                    data={"model_id": "scribe_v1"},
                    files={"file": (path.name, source, mime)},
                )
        if not response.is_success:
            _raise_failure(response)
        result = response.json()
        transcript = result.get("text") if isinstance(result, dict) else None
        if not isinstance(transcript, str):
            raise ElevenLabsError("ElevenLabs returned an invalid transcript")
        return transcript.strip()[:MAX_TRANSCRIPT]
    except ElevenLabsError:
        raise
    except (httpx.HTTPError, OSError, ValueError, TypeError) as exc:
        raise ElevenLabsError(f"ElevenLabs transcription failed ({type(exc).__name__})") from exc


def synthesize_speech(text: str) -> bytes:
    api_key = _api_key()
    voice_id = os.getenv("ELEVENLABS_VOICE_ID", "").strip()
    if not voice_id:
        raise ElevenLabsError("ELEVENLABS_VOICE_ID is not configured")
    spoken_text = text.strip()
    if not spoken_text or len(spoken_text) > MAX_SPEECH_TEXT:
        raise ElevenLabsError("Speech text must contain between 1 and 6000 characters")

    url = f"{API_BASE}/v1/text-to-speech/{quote(voice_id, safe='')}"
    try:
        with _client(httpx.Timeout(120, connect=15, write=120, pool=30)) as client:
            response = client.post(
                url,
                headers={"xi-api-key": api_key, "Accept": "audio/mpeg"},
                params={"output_format": "mp3_44100_128"},
                json={"text": spoken_text, "model_id": "eleven_multilingual_v2"},
            )
        if not response.is_success:
            _raise_failure(response)
        if not response.content:
            raise ElevenLabsError("ElevenLabs returned an empty audio file")
        return response.content
    except ElevenLabsError:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise ElevenLabsError(f"ElevenLabs speech generation failed ({type(exc).__name__})") from exc
