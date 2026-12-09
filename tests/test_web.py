from fastapi.testclient import TestClient

from house_swipe import demo, store
from house_swipe.web.app import create_app


def client_with_demo(tmp_path, profile) -> TestClient:
    db = tmp_path / "web.db"
    conn = store.connect(db)
    demo.seed(conn, profile)
    conn.close()
    return TestClient(create_app(db, profile, tmp_path / "photos"))


def test_full_flow_s1_to_s3(tmp_path, profile):
    client = client_with_demo(tmp_path, profile)
    assert client.get("/").status_code == 200
    queue = client.get("/api/s1").json()["items"]
    ids = [item["id"] for item in queue]
    assert "demo:6" not in ids
    first, second = ids[0], ids[1]

    assert client.post(f"/api/s1/{first}", json={"actor": "me", "decision": "accept"}).json()["ok"]
    assert client.post(
        f"/api/s1/{second}", json={"actor": "wife", "decision": "reject", "reason": "looks"}
    ).json()["ok"]
    assert (
        client.post(f"/api/s1/{first}", json={"actor": "me", "decision": "accept"}).status_code
        == 409
    )

    s2 = client.get("/api/s2").json()["items"]
    assert [item["id"] for item in s2] == [first]
    client.post(f"/api/edit/{first}", json={"actor": "me", "notes": "nice garden"})
    client.post(f"/api/s2/{first}", json={"actor": "me", "decision": "promote"})

    client.post(
        f"/api/edit/{first}",
        json={
            "actor": "me",
            "status": "visit_planned",
            "visit_date": "2026-12-05",
            "contact": "agent",
        },
    )
    s3 = client.get("/api/s3").json()["items"]
    assert s3[0]["status"] == "visit_planned"
    assert s3[0]["notes"] == "nice garden"
    assert s3[0]["visit_date"] == "2026-12-05"


def test_photo_route_blocks_traversal(tmp_path, profile):
    client = client_with_demo(tmp_path, profile)
    assert client.get("/photos/..%2F..%2Fetc/passwd").status_code == 404


def test_photo_route_serves_hashed_paths(tmp_path, profile):
    folder = tmp_path / "photos" / "ab"
    folder.mkdir(parents=True)
    (folder / "abcdef.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
    client = client_with_demo(tmp_path, profile)
    response = client.get("/photos/ab/abcdef.webp")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"


def test_undo_and_comment(tmp_path, profile):
    client = client_with_demo(tmp_path, profile)
    first = client.get("/api/s1").json()["items"][0]["id"]
    body = {"actor": "me", "decision": "reject", "reason": "looks", "comment": "płaski dach"}
    assert client.post(f"/api/s1/{first}", json=body).status_code == 200
    assert first not in [i["id"] for i in client.get("/api/s1").json()["items"]]
    assert client.post(f"/api/s1/{first}/undo", json={"actor": "me"}).status_code == 200
    assert first in [i["id"] for i in client.get("/api/s1").json()["items"]]
    assert client.post(f"/api/s1/{first}/undo", json={"actor": "me"}).status_code == 409


def test_pwa_files_served(tmp_path, profile):
    client = client_with_demo(tmp_path, profile)
    assert client.get("/manifest.webmanifest").status_code == 200
    assert client.get("/sw.js").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/../app.py").status_code == 404
