from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
import app
from library import Library

code = "6222014352416"
sample = dict(
    barcode=code,
    name="Fixture yogurt 150 g",
    brand="FixtureCo",
    basis="100g",
    aliases=["zebrafixture"],
    sugar=0,
    reviewed=True,
)
path = "/api/products"


@pytest.fixture
def api(tmp_path, monkeypatch):
    library = Library(tmp_path / "test.db", app.library.base)
    monkeypatch.setattr(app, "library", library)
    monkeypatch.setattr(app, "index", library.active)
    return TestClient(app.app)


def test_lifecycle(api):
    def query(q, **kwargs):
        return api.post("/api/query", json=dict(q=q, **kwargs)).json()

    assert query(code)["missing_code"] == code
    item = api.post(path, json=sample).json()["item"]
    assert item["fat"] is None and item["sugar"] == 0
    for q in ("0" + code, "٦٢٢٢٠١٤٣٥٢٤١٦", sample["name"]):
        assert query(q)["context"][0] == code
    assert query("zebrafixture", mode="bm25")["context"][0] == code
    assert query(sample["name"], mode="semantic")["context"][0] == code
    assert query(sample["name"], filters={"min_protein": 1})["context"][:1] != [code]
    assert api.post(path, json=dict(sample, barcode="0" + code)).status_code == 409
    link = path + "/" + code + "?revision=" + item["revision"]
    new = api.put(link, json=dict(sample, name="New fixture", aliases=[])).json()[
        "item"
    ]
    assert new["created"] == item["created"]
    assert not query("zebrafixture", mode="bm25")["results"]
    assert api.put(link, json=sample).status_code == 409
    assert api.delete(link).status_code == 409
    restarted = Library(app.library.path, app.library.base)
    assert restarted.active.rank("New fixture", "smart")[0]["id"] == code
    assert (
        api.delete(path + "/" + code + "?revision=" + new["revision"]).status_code
        == 200
    )
    assert query(code)["missing_code"] == code
    assert not api.get(path).json()["items"]


@pytest.mark.parametrize(
    "patch",
    [
        {"reviewed": False},
        {"barcode": code[:-1] + "3"},
        {"basis": "serving"},
        {"kcal": 1, "fat": 30},
        {"sugar": None},
        {"fat": 101},
        {"sugar": -1},
        {"name": "!!!"},
    ],
)
def test_validation(api, patch):
    assert api.post(path, json={**sample, **patch}).status_code == 422
    assert not api.get(path).json()["items"]


def test_protection(api):
    assert api.post(path, json=dict(sample, barcode="3017620422003")).status_code == 409
    assert (
        api.post(
            path, json=sample, headers={"Origin": "https://example.org"}
        ).status_code
        == 403
    )
    assert api.post(path, content=b" " * 66000).status_code == 413


def test_duplicate_race(api):
    with ThreadPoolExecutor(2) as workers:
        assert sorted(
            workers.map(lambda _: api.post(path, json=sample).status_code, range(2))
        ) == [201, 409]
    assert len(api.get(path).json()["items"]) == 1


def test_index_failure_rolls_back(api, monkeypatch):
    def fail(*args):
        raise RuntimeError("injected")

    before = app.index
    with monkeypatch.context() as m:
        m.setattr(app.library.base, "extend", fail)
        with pytest.raises(RuntimeError, match="injected"):
            api.post(path, json=sample)
    assert app.index is before
    assert (
        code.zfill(14) not in Library(app.library.path, app.library.base).active.codes
    )


def test_focus_boundary(api):
    data = api.post(
        "/api/query",
        json={"q": "How much sugar in Pepsi?", "context": ["3017620422003"]},
    ).json()
    assert not data["results"] and "search" in data["answer"]
