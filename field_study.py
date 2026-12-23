"""Offline evaluation against an independently transcribed shopping basket."""

import argparse
import csv
import json
from pathlib import Path
from catalog import valid
from vision import analyze
from retrieval import ROOT


def study(path):
    codes = {
        r["barcode"].zfill(14)
        for r in json.loads((ROOT / "data/products.json").read_text())
    }
    seen = set()
    trials = []
    with path.open(encoding="utf-8-sig", newline="") as fp:
        for row in csv.DictReader(fp):
            code = row["printed_code"].strip()
            if not valid(code) or code.zfill(14) in seen:
                raise ValueError(
                    f"Invalid or duplicate printed code {code!r}. Use one primary photograph per distinct product."
                )
            key = code.zfill(14)
            seen.add(key)
            raw = (path.parent / row["photo"]).read_bytes()
            try:
                scanned = analyze(raw)["barcode"]
            except ValueError:
                scanned = None
            ok = bool(scanned and scanned.zfill(14) == key)
            trials.append(
                dict(
                    printed=code,
                    scanned=scanned,
                    correct_decode=ok,
                    in_catalog=key in codes,
                    identified=ok and key in codes,
                )
            )
    if not trials:
        raise ValueError("No samples yet. Add a printed code and image path per row.")
    n = len(trials)
    correct = sum(t["correct_decode"] for t in trials)
    identified = sum(t["identified"] for t in trials)
    return dict(
        n=n,
        decode_rate=correct / n,
        catalog_coverage=sum(t["in_catalog"] for t in trials) / n,
        coverage_after_correct_decode=identified / correct if correct else None,
        end_to_end=identified / n,
        wrong_reads=sum(bool(t["scanned"]) and not t["correct_decode"] for t in trials),
        trials=trials,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    print(json.dumps(study(parser.parse_args().manifest), indent=2))
