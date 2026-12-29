"""The admin demo-data endpoint: creates the labelled SIMULATED scenarios, admin only."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_admin_can_load_demo_scenarios(admin_client: TestClient) -> None:
    response = admin_client.post("/api/v1/demo/seed")
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["count"] == 5
    assert payload["simulated"] is True
    names = [item["project_name"] for item in payload["created"]]
    assert all(name.startswith("[SIMULATED]") for name in names)
    outcomes = {item["pre_cutover_outcome"] for item in payload["created"]}
    assert "no_go" in outcomes  # scenario 2/4/5 block a GO
    assert "go" in outcomes or "go_with_conditions" in outcomes

    listing = admin_client.get("/api/v1/projects", params={"limit": 100}).json()
    simulated = [item for item in listing["items"] if item["project_name"].startswith("[SIMULATED]")]
    assert len(simulated) == 5
    assert listing["total"] == 5


def test_seeded_scenarios_are_committed(admin_client: TestClient, db_session) -> None:
    """A later rollback must not remove them: the endpoint has to commit its work."""
    response = admin_client.post("/api/v1/demo/seed")
    assert response.status_code == 201
    db_session.rollback()

    listing = admin_client.get("/api/v1/projects", params={"limit": 100}).json()
    assert listing["total"] == 5


def test_viewer_cannot_load_demo_scenarios(viewer_client: TestClient) -> None:
    response = viewer_client.post("/api/v1/demo/seed")
    assert response.status_code == 403


def test_anonymous_cannot_load_demo_scenarios(client: TestClient) -> None:
    # `client` is the unauthenticated application client.
    response = client.post("/api/v1/demo/seed")
    assert response.status_code in {401, 403}
