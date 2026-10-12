"""WEB_SEARCH_RETRIEVER is normalized and rejected outside the retriever whitelist."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mo_api.config import Settings


def test_retriever_normalized() -> None:
    settings = Settings(
        _env_file=None, web_search_retriever=" Tavily , duckduckgo "
    )
    assert settings.web_search_retriever == "tavily,duckduckgo"


def test_retriever_empty_ok() -> None:
    settings = Settings(_env_file=None, web_search_retriever="")
    assert settings.web_search_retriever == ""


def test_retriever_unknown_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, web_search_retriever="nope")
    message = str(caught.value)
    assert "unsupported WEB_SEARCH_RETRIEVER: nope" in message
    assert "database_url" not in message
    assert "sqlite" not in message
