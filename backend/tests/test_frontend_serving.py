from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.meeting_service import MeetingService


@pytest.fixture()
def dist(tmp_path):
    build = tmp_path / "dist"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text("<html>MeetingSync</html>")
    (build / "assets" / "app.js").write_text("console.log('ok')")
    (tmp_path / "secret.txt").write_text("outside the build")
    return build


@pytest.fixture()
def client(dist, settings, real_result):
    app = create_app(settings=replace(settings, frontend_dist=dist), service=MeetingService(real_result))
    with TestClient(app) as test_client:
        yield test_client


def test_root_serves_index(client):
    response = client.get("/")
    assert response.status_code == 200 and "MeetingSync" in response.text


def test_static_asset_is_served(client):
    response = client.get("/assets/app.js")
    assert response.status_code == 200 and "console.log" in response.text


def test_unknown_page_falls_back_to_index_for_client_routing(client):
    assert "MeetingSync" in client.get("/review").text


def test_api_still_works_and_unknown_api_paths_are_json_404(client):
    assert client.get("/api/health").json()["status"] == "ok"
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404 and response.json() == {"detail": "Not Found"}


def test_path_traversal_cannot_escape_build_directory(client):
    response = client.get("/..%2Fsecret.txt")
    assert "outside the build" not in response.text


def test_missing_build_serves_api_only(tmp_path, settings, real_result):
    app = create_app(settings=replace(settings, frontend_dist=tmp_path / "nope"), service=MeetingService(real_result))
    with TestClient(app) as test_client:
        assert test_client.get("/").status_code == 404
        assert test_client.get("/api/health").status_code == 200
