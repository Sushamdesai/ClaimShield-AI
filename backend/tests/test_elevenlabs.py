import httpx
import pytest
import truststore

from app import elevenlabs, media


class FakeElevenLabs:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_transcribe_audio_uses_scribe_and_returns_text(tmp_path, monkeypatch):
    path = tmp_path / "statement.wav"
    path.write_bytes(b"synthetic audio")
    response = httpx.Response(
        200,
        json={"text": "The caller reported water damage."},
        request=httpx.Request("POST", "https://api.elevenlabs.io/v1/speech-to-text"),
    )
    client = FakeElevenLabs(response)
    client_options = {}
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key-not-real")
    monkeypatch.setattr(
        elevenlabs.httpx,
        "Client",
        lambda **kwargs: client_options.update(kwargs) or client,
    )

    transcript = elevenlabs.transcribe_audio(path, "audio/wav")

    assert transcript == "The caller reported water damage."
    url, options = client.calls[0]
    assert url.endswith("/v1/speech-to-text")
    assert options["headers"] == {"xi-api-key": "test-key-not-real"}
    assert options["data"] == {"model_id": "scribe_v1"}
    assert isinstance(client_options["verify"], truststore.SSLContext)


def test_synthesize_speech_uses_configured_voice_and_returns_mp3(monkeypatch):
    response = httpx.Response(
        200,
        content=b"synthetic mp3",
        headers={"content-type": "audio/mpeg"},
        request=httpx.Request("POST", "https://api.elevenlabs.io/v1/text-to-speech/voice-1"),
    )
    client = FakeElevenLabs(response)
    client_options = {}
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key-not-real")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "voice-1")
    monkeypatch.setattr(
        elevenlabs.httpx,
        "Client",
        lambda **kwargs: client_options.update(kwargs) or client,
    )

    result = elevenlabs.synthesize_speech("Summary for a synthetic claim.")

    assert result == b"synthetic mp3"
    url, options = client.calls[0]
    assert url.endswith("/v1/text-to-speech/voice-1")
    assert options["headers"]["xi-api-key"] == "test-key-not-real"
    assert options["params"] == {"output_format": "mp3_44100_128"}
    assert options["json"]["model_id"] == "eleven_multilingual_v2"
    assert isinstance(client_options["verify"], truststore.SSLContext)


def test_audio_uses_elevenlabs_when_configured_but_local_for_local_only(tmp_path, monkeypatch):
    path = tmp_path / "statement.wav"
    path.write_bytes(b"synthetic audio")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "configured-test-key")
    monkeypatch.setattr(
        elevenlabs,
        "transcribe_audio",
        lambda *_args: "External transcript",
    )
    monkeypatch.setattr(media, "transcribe", lambda _path: "Local transcript")
    evidence = {"id": "audio-1", "name": path.name, "path": str(path), "mime": "audio/wav"}

    external = media.inspect(evidence)
    local = media.inspect(evidence, local_only=True)

    assert external["text"] == "External transcript"
    assert external["method"] == "ElevenLabs Scribe (external)"
    assert local["text"] == "Local transcript"
    assert local["method"] == "Whisper local CPU"


def test_synthesize_requires_voice_id(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key-not-real")
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)

    with pytest.raises(elevenlabs.ElevenLabsError, match="VOICE_ID is not configured"):
        elevenlabs.synthesize_speech("Synthetic summary.")
