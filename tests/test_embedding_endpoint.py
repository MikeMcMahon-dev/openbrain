"""embedding_endpoint(): the key must match the provider the URL points at.

The old code picked key and URL independently. With both keys present (open-brain/.env.local:
OpenAI for eval Judge B, OpenRouter for embeddings) it sent the OpenAI key to OpenRouter - 401,
swallowed by retrieval, lexical-only for ~10 weeks with nothing saying so. The first case
below is that environment; the rest pin every configuration that already worked.
"""
from __future__ import annotations

import pytest

from api import _openbrain_api as api

OR_URL = "https://openrouter.ai/api/v1"
OA_URL = "https://api.openai.com/v1"
VARS = ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "OPENAI_EMBEDDING_URL", "OPENROUTER_BASE_URL")


@pytest.fixture
def env(monkeypatch):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    return lambda **kv: [monkeypatch.setenv(k, v) for k, v in kv.items()]


def test_both_keys_with_openrouter_url_uses_openrouter_key(env):
    """The local .env.local shape - was (OR_URL, openai key) -> 401."""
    env(OPENAI_API_KEY="oa", OPENROUTER_API_KEY="or", OPENROUTER_BASE_URL=OR_URL)
    assert api.embedding_endpoint() == (OR_URL, "or")


def test_both_keys_no_url_uses_openrouter_pair(env):
    env(OPENAI_API_KEY="oa", OPENROUTER_API_KEY="or")
    assert api.embedding_endpoint() == (OR_URL, "or")


def test_openrouter_only_unchanged(env):
    """Prod shape (OpenRouter by decision)."""
    env(OPENROUTER_API_KEY="or")
    assert api.embedding_endpoint() == (OR_URL, "or")


def test_openai_only_unchanged(env):
    env(OPENAI_API_KEY="oa")
    assert api.embedding_endpoint() == (OA_URL, "oa")


def test_explicit_openai_url_with_both_keys_uses_openai_key(env):
    env(OPENAI_API_KEY="oa", OPENROUTER_API_KEY="or", OPENAI_EMBEDDING_URL=OA_URL)
    assert api.embedding_endpoint() == (OA_URL, "oa")


def test_openrouter_url_without_openrouter_key_is_unusable(env):
    """Never send an OpenAI key to OpenRouter - that is the 401, not a fallback."""
    env(OPENAI_API_KEY="oa", OPENROUTER_BASE_URL=OR_URL)
    assert api.embedding_endpoint() is None


def test_no_keys(env):
    assert api.embedding_endpoint() is None
