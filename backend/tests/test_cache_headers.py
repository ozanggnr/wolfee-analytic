"""Browser caching of the page and its assets (R1.1).

index.html must always be revalidated, so a deploy's new ?v= asset stamps reach
the browser at once; versioned JS and CSS keep the long cache. A stale module
in the browser cache broke the page with a missing-export SyntaxError in v16.5.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from starlette.testclient import TestClient

from main import app

REVALIDATE = "no-cache, must-revalidate"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.mark.parametrize("path", ["/", "/index.html", "/?verified=true"])
def test_index_html_is_always_revalidated(client, path):
    response = client.get(path)

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert response.headers["Cache-Control"] == REVALIDATE


def test_head_of_root_is_revalidated(client):
    response = client.head("/")

    assert response.headers["Cache-Control"] == REVALIDATE


def test_index_html_revalidation_is_cheap(client):
    first = client.get("/index.html")
    etag = first.headers.get("etag")

    second = client.get("/index.html", headers={"If-None-Match": etag})

    assert etag
    assert second.status_code == 304
    assert second.headers["Cache-Control"] == REVALIDATE


@pytest.mark.parametrize(
    "path",
    ["/js/config.js?v=16.8", "/css/base.css?v=16.8", "/js/market/market-page.js?v=16.8"],
)
def test_versioned_assets_keep_the_long_cache(client, path):
    response = client.get(path)

    assert response.status_code == 200
    assert "max-age=86400" in response.headers["Cache-Control"]
    assert "no-cache" not in response.headers["Cache-Control"]


def test_api_auth_is_never_cached(client):
    response = client.get("/api/auth/me")

    assert response.headers["Cache-Control"] == "no-store, private"
