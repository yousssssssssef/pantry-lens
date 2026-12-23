import pytest
from field_study import study
from retrieval import ROOT


def test_basket(tmp_path):
    img = ROOT / "static/samples/barcode.png"
    path = tmp_path / "basket.csv"
    # Deliberate mismatch on row two tests the wrong-read denominator.
    path.write_text(f"printed_code,photo\n3017620422003,{img}\n5000159461122,{img}\n")
    results = study(path)
    assert (
        results["catalog_coverage"]
        == results["decode_rate"]
        == results["end_to_end"]
        == 0.5
    )
    assert results["wrong_reads"] == 1 and results["coverage_after_correct_decode"] == 1
    path.write_text(f"printed_code,photo\n3017620422003,{img}\n3017620422003,{img}\n")
    with pytest.raises(ValueError):
        study(path)
