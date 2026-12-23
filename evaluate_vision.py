"""Small development-set probe. Fetches four public images only when run explicitly."""
import hashlib
import subprocess

from vision import analyze

# Open Food Facts contributors. Human transcription from these exact photographs.
DRINK = dict(basis="100ml", kcal=42, fat=0, sugar=10.6, protein=0)
CASES = [
    ("544/900/000/0996/nutrition_en.1173", "8a5b6cc6554736a3ef7189b02efacf3ad97b66c1cc88f1e41d2da6e10dec37be", DRINK),
    ("500/011/263/7922/nutrition_en.42", "9faad54abae1dc9088262161d80f09c601d348287a6e69f49a0eb18a43124d86", DRINK),
    ("500/015/946/1122/nutrition_en.263", "404ecffb731ce029e8b9e7ba6d40f48494686e3a57a45140e94a5b6208cb1238",
     dict(basis="100g", kcal=481, fat=22.5, sugar=51.8, protein=8.6)),
    ("301/762/042/2003/nutrition_en.822", "d11697b644b631a42611b8195dd966b25515ed7d7b3edef4622e830313e46b6d", {}),
]


def main():
    correct = returned = total = 0
    for path, digest, expected in CASES:
        url = f"https://images.openfoodfacts.org/images/products/{path}.full.jpg"
        data = subprocess.check_output([
            "curl", "-fsSL", "--retry", "2", "--max-time", "30",
            "--max-filesize", str(12 * 1024 * 1024),
            "-A", "AcademicFoodIR/1.0 (local image benchmark)", url])
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Image changed at {url}. Review the reference before scoring.")
        fields = analyze(data)["fields"]
        print(path, fields)
        for key in ("kcal", "fat", "sugar", "protein"):
            total += key in expected
            returned += key in fields
            correct += key in fields and fields[key] == expected.get(key) and fields["basis"] == expected.get("basis")
    print(f"{correct} correct, {returned} emitted, {total} reference values")


if __name__ == "__main__":
    main()
