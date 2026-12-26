"""Phone access: every remote request needs a session, and people never see each other's data."""

import io
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app
import phone
from library import Library
from people import IDLE_SECONDS, INVITE_SECONDS, OWNER, People

code = "6222014352416"
sample = dict(barcode=code, name="Private yogurt", basis="100g", sugar=4, reviewed=True)


class Clock:
    now = 1_800_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def mac(tmp_path, monkeypatch, clock):
    library = Library(tmp_path / "owner.db", app.base)
    monkeypatch.setattr(app, "library", library)
    monkeypatch.setattr(app, "people", People(tmp_path / "people", library, clock))
    monkeypatch.setattr(
        app.app.state, "phone", {"url": "https://mac.local:1", "address": "https://10.0.0.2:1", "fingerprint": "ab" * 32},
        raising=False,
    )  # fmt: skip
    return TestClient(app.app)


def visitor():
    return TestClient(phone.remote(app.app), base_url="https://testserver")


def token(mac, person):
    return mac.post(f"/api/people/{person}/invite").json()["url"].split("#join=")[1].split("&")[0]


def pair(mac, person):
    client = visitor()
    assert client.post("/api/session", json={"token": token(mac, person)}).status_code == 201
    return client


def test_every_route_is_closed_without_a_session(mac):
    stranger = visitor()
    assert stranger.get("/").status_code == 200
    assert stranger.get("/api/session").json() == {"remote": True, "name": None, "owner": False}
    checked = 0
    for route in app.app.routes:
        path = getattr(route, "path", "")
        if app.public(path) or not getattr(route, "methods", None):
            continue
        for method in route.methods:
            url = path.replace("{", "").replace("}", "")
            assert stranger.request(method, url, json={}).status_code == 401, (method, path)
            checked += 1
    assert checked > 15
    for cookie in ("", "x" * 43, "x" * 5000, "' OR 1=1 --"):
        got = stranger.get("/api/products", headers={"Cookie": f"{app.COOKIE}={cookie}"})
        assert got.status_code == 401


def test_the_remote_mark_cannot_be_removed_by_a_client(mac):
    headers = {"X-Forwarded-For": "127.0.0.1", "pantry.remote": "", "Forwarded": "for=127.0.0.1"}
    assert visitor().get("/api/products", headers=headers).status_code == 401
    # The plain door serves this computer only, even if uvicorn is started on every address.
    outside = TestClient(app.app, client=("192.168.1.9", 5000))
    assert outside.get("/api/products").status_code == 401


def test_link_works_once(mac):
    link = token(mac, OWNER)
    with ThreadPoolExecutor(6) as pool:
        codes = list(
            pool.map(
                lambda _: visitor().post("/api/session", json={"token": link}).status_code,
                range(6),
            )
        )
    assert sorted(codes) == [201] + [403] * 5


def test_link_expires_and_a_new_link_replaces_it(mac, clock):
    old = token(mac, OWNER)
    new = token(mac, OWNER)
    assert visitor().post("/api/session", json={"token": old}).status_code == 403
    clock.now += INVITE_SECONDS + 1
    assert visitor().post("/api/session", json={"token": new}).status_code == 403


def test_cookie_is_protected_and_secrets_are_hashed(mac):
    client, link = visitor(), token(mac, OWNER)
    reply = client.post("/api/session", json={"token": link})
    cookie = reply.headers["set-cookie"].lower()
    for part in ("__host-lens=", "httponly", "secure", "samesite=strict", "path=/"):
        assert part in cookie
    assert "domain" not in cookie
    stored = app.people.path.read_bytes()
    assert link.encode() not in stored
    assert client.cookies[app.COOKIE].encode() not in stored
    assert app.people.path.stat().st_mode & 0o077 == 0


def test_people_are_isolated(mac):
    ids = [mac.post("/api/people", json={"name": n}).json()["id"] for n in ("Aya", "Omar")]
    aya, omar = (pair(mac, i) for i in ids)
    item = aya.post("/api/products", json=sample).json()["item"]
    image = io.BytesIO()
    Image.new("RGB", (60, 60), "red").save(image, "JPEG")
    link = f"/api/products/{code}/photo?kind=front"
    assert aya.post(link, files={"file": image.getvalue()}).status_code == 200
    photo = f"/api/photo/{code}/front"
    assert aya.get(photo).status_code == 200
    for other in (omar, mac):
        assert not other.get("/api/products").json()["items"]
        assert other.get(photo).status_code == 404
        assert other.post(link, files={"file": image.getvalue()}).status_code == 404
        for q in (code, "Private yogurt"):
            found = other.post("/api/query", json={"q": q}).json()["results"]
            assert "Private yogurt" not in [r["name"] for r in found]
        change = f"/api/products/{code}?revision={item['revision']}"
        assert other.delete(change).status_code == 409
    # The same barcode can be saved separately by another person.
    assert omar.post("/api/products", json=dict(sample, name="Omar’s")).status_code == 201
    assert aya.get("/api/products").json()["items"][0]["name"] == "Private yogurt"


def test_the_owners_phone_shares_the_mac_library(mac):
    owner = pair(mac, OWNER)
    assert owner.post("/api/products", json=sample).status_code == 201
    assert mac.get("/api/products").json()["items"][0]["barcode"] == code


def test_phones_cannot_manage_people(mac):
    owner = pair(mac, OWNER)
    assert owner.get("/api/session").json()["owner"]
    for method, path in (
        ("GET", "people"), ("POST", "people"), ("POST", "people/owner/invite"),
        ("DELETE", "people/x"), ("DELETE", "phones/x"), ("GET", "certificate"),
    ):  # fmt: skip
        assert owner.request(method, "/api/" + path, json={"name": "x"}).status_code == 403


def test_disconnect_leave_idle_and_removal(mac, clock):
    person = mac.post("/api/people", json={"name": "Aya"}).json()["id"]
    first, second, third = (pair(mac, person) for _ in range(3))
    assert first.post("/api/products", json=sample).status_code == 201
    phones = mac.get("/api/people").json()["people"][1]["phones"]
    assert mac.delete("/api/phones/" + phones[0]["id"]).status_code == 200
    assert first.get("/api/products").status_code == 401
    held = second.cookies[app.COOKIE]
    assert second.delete("/api/session").status_code == 200
    stolen = visitor().get("/api/products", headers={"Cookie": f"{app.COOKIE}={held}"})
    assert stolen.status_code == 401
    clock.now += IDLE_SECONDS - 10
    assert third.get("/api/products").status_code == 200
    clock.now += IDLE_SECONDS - 10
    assert third.get("/api/products").status_code == 200
    clock.now += IDLE_SECONDS + 10
    assert third.get("/api/products").status_code == 401
    fourth = pair(mac, person)
    assert app.people.folder_of(person).exists()
    assert mac.delete("/api/people/" + person).status_code == 200
    assert fourth.get("/api/products").status_code == 401
    assert not app.people.folder_of(person).exists()
    assert mac.delete("/api/people/owner").status_code == 422


def test_sessions_survive_a_restart(mac):
    client = pair(mac, OWNER)
    again = People(app.people.folder, app.library, app.people.clock)
    assert again.who(client.cookies[app.COOKIE])["id"] == OWNER


def test_foreign_page_cannot_act(mac):
    client = pair(mac, OWNER)
    got = client.post("/api/products", json=sample, headers={"Origin": "https://evil.example"})
    assert got.status_code == 403


def test_phone_access_off(mac):
    app.app.state.phone = None
    assert mac.get("/api/people").json()["on"] is False
    assert mac.post("/api/people/owner/invite").status_code == 409


def test_names(mac):
    assert mac.post("/api/people", json={"name": "  "}).status_code == 422
    assert mac.post("/api/people", json={"name": "you"}).status_code == 422


def test_only_private_addresses_are_used():
    for good in ("192.168.1.4", "10.2.3.4", "172.20.0.2"):
        assert phone.usable(good)
    for bad in ("8.8.8.8", "169.254.1.1", "0.0.0.0", "172.32.0.1", "100.64.0.1", "", "x"):
        assert not phone.usable(bad)


def test_certificate_is_reused_and_follows_the_address(tmp_path):
    ca, leaf, key = phone.certificates(tmp_path, "mac.local", "192.168.1.4")
    first, authority = leaf.read_bytes(), ca.read_bytes()
    phone.certificates(tmp_path, "mac.local", "192.168.1.4")
    assert leaf.read_bytes() == first
    phone.certificates(tmp_path, "mac.local", "192.168.1.5")
    assert leaf.read_bytes() != first and ca.read_bytes() == authority
    assert key.stat().st_mode & 0o077 == 0
    phone.run(phone.OPENSSL, "verify", "-CAfile", str(ca), str(leaf))
    both, fingerprint = phone.chain(tmp_path, ca, leaf)
    assert both.read_text().count("BEGIN CERTIFICATE") == 2 and "PRIVATE" not in both.read_text()
    shown = phone.run(phone.OPENSSL, "x509", "-in", str(ca), "-noout", "-fingerprint", "-sha256")
    assert shown.split("=")[1].replace(":", "").lower() == fingerprint
