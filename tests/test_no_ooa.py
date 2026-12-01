"""'OOA' (out of area) is no longer a value of the data: nothing names it."""

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def test_no_out_of_area_code_is_mentioned():
    found = [f"{p.relative_to(SRC)}:{n}"
             for p in SRC.rglob("*.py")
             for n, line in enumerate(p.read_text().splitlines(), 1)
             if re.search(r"\bOOA\b|out_of_area|out of area", line)]
    assert not found
