from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_UP
from fastapi.testclient import TestClient
import pytest
import app
from dialogue import respond, amount
from evaluate import metrics
from retrieval import ROOT

client = TestClient(app.app)
index = app.library.active
code = "3017620422003"


def ask(q, **kwargs):
    response = client.post("/api/query", json={"q": q, **kwargs})
    assert response.status_code == 200, response.text
    return response.json()


def test_barcode_and_unknown():
    assert ask("0" + code)["context"] == [code]
    assert not ask(code[:-1] + "4")["results"]
    assert "missing_code" not in ask("00000000")
    assert ask("5000159461122")["missing_code"] == "5000159461122"
    assert not ask("unicorn paint")["results"]


def test_scan_and_followups():
    scan = client.post(
        "/api/scan",
        files={"file": ("b.png", (ROOT / "static/samples/barcode.png").read_bytes())},
    ).json()
    ctx = ask(scan["barcode"])["context"]
    assert ctx == [code]
    answer = ask("How much sugar in 15 g?", context=ctx)["answer"]
    assert "80.85 kcal" in answer and "8.45 g total sugars" in answer
    assert "HAZELNUTS" in ask("Ingredients", context=ctx)["answer"]
    assert "Use a positive" in ask("15 ml", context=ctx)["answer"]
    assert "Use a positive" in ask("-15 g", context=ctx)["answer"]
    assert "cannot verify" in ask("is it safe?", context=ctx)["answer"]


def test_all_numeric_fields():
    for row in index.rows:
        for field in ("kcal", "fat", "protein", "sugar"):
            value = amount(row, field, 0.15)
            if row[field] is None:
                assert value == "unknown"
            else:
                assert Decimal(value.split()[0]) == (
                    Decimal(str(row[field])) * 15 / 100
                ).quantize(Decimal("0.01"), ROUND_HALF_UP)


@pytest.mark.parametrize(
    "goal,key,direction",
    [
        ("Less sugar", "sugar", 1),
        ("More protein", "protein", -1),
        ("Fewer calories", "kcal", 1),
    ],
)
def test_alternatives(goal, key, direction):
    result = ask(goal, context=[code])
    assert result["context"] == [code] and result["results"]
    for row in result["results"]:
        assert row["basis"] == "100g" and row["category"] == "spreads"
        assert direction * row[key] < direction * index.by_id[code][key]


def test_filters():
    rows = ask(
        "peanut butter",
        filters=dict(min_protein=15, max_sugar=10, max_kcal=700, exclude="milk"),
    )["results"]
    assert rows
    for r in rows:
        assert r["protein"] >= 15 and r["sugar"] <= 10 and r["kcal"] <= 700
        assert r["ingredients"] and "milk" not in r["ingredients"].lower()
    assert not ask("", filters={"brand": "no-such-brand"})["results"]


def test_compare():
    other = next(r["id"] for r in index.rows if r["basis"] == "100ml")
    assert "Different units" in ask(f"compare:{code},{other}")["answer"]
    assert len(ask("compare with peanut butter", context=[code])["results"]) == 2


def test_validation():
    for body in [
        {"q": "a" * 301},
        {"mode": "random", "q": "a"},
        {"q": "a", "filters": {"max_kcal": -1}},
    ]:
        assert client.post("/api/query", json=body).status_code == 422
    assert (
        client.post("/api/scan", files={"file": ("bad.jpg", b"bad")}).status_code == 422
    )
    assert (
        client.post("/api/lookup", json={"code": "http://invalid"}).status_code == 422
    )


def test_live_isolated(monkeypatch):
    missing = "5000159461122"
    monkeypatch.setattr(index, "by_id", index.by_id.copy())
    monkeypatch.setattr(index, "codes", index.codes.copy())
    monkeypatch.setattr(
        app, "fetch", lambda c: dict(index.rows[0], id=c, barcode=c, live=True)
    )
    assert ask(missing)["results"] == []
    assert client.post("/api/lookup", json={"code": missing}).json()["results"][0][
        "live"
    ]
    assert ask(missing)["context"] == [missing]
    assert all(r["id"] != missing for r in index.rows)


def test_repeatability():
    queries = ["peanut butter", "نوتيلا", "milk", "aquafinna water"]

    def ids(q):
        return respond(index, q)["context"]

    expected = list(map(ids, queries))
    assert all(expected)
    with ThreadPoolExecutor(6) as pool:
        assert list(pool.map(ids, queries * 10)) == expected * 10


def test_metrics():
    s = metrics(["x", "a"], {"a": 2, "b": 1})
    assert s["P5"] == 0.2 and s["R5"] == 0.5 and s["MRR"] == 0.5 and s["Top1"] == 0
    assert metrics(["a", "b"], {"a": 2, "b": 1})["nDCG"] == 1


def test_scan_returns_the_product_in_one_trip():
    raw = (ROOT / "static/samples/barcode.png").read_bytes()
    reply = client.post("/api/scan", files={"file": ("b.png", raw)}).json()
    assert reply["product"]["context"] == [code]
    assert reply["regions"][0]["key"] == "barcode"
    raw = (ROOT / "static/samples/label.png").read_bytes()
    reply = client.post("/api/scan?mode=label", files={"file": ("l.png", raw)}).json()
    assert reply["fields"]["protein"] == 11 and reply["levels"]["sugar"] == "low"


def test_suggestions_and_headers():
    items = client.get("/api/suggest", params={"q": "nutel"}).json()["items"]
    assert any("Nutella" in i["name"] for i in items)
    assert client.get("/api/suggest", params={"q": "1"}).json()["items"] == []
    page = client.get("/")
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    assert client.post(
        "/api/query", json={"q": "milk"}, headers={"origin": "https://evil.example"}
    ).status_code == 403


def test_photo_proxy_rejects_unknown_codes(monkeypatch):
    def refuse(*_):
        raise OSError

    monkeypatch.setattr(app.online, "photo", refuse)
    assert client.get("/api/photo/3017620422004/front").status_code == 404
    assert client.get(f"/api/photo/{code}/front").status_code == 404
    assert client.get(f"/api/photo/{code}/secret").status_code == 422


@pytest.mark.parametrize(
    "question,expected",
    [
        ("How much salt?", "Salt:"),
        ("0.5 kg", "500 g"),
        ("1 oz", "28.3495 g"),
        ("contains milk", "appears in the recorded"),
        ("contains fish", "does not prove absence"),
    ],
)
def test_questions(question, expected):
    assert expected in ask(question, context=[code])["answer"]
