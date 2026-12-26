"""Export FastAPI OpenAPI 3.1 schema to `openapi.json` without connecting to a database."""

from __future__ import annotations

import json
from pathlib import Path

from app.main import app


def export_openapi(output_path: Path | None = None) -> Path:
    target = output_path or (Path(__file__).resolve().parents[1] / "openapi.json")
    schema = app.openapi()
    target.write_text(json.dumps(schema, indent=2), encoding="utf-8")
    return target


if __name__ == "__main__":
    path = export_openapi()
    print(f"Exported OpenAPI schema to {path}")
