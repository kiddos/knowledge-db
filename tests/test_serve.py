from __future__ import annotations

import os
import pathlib
import sys
from unittest.mock import MagicMock

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import serve  # noqa: E402
from knowledge_db import api  # noqa: E402


def test_serve_single_worker_default(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_app = object()
    mock_create_app = MagicMock(return_value=fake_app)
    mock_uvicorn_run = MagicMock()

    monkeypatch.setattr(serve, "create_app", mock_create_app)
    monkeypatch.setattr(serve.uvicorn, "run", mock_uvicorn_run)
    monkeypatch.setattr(sys, "argv", ["serve.py", "--host", "0.0.0.0", "--port", "9000"])

    serve.main()

    mock_create_app.assert_called_once_with(
        warmup_on_startup=False,
        embed_model=None,
        rerank_model=None,
    )
    mock_uvicorn_run.assert_called_once_with(fake_app, host="0.0.0.0", port=9000)


def test_serve_multi_worker_uses_factory_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_uvicorn_run = MagicMock()
    mock_ssl = MagicMock()

    monkeypatch.setattr(serve.uvicorn, "run", mock_uvicorn_run)
    monkeypatch.setattr(serve, "configure_hf_ssl_verification", mock_ssl)
    for key in (
            "KNOWLEDGE_DB_WARMUP",
            "KNOWLEDGE_DB_IGNORE_SSL",
            "KNOWLEDGE_DB_EMBED_MODEL",
            "KNOWLEDGE_DB_RERANK_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "serve.py",
            "--workers",
            "4",
            "--warmup",
            "--embed-model",
            "Qwen/Qwen3-Embedding-0.6B",
            "--rerank-model",
            "BAAI/bge-reranker-v2-m3",
            "--ignore-ssl",
        ],
    )

    serve.main()

    mock_ssl.assert_called_once_with(verify=False)
    assert os.environ["KNOWLEDGE_DB_WARMUP"] == "1"
    assert os.environ["KNOWLEDGE_DB_IGNORE_SSL"] == "1"
    assert os.environ["KNOWLEDGE_DB_EMBED_MODEL"] == "Qwen/Qwen3-Embedding-0.6B"
    assert os.environ["KNOWLEDGE_DB_RERANK_MODEL"] == "BAAI/bge-reranker-v2-m3"
    mock_uvicorn_run.assert_called_once_with(
        "knowledge_db.api:create_app",
        host="127.0.0.1",
        port=8000,
        workers=4,
        factory=True,
    )


@pytest.mark.parametrize("bad_workers", ["0", "-2"])
def test_serve_rejects_non_positive_workers(
    monkeypatch: pytest.MonkeyPatch,
    bad_workers: str,
) -> None:
    monkeypatch.setattr(sys, "argv", ["serve.py", "--workers", bad_workers])
    with pytest.raises(SystemExit) as exc_info:
        serve.main()
    assert exc_info.value.code == 2


def test_create_app_reads_env_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    mock_ssl = MagicMock()
    mock_client = MagicMock()
    monkeypatch.setattr(api, "configure_hf_ssl_verification", mock_ssl)
    monkeypatch.setenv("KNOWLEDGE_DB_WARMUP", "1")
    monkeypatch.setenv("KNOWLEDGE_DB_IGNORE_SSL", "1")

    application = api.create_app(client=mock_client)
    mock_ssl.assert_called_once_with(verify=False)

    with TestClient(application):
        mock_client.warmup.assert_called_once()
