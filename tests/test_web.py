from fastapi.testclient import TestClient

from metricspec.web import create_app


def test_web_overview_and_catalog_render() -> None:
    client = TestClient(create_app("examples/fintech/metrics"))

    overview = client.get("/")
    catalog = client.get("/metrics")
    detail = client.get("/metrics/complaint_rate")
    history = client.get("/history")

    assert overview.status_code == 200
    assert "Metric health overview" in overview.text
    assert catalog.status_code == 200
    assert "Metric catalog" in catalog.text
    assert detail.status_code == 200
    assert 'dir="auto"' in detail.text
    assert "YAML source" in detail.text
    assert history.status_code == 200
    assert "Run history" in history.text


def test_web_diff_page_render() -> None:
    client = TestClient(create_app("examples/fintech/metrics"))

    response = client.get("/diff")

    assert response.status_code == 200
    assert "Metric diff" in response.text


def test_web_downloads_render() -> None:
    client = TestClient(create_app("examples/fintech/metrics"))

    brief = client.get("/brief/download")
    catalog = client.get("/catalog/download")

    assert brief.status_code == 200
    assert "Metric health brief" in brief.text
    assert catalog.status_code == 200
    assert "Metric catalog" in catalog.text
