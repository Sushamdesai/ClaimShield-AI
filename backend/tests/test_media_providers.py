import hashlib
import io
import json
import wave
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from PIL import Image
from pypdf import PdfWriter

from app import media, providers, vision, weights


def image_file(path):
    values = np.tile(np.arange(128, dtype=np.uint8), (128, 1))
    Image.fromarray(values).save(path)
    return {"id": "I", "name": path.name, "mime": "image/png", "path": str(path)}


def test_remote_adapters_and_selection(monkeypatch):
    record = []
    assessment = {"summary": "Visible dent on door", "observations": ["Crease near handle"],
                  "severity": "minor", "confidence": 0.78}
    def post(url, **kwargs):
        record.append((url, kwargs))
        body = {"candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}, {"text": json.dumps(assessment)}]}}]}
        if url.endswith("chat"):
            body = {"message": {"content": json.dumps(assessment)}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "unit-test")
    img = Image.new("RGB", (1300, 80))
    assert providers.provider().assess(img).summary == assessment["summary"]
    assert record[0][1]["headers"] == {"x-goog-api-key": "unit-test"}
    assert record[0][1]["json"]["contents"][0]["parts"][1]["inlineData"]["mimeType"] == "image/jpeg"
    monkeypatch.setenv("AI_PROVIDER", "ollama")
    assert providers.provider().assess(img).severity == "minor"
    assert record[1][1]["json"]["messages"][0]["images"][0]
    assert isinstance(providers.provider("local"), providers.LocalProvider)
    with pytest.raises(ValueError, match="Unsupported"):
        providers.provider("unknown")
    monkeypatch.setenv("GEMINI_MODEL", "../bad")
    with pytest.raises(ValueError, match="model"):
        providers.GeminiProvider().assess(img)


def test_ai_passport_adapter_uses_openai_compatible_bearer_api(monkeypatch):
    record = []
    assessment = {"summary": "Visible dent on door", "observations": ["Crease near handle"],
                  "severity": "minor", "confidence": 0.78}

    def post(url, **kwargs):
        record.append((url, kwargs))
        result = {"highlights": ["S1.1"]} if "Select one to three source sentences" in kwargs["json"]["messages"][0]["content"] else assessment
        body = {"choices": [{"message": {"content": "```json\n" + json.dumps(result) + "\n```"}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setenv("AI_PROVIDER", "ai_passport")
    monkeypatch.setenv("AI_PASSPORT_API_KEY", "unit-test")
    monkeypatch.setenv("AI_PASSPORT_MODEL", "studio/vision-model")
    image = Image.new("RGB", (32, 24))

    result = providers.provider().assess(image)

    assert result.summary == assessment["summary"]
    url, request = record[0]
    assert url == "https://openai.generative.engine.capgemini.com/v1/chat/completions"
    assert request["headers"] == {"Authorization": "Bearer unit-test"}
    assert request["json"]["model"] == "studio/vision-model"
    assert request["json"]["response_format"] == {"type": "json_object"}
    image_part = request["json"]["messages"][0]["content"][1]
    assert image_part["type"] == "image_url"
    assert image_part["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert providers.provider().handoff({"S1": "Confirm the vehicle tow with the repair shop."}) == [
        "[S1] “Confirm the vehicle tow with the repair shop.”"
    ]


def test_ai_passport_requires_credentials_and_model(monkeypatch):
    monkeypatch.delenv("AI_PASSPORT_API_KEY", raising=False)
    monkeypatch.delenv("AI_PASSPORT_MODEL", raising=False)
    with pytest.raises(ValueError, match="AI_PASSPORT_API_KEY"):
        providers.AIPassportProvider().handoff({"S1": "A source passage."})

    monkeypatch.setenv("AI_PASSPORT_API_KEY", "unit-test")
    with pytest.raises(ValueError, match="AI_PASSPORT_MODEL"):
        providers.AIPassportProvider().handoff({"S1": "A source passage."})


def test_agent_narration_batches_all_agents_into_one_generation(monkeypatch):
    from app import workflow

    model = providers.AIPassportProvider()
    agents = [
        {"name": name, "evidence": ["Claim CS-X"], "reasoning": "Rule-based finding.",
         "confidence": 0.8, "recommendation": "Review the evidence."}
        for name in workflow.ORDER
    ]
    calls = []

    def generate(prompt, schema, image=None):
        calls.append((prompt, schema, image))
        return {
            "agents": [{"name": name, "reasoning": f"Grounded explanation for {name}."}
                       for name in workflow.ORDER],
            "handoff_highlights": ["S1.1"],
        }

    monkeypatch.setattr(model, "_generate", generate)
    result = model.narrate_agents(agents, {"S1": "Verify the submitted repair estimate."})

    assert len(calls) == 1
    assert calls[0][2] is None
    assert list(result["reasonings"]) == workflow.ORDER
    assert result["highlights"] == ["[S1] “Verify the submitted repair estimate.”"]


def test_llm_loop_review_requires_known_source_citations(monkeypatch):
    model = providers.AIPassportProvider()
    calls = []

    def generate(prompt, schema, image=None):
        calls.append((prompt, schema))
        return {
            "findings": [{
                "issue": "The stated repair amount needs verification.",
                "source_ids": ["S1"],
                "follow_up": "Compare the amount with a supporting estimate.",
            }]
        }

    monkeypatch.setattr(model, "_generate", generate)
    findings = model.review_loop({"iteration": 1, "deterministic_open_items": []},
                                 {"S1": "Synthetic claim amount for testing."})

    assert len(calls) == 1
    assert calls[0][1]["$defs"]["LoopFinding"]["properties"]["source_ids"]["items"]["enum"] == ["S1"]
    assert findings[0]["source_ids"] == ["S1"]

    monkeypatch.setattr(model, "_generate", lambda *args: {
        "findings": [{"issue": "Unsupported", "source_ids": ["S9"], "follow_up": "Check the file."}]
    })
    with pytest.raises(providers.ProviderError, match="unknown source"):
        model.review_loop({"iteration": 1}, {"S1": "Synthetic claim amount for testing."})


def test_local_image_pipeline_and_failure(tmp_path, monkeypatch):
    p = tmp_path / "gradient.png"
    ev = image_file(p)
    with np.load(vision.ASSETS / "visual_labels.npz") as vectors:
        candidate = vectors["damage"][1:2].copy()
    session = SimpleNamespace(run=lambda keys, inputs: [candidate.copy()])
    monkeypatch.setattr(vision, "encoder", lambda: session)
    out = media.inspect(ev, local_only=True)
    assert out["ready"] and "dent" in out["text"] and out["method"] == "Local CLIP"
    Image.new("L", (128, 128), 44).save(p)
    assert "inadequate" in media.inspect(ev)["text"]
    monkeypatch.setattr(media, "MAX_PIXELS", 25)
    assert not media.inspect(ev)["ready"]


def test_documents_files_and_unavailable_provider(tmp_path, monkeypatch):
    txt = tmp_path / "e.txt"
    txt.write_text("Repair estimate: $2500")
    ev = {"id": "D", "name": txt.name, "mime": "text/plain", "path": str(txt)}
    assert media.inspect(ev)["text"].endswith("$2500")
    txt.write_bytes(b"\xff")
    assert not media.inspect(ev)["ready"]
    assert "Unsupported" in media.inspect({**ev, "mime": "application/octet-stream"})["observations"][0]
    doc = PdfWriter()
    doc.add_blank_page(width=200, height=100)
    pdf = tmp_path / "blank.pdf"
    doc.write(pdf)
    assert "No embedded text" in media.inspect({**ev, "path": str(pdf), "mime": "application/pdf"})["observations"][0]
    monkeypatch.setenv("AI_PROVIDER", "unknown")
    assert "ValueError" in str(media.inspect(image_file(tmp_path / "img.png"))["observations"])


def test_decode_wav_and_speech_failure(tmp_path, monkeypatch):
    path = tmp_path / "e.wav"
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(np.zeros(16000, dtype=np.int16).tobytes())
    received = []
    def decode(samples, **kwargs):
        received.append((samples.shape, kwargs))
        return iter([SimpleNamespace(text=" it rained ")]), None
    monkeypatch.setattr(media, "whisper_model", lambda: SimpleNamespace(transcribe=decode))
    ev = {"id": "W", "name": path.name, "path": str(path), "mime": "audio/wav"}
    assert media.inspect(ev)["text"] == "it rained" and received[0][0] == (16000,)
    monkeypatch.setattr(media, "MAX_DURATION", 0.1)
    assert not media.inspect(ev)["ready"]
    assert "Inspection unavailable" in media.inspect({**ev, "path": str(tmp_path / "missing")})["observations"][0]


def test_weight_cache_digest_and_offline(tmp_path, monkeypatch):
    data = b"small model"
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    monkeypatch.setattr(weights, "urlopen", lambda *args, **kw: io.BytesIO(data))
    file = weights.cached_file("example/test", "rev", "m.bin", digest)
    assert file.read_bytes() == data
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    assert weights.cached_file("example/test", "rev", "m.bin", digest) == file
    file.write_bytes(b"corrupt")
    with pytest.raises(FileNotFoundError):
        weights.cached_file("example/test", "rev", "m.bin", digest)
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    with pytest.raises(ValueError, match="integrity"):
        weights.cached_file("example/test", "rev", "m.bin", "wrong")
    assert list(file.parent.iterdir()) == [file]


def test_model_loading_uses_cpu(monkeypatch, tmp_path):
    marker = object()
    seen = []
    monkeypatch.setattr(vision, "clip_weights", lambda: tmp_path / "m.onnx")
    monkeypatch.setattr(vision.ort, "InferenceSession", lambda *args, **kw: seen.append(kw) or marker)
    vision.encoder.cache_clear()
    assert vision.encoder() is marker and seen[0]["providers"] == ["CPUExecutionProvider"]
    vision.encoder.cache_clear()
    monkeypatch.setattr(media, "whisper_weights", lambda: tmp_path)
    monkeypatch.setattr(media, "WhisperModel", lambda model, **kw: (model, kw))
    monkeypatch.setenv("WHISPER_MODEL", "tiny.en")
    media.whisper_model.cache_clear()
    assert media.whisper_model()[0] == str(tmp_path)
    media.whisper_model.cache_clear()
    monkeypatch.setenv("WHISPER_MODEL", "base")
    assert media.whisper_model()[0] == "base"
    media.whisper_model.cache_clear()
    monkeypatch.setattr(weights, "cached_file", lambda repo, rev, name, digest: tmp_path/name)
    assert weights.whisper_weights() == tmp_path
    assert weights.clip_weights() == tmp_path/"onnx/vision_model_quantized.onnx"


def test_generative_handoff_accepts_only_grounded_quotations(monkeypatch):
    sources = {"S1": "Confirm vehicle tow with repair shop before closing."}
    model = providers.OllamaProvider()
    monkeypatch.setattr(model, "_generate", lambda *args: {"highlights": ["S1.1"]})
    assert model.handoff(sources) == ["[S1] “Confirm vehicle tow with repair shop before closing.”"]
    monkeypatch.setattr(model, "_generate", lambda *args: {"highlights": ["S99.1"]})
    with pytest.raises(ValueError, match="Ungrounded"):
        model.handoff(sources)


def test_document_truncation_is_disclosed(tmp_path):
    path = tmp_path / "long.txt"
    path.write_text("α" * 15000)
    ev = {"id": "D2", "name": path.name, "mime": "text/plain", "path": str(path)}
    row = media.inspect(ev)
    assert len(row["text"]) == 12000
    assert "Partial extraction" in row["observations"][-1]
    doc = PdfWriter()
    for _ in range(13):
        doc.add_blank_page(width=10, height=10)
    pdf = tmp_path / "pages.pdf"
    doc.write(pdf)
    assert "Partial extraction" in media.inspect({**ev, "mime": "application/pdf", "path": str(pdf)})["observations"][-1]


def test_unrelated_image_reaches_human_even_with_strong_category_match(monkeypatch):
    with np.load(vision.ASSETS / "visual_labels.npz") as vectors:
        candidate = vectors["damage"][-1:].copy()
    monkeypatch.setattr(vision, "encoder", lambda: SimpleNamespace(run=lambda *_: [candidate.copy()]))
    assessment = vision.inspect_image(Image.new("RGB", (224, 224)))
    assert "unrelated" in assessment["summary"] and assessment["confidence"] < 0.45
    assert assessment["severity"] == "undetermined"


def test_concurrent_first_use_fetches_each_model_file_once(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    raw = b"verified model bytes"
    digest = hashlib.sha256(raw).hexdigest()
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    started, release = Event(), Event()
    calls = []

    def fetch(url, timeout):
        calls.append(url)
        started.set()
        assert release.wait(5)
        return io.BytesIO(raw)

    monkeypatch.setattr(weights, "urlopen", fetch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        args = ("example/concurrent", "r1", "weights.bin", digest)
        first = pool.submit(weights.cached_file, *args)
        assert started.wait(5)
        second = pool.submit(weights.cached_file, *args)
        release.set()
        assert first.result() == second.result()
    assert len(calls) == 1
