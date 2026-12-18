import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app import media, video_analysis, workflow


class FakeTwelveLabs:
    def __init__(self, **_kwargs):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        if url.endswith("/assets"):
            return httpx.Response(
                201,
                json={"_id": "asset-1", "status": "processing"},
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            201,
            json={"task_id": "task-1"},
            request=httpx.Request("POST", url),
        )

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        value = (
            {"status": "ready"}
            if url.endswith("/assets/asset-1")
            else {
                "status": "ready",
                "result": {
                    "data": json.dumps(
                        {
                            "summary": "Visible water enters the room.",
                            "observations": [
                                {
                                    "timestamp_seconds": 82,
                                    "category": "inflated_water_damage",
                                    "observation": "Water is visible near a cabinet.",
                                }
                            ],
                        }
                    )
                },
            }
        )
        return httpx.Response(200, json=value, request=httpx.Request("GET", url))

    def delete(self, url, **kwargs):
        self.calls.append(("DELETE", url, kwargs))
        return httpx.Response(204, request=httpx.Request("DELETE", url))


def test_analyze_video_uploads_polls_and_deletes_remote_asset(tmp_path, monkeypatch):
    path = tmp_path / "claim.mp4"
    path.write_bytes(b"synthetic video")
    client = FakeTwelveLabs()
    monkeypatch.setenv("TWELVELABS_API_KEY", "test-key-not-real")
    monkeypatch.setattr(video_analysis.httpx, "Client", lambda **kwargs: client)
    monkeypatch.setattr(video_analysis.time, "sleep", lambda _seconds: None)

    result = video_analysis.analyze_video(
        str(path),
        path.name,
        "video/mp4",
        {"incident_type": "Water damage", "description": "A pipe failed.", "amount": 5000},
    )

    assert result["summary"] == "Visible water enters the room."
    assert result["observations"] == [
        "01:22 · inflated water damage: Water is visible near a cabinet."
    ]
    assert [call[0] for call in client.calls] == ["POST", "GET", "POST", "GET", "DELETE"]
    create_task = client.calls[2][2]["json"]
    assert create_task["model_name"] == "pegasus1.6"
    assert create_task["response_format"]["type"] == "json_schema"
    assert client.calls[0][2]["headers"] == {"x-api-key": "test-key-not-real"}


def test_analyze_video_deletes_asset_when_analysis_request_fails(tmp_path, monkeypatch):
    class RejectAnalysisClient(FakeTwelveLabs):
        def post(self, url, **kwargs):
            if url.endswith("/analyze/tasks"):
                self.calls.append(("POST", url, kwargs))
                return httpx.Response(
                    400,
                    json={"message": "Unsupported synthetic video resolution"},
                    request=httpx.Request("POST", url),
                )
            return super().post(url, **kwargs)

    path = tmp_path / "claim.mp4"
    path.write_bytes(b"synthetic video")
    client = RejectAnalysisClient()
    monkeypatch.setenv("TWELVELABS_API_KEY", "test-key-not-real")
    monkeypatch.setattr(video_analysis.httpx, "Client", lambda **kwargs: client)
    monkeypatch.setattr(video_analysis.time, "sleep", lambda _seconds: None)

    with pytest.raises(video_analysis.VideoAnalysisError, match="400"):
        video_analysis.analyze_video(str(path), path.name, "video/mp4", {})

    assert [call[0] for call in client.calls] == ["POST", "GET", "POST", "DELETE"]


def test_analyze_video_requires_server_key(tmp_path, monkeypatch):
    path = tmp_path / "claim.mp4"
    path.write_bytes(b"synthetic video")
    monkeypatch.delenv("TWELVELABS_API_KEY", raising=False)
    with pytest.raises(video_analysis.VideoAnalysisError, match="not configured"):
        video_analysis.analyze_video(str(path), path.name, "video/mp4", {})


def test_validate_video_rejects_resolution_below_twelvelabs_minimum(monkeypatch):
    stream = SimpleNamespace(width=320, height=240, duration=None, time_base=None)

    class Container:
        streams = SimpleNamespace(video=[stream])
        duration = 5 * media.av.time_base

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(media.av, "open", lambda _path: Container())

    with pytest.raises(ValueError, match="at least 360x360"):
        media.validate_video(Path("synthetic.mp4"))


def test_local_only_video_never_calls_twelvelabs(tmp_path, monkeypatch):
    path = tmp_path / "claim.mp4"
    path.write_bytes(b"synthetic video")
    monkeypatch.setattr(
        video_analysis,
        "analyze_video",
        lambda *_args, **_kwargs: pytest.fail("local-only video must not be sent"),
    )
    result = media.inspect(
        {"id": "video-1", "name": path.name, "path": str(path), "mime": "video/mp4"},
        local_only=True,
    )
    assert not result["ready"]
    assert "External video analysis is disabled" in result["observations"][0]


def test_video_inspection_returns_human_review_recommendation(tmp_path, monkeypatch):
    path = tmp_path / "claim.mp4"
    path.write_bytes(b"synthetic video")
    monkeypatch.setattr(
        video_analysis,
        "analyze_video",
        lambda *_args, **_kwargs: {
            "summary": "Water is visible near a cabinet.",
            "observations": ["01:22 · other: Water is visible near a cabinet."],
        },
    )

    result = media.inspect(
        {"id": "video-1", "name": path.name, "path": str(path), "mime": "video/mp4"},
        claim={"incident_type": "Water damage"},
    )

    assert result["ready"]
    assert result["kind"] == "video"
    assert result["recommendation"] == (
        "Verify the reported observations against the original footage and incident timeline."
    )


def test_workflow_reuses_cached_video_result_without_provider_call(monkeypatch):
    artifact = {
        "id": "video-1",
        "kind": "video",
        "sha256": "digest-1",
        "ready": True,
        "text": "Video reviewed.",
    }
    state = {
        "claim": {},
        "evidence": [{"id": "video-1", "mime": "video/mp4", "sha256": "digest-1"}],
        "context": {"cached_video_artifacts": {"video-1": artifact}},
    }
    monkeypatch.setattr(
        workflow, "inspect", lambda *_args, **_kwargs: pytest.fail("video should be cached")
    )
    artifacts, selected = workflow._process(state, audio=False)
    assert artifacts["video-1"] is artifact
    assert selected == [artifact]
