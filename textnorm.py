"""Text normalization shared by indexing and queries."""

import re
import unicodedata


def normalize(text):
    text = unicodedata.normalize("NFKD", text.casefold()).translate(
        str.maketrans("ةى", "هي")
    )
    return " ".join(
        re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c)))
    )
