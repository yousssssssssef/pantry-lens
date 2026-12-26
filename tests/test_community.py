"""Shared entries: per-country records, checks by the owner, privacy and the reading flow."""

import csv
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app
import extract
from community import DAILY, Community, Entry
from tests.test_people import clock, mac, pair  # noqa: F401

CODE = "6222014352416"
DATA = dict(barcode=CODE, name="Village rayeb", brand="Test Farm", category="Yogurts", basis="100g",
            kcal=60, fat=3, carbs=5, sugar=4, protein=3.2, reviewed=True, country="EG")  # fmt: skip


def picture(color="white"):
    buffer = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(buffer, "JPEG")
    return buffer.getvalue()


def files(*kinds):
    return {k: (k + ".jpg", picture(), "image/jpeg") for k in kinds or ("front", "panel")}


def send(client, method="post", path="/api/contributions", pics=None, **change):
    return client.request(
        method, path, data={"entry": json.dumps({**DATA, **change})},
        files=files() if pics is None else pics,
    )  # fmt: skip


@pytest.fixture
def shared(mac, tmp_path, monkeypatch, clock):  # noqa: F811
    community = Community(tmp_path / "community", clock)
    monkeypatch.setattr(app, "community", community)
    monkeypatch.setattr(app.base, "community", community)
    # The active view was copied from the base before this fixture replaced the community.
    monkeypatch.setattr(app.library.active, "community", community)
    return mac


@pytest.fixture
def friend(shared):
    person = shared.post("/api/people", json={"name": "Mona"}).json()["id"]
    return pair(shared, person)


def ask(client, q, **more):
    return client.post("/api/query", json={"q": q, **more}).json()["results"]


def test_an_entry_reaches_everyone_without_naming_its_author(shared, friend):
    reply = send(friend)
    assert reply.status_code == 201 and reply.json()["visible"]
    for client in (shared, friend):
        (row,) = ask(client, CODE)
        assert row["id"] == CODE + "@EG" and row["community"] == "new"
        assert row["photos"] == {"front": "own", "panel": "own"}
        assert "contributor" not in row and "person" not in row and "Mona" not in json.dumps(row)
        assert ask(client, "village rayeb")[0]["id"] == row["id"]
        assert client.get(f"/api/contributions/{CODE}/EG/photo/front").status_code == 200
    assert send(shared).status_code == 409


def test_each_country_keeps_its_own_values(shared, friend):
    send(friend)
    assert send(friend, country="SA", sugar=9, carbs=12, kcal=90).status_code == 201
    assert ask(shared, CODE, home="SA")[0]["sugar"] == 9
    egypt = ask(shared, CODE, home="EG")[0]
    assert egypt["sugar"] == 4 and [c["country"] for c in egypt["elsewhere"]] == ["SA"]
    assert ask(shared, f"id:{CODE}@SA")[0]["sugar"] == 9
    # One search result per barcode, and a filter shows only its own country.
    assert len([r for r in ask(shared, "village rayeb") if r["barcode"] == CODE]) == 1
    only = ask(shared, "rayeb", filters={"country": "SA", "source": "community"})
    assert [r["country"] for r in only] == ["SA"]
    assert not ask(shared, "rayeb", filters={"country": "FR", "source": "community"})
    assert not ask(shared, "rayeb", filters={"max_sugar": 3, "source": "community"})
    assert ask(shared, "", filters={"category": "yogurt", "source": "community"})
    assert not ask(shared, "", filters={"exclude": "milk", "source": "community"})
    assert shared.post("/api/query", json={"q": "x", "filters": {"country": "XX"}}).status_code == 422


def test_entries_are_checked_before_saving(shared):
    assert send(shared, barcode="6222014352417").status_code == 422
    assert send(shared, country="Egypt").status_code == 422
    assert send(shared, reviewed=False).status_code == 422
    assert send(shared, sugar=50).status_code == 422
    assert send(shared, extra=1).status_code == 422
    assert send(shared, pics=files("front")).status_code == 422
    bad = {**files("front"), "panel": ("p.jpg", b"not a picture", "image/jpeg")}
    assert send(shared, pics=bad).status_code == 422
    assert send(shared, barcode="3017620422003").status_code == 409
    assert not ask(shared, CODE)


def test_only_the_author_and_the_owner_change_an_entry(shared, friend):
    item = send(friend).json()["item"]
    other = pair(shared, shared.post("/api/people", json={"name": "Omar"}).json()["id"])
    path = f"/api/contributions/{CODE}/EG?revision={item['revision']}"
    assert send(other, "put", path, {}, sugar=1).status_code == 403
    assert other.delete(path).status_code == 403
    assert not other.get("/api/contributions").json()["items"]
    assert send(friend, "put", path, {}, country="SA").status_code == 409
    changed = send(friend, "put", path, {}, sugar=2)
    assert changed.status_code == 200 and changed.json()["item"]["sugar"] == 2
    assert changed.json()["item"]["photos"], "photos stay when none are sent"
    assert send(friend, "put", path, {}, sugar=1).status_code == 409, "an old revision is refused"
    shown = shared.get(f"/api/admin/entries/{CODE}/EG").json()
    assert shown["item"]["contributor"] == "Mona"
    assert [h["action"] for h in shown["history"]] == ["changed", "added"]
    assert shown["history"][0]["before"]["sugar"] == 4


def test_owner_decides_what_is_visible(shared, friend):
    item = send(friend).json()["item"]
    state = f"/api/admin/entries/{CODE}/EG/state"
    photo = f"/api/contributions/{CODE}/EG/photo/front"
    other = pair(shared, shared.post("/api/people", json={"name": "Omar"}).json()["id"])
    hidden = shared.post(state, json={"state": "hidden", "revision": item["revision"]}).json()["item"]
    assert not ask(other, CODE) and not ask(other, "village rayeb")
    assert other.get(photo).status_code == 404 and friend.get(photo).status_code == 200
    # Editing cannot bring a hidden entry back.
    path = f"/api/contributions/{CODE}/EG?revision={hidden['revision']}"
    again = send(friend, "put", path, {}, sugar=3).json()
    assert again["item"]["community"] == "hidden" and not again["visible"]
    ok = {"state": "approved", "revision": again["item"]["revision"]}
    ok = shared.post(state, json=ok).json()["item"]
    assert ask(other, CODE)[0]["community"] == "approved"
    path = f"/api/contributions/{CODE}/EG?revision={ok['revision']}"
    assert send(friend, "put", path, {}, sugar=1).json()["item"]["community"] == "new"
    assert shared.put("/api/admin/settings", json={"hold": True}).json() == {"hold": True}
    assert not ask(other, CODE)
    assert shared.get("/api/admin/summary").json()["totals"]["new"] == 1


def test_owner_pages_are_closed_to_everyone_else(shared, friend):
    send(friend)
    for method, path, body in (
        ("get", "/admin", None), ("get", "/api/admin/summary", None),
        ("post", "/api/admin/entries", {}), ("post", "/api/admin/catalog", {}),
        ("get", f"/api/admin/entries/{CODE}/EG", None), ("get", "/api/admin/export", None),
        ("post", f"/api/admin/entries/{CODE}/EG/state", {"state": "hidden", "revision": "x"}),
        ("put", "/api/admin/settings", {"hold": True}),
    ):  # fmt: skip
        assert friend.request(method, path, json=body).status_code == 403, path
        assert shared.request(method, path, json=body).status_code in (200, 409), path


def test_owner_filters_and_exports_every_entry(shared, friend):
    send(friend, name="=HYPERLINK(1)", ingredients="Milk")
    send(shared, barcode="96385074", country="SA", category="Halva", name="Plain halva")
    find = lambda **f: [r["name"] for r in shared.post("/api/admin/entries", json=f).json()["items"]]  # noqa: E731
    assert len(find()) == 2
    assert find(country="SA") == find(state="approved") == find(category="halva") == ["Plain halva"]
    assert find(text="halv") == find(text="963850") == find(issue="ingredients") == ["Plain halva"]
    assert find(state="new") == ["=HYPERLINK(1)"] and not find(issue="flags")
    rows = list(csv.DictReader(io.StringIO(shared.get("/api/admin/export").text)))
    assert [r["name"] for r in rows] == ["'=HYPERLINK(1)", "Plain halva"]
    lines = shared.get("/api/admin/export?kind=json&country=EG").text.splitlines()
    assert [json.loads(x)["contributor"] for x in lines] == ["Mona"]
    assert shared.get("/api/admin/export?country=x").status_code == 422
    summary = shared.get("/api/admin/summary").json()
    assert {c["country"]: c["entries"] for c in summary["countries"] if c["entries"]} == {"EG": 1, "SA": 1}


def test_deleting_removes_photos_and_a_daily_limit_applies(shared, friend, clock):  # noqa: F811
    item = send(friend).json()["item"]
    path = f"/api/contributions/{CODE}/EG?revision={item['revision']}"
    assert friend.delete(path).status_code == 200
    assert not ask(shared, CODE) and not list(app.community.photos.rglob("*.jpg"))
    entry, person = Entry(**DATA), {"id": "p", "name": "P"}
    for n in range(DAILY):
        app.community.save(entry.model_copy(update={"barcode": str(n)}), person)
    with pytest.raises(Exception, match="limit"):
        app.community.save(entry, person)
    clock.now += 86401
    app.community.save(entry, person)


ANSWER = dict(
    name="Choco halva", local_name="حلاوة", brand="Bawadi", quantity="350 g", category="Spreads",
    ingredients="Sesame, sugar, milk powder", contains="", column="40 g", serving="40 g",
    sodium="34 mg", salt="", energy_kcal=213.0, energy_kj=None, fat=10.4, saturated_fat=None,
    carbohydrate=23.4, sugars=21.6, fiber=0.4, protein=6.0,
)  # fmt: skip


def test_reading_converts_the_printed_column(shared, monkeypatch):
    monkeypatch.setattr(extract, "ask", lambda photos, text: ANSWER)
    printed = dict(barcode=None, fields={}, confidence={}, regions=[],
                   text="Ingredients: Sesame, sugar, milk powder")  # fmt: skip
    monkeypatch.setattr(extract, "analyze", lambda raw, mode: printed)
    got = shared.post("/api/read?barcode=" + CODE, files=files()).json()
    assert got["fields"]["basis"] == "100g" and got["fields"]["kcal"] == 532.5
    assert got["fields"]["sugar"] == 54 and got["fields"]["salt"] == pytest.approx(0.21, abs=0.01)
    assert got["draft"]["allergens"] == ["milk", "sesame"] and got["draft"]["aliases"] == ["حلاوة"]
    assert not got["missing"] and not ask(shared, CODE), "reading saves nothing"


def test_reading_without_a_model_still_opens_a_draft(shared, monkeypatch):
    monkeypatch.setattr(extract, "SERVER", "http://127.0.0.1:9")
    got = shared.post("/api/read?barcode=" + CODE, files=files())
    assert got.status_code == 200 and got.json()["model"] is None and got.json()["warnings"]
    assert shared.post("/api/read?barcode=123", files=files()).status_code == 422
    assert shared.post("/api/read?barcode=" + CODE).status_code in (413, 422)


def test_agreement_decides_confidence():
    model = {"kcal": 532, "fat": 26, "carbs": 58, "sugar": 54, "protein": 15, "salt": 0.2}
    _, values, trust = extract.merge("100g", model, {"basis": "100g", "kcal": 530, "sugar": 5.4})
    assert trust["kcal"] == 0.95 and trust["sugar"] == 0.4 and values["sugar"] == 54
    # Per-serving numbers from the other reader must not be mixed in.
    _, values, trust = extract.merge("100g", {"fat": 5}, {"basis": "100ml", "sugar": 9})
    assert values == {"fat": 5} and trust["fat"] < 0.5


def test_common_model_mistakes_are_corrected():
    answer = {**ANSWER, "column": "per serving", "serving": "28 g", "energy_kcal": 615.0, "energy_kj": 147.0}
    basis, values = extract.per_hundred(answer)
    assert basis == "100g" and values["kcal"] == 525
    printed = {"basis": "100ml", "kcal": 31, "carbs": 8.3, "sugar": 8.0}
    _, values, trust = extract.merge("100ml", {"kcal": 102, "carbs": 27, "sugar": 26.4}, printed)
    assert values["sugar"] == 8 and min(trust.values()) > 0.9
    assert extract.per_hundred({**ANSWER, "column": "per serving", "serving": ""}) == (None, {})


def test_invented_ingredients_are_dropped_and_partial_ones_flagged(monkeypatch):
    printed = "المكونات: دقيق القمح الكامل - ماء - جلوتين القمح - خميرة - زيوت نباتية - ملح"
    blank = dict(barcode=None, fields={}, confidence={}, regions=[], text=printed)
    monkeypatch.setattr(extract, "analyze", lambda raw, mode: blank)

    def draft(ingredients):
        monkeypatch.setattr(extract, "ask", lambda photos, text: {**ANSWER, "ingredients": ingredients})
        return extract.read_pack({"back": b""})

    invented = draft("Water, sugar, salt, yeast")
    assert invented["draft"]["ingredients"] == "" and "ingredients" in invented["missing"]
    assert invented["draft"]["allergens"] == ["gluten"]
    partly = draft("دقيق القمح الكامل، ماء، جلوتين القمح، خميرة، سكر، شوكولاتة")
    assert partly["draft"]["ingredients"] and partly["doubt"] == ["ingredients"]
    copied = draft("دقيق القمح الكامل، ماء، جلوتين القمح، خميره، زيوت نباتيه، ملح")
    assert copied["doubt"] == [] and copied["draft"]["allergens"] == ["gluten"]


def test_a_phone_can_copy_only_what_everyone_may_see(shared, friend):
    send(friend)
    send(friend, country="SA")
    (first, second) = friend.get("/api/shared").json()["items"]
    assert {first["country"], second["country"]} == {"EG", "SA"}
    assert "Mona" not in json.dumps(first) and "person" not in first
    app.community.decide(CODE, "SA", "hidden", {"id": "owner", "name": "You"}, app.community.get(CODE, "SA")["revision"])
    assert [r["country"] for r in friend.get("/api/shared").json()["items"]] == ["EG"]
    app.community.hold = True
    assert friend.get("/api/shared").json()["items"] == []
