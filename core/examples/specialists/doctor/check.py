"""Check that the Doctor interface can produce the expected structured result."""

from __future__ import annotations

import json
from pathlib import Path


def main() -> None:
    """Check that the bundled schema retains each triage field."""
    schema = json.loads(Path(__file__).with_name("report.schema.json").read_text(encoding="utf-8"))
    required = {
        "summary",
        "expected",
        "actual",
        "impact",
        "evidence",
        "gaps",
        "classification",
        "basis",
        "proposed_fix",
        "verification",
    }
    if set(schema["required"]) != required or schema["properties"].keys() != required:
        raise ValueError("Doctor's report schema does not declare the required investigation fields")


if __name__ == "__main__":
    main()
