from __future__ import annotations

import io
import json
import logging

from app.core.logging import JsonFormatter, correlation_id_var, redact


def test_redact_known_secret_bearer_and_url_credentials() -> None:
    text = (
        "token=abcd1234 Authorization: Bearer xyz.789 "
        "url=postgresql://u:hunter2@h/db key tok-123456"
    )
    out = redact(text, ["tok-123456"])
    assert "abcd1234" not in out
    assert "xyz.789" not in out
    assert "hunter2" not in out
    assert "tok-123456" not in out


def test_json_formatter_includes_correlation_id_and_redacts() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter(["supersecret"]))
    logger = logging.getLogger("test.redaction")
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    token = correlation_id_var.set("cid-12345678")
    try:
        logger.info("falha com supersecret no caminho")
    finally:
        correlation_id_var.reset(token)
    payload = json.loads(stream.getvalue())
    assert payload["correlation_id"] == "cid-12345678"
    assert "supersecret" not in payload["message"]
