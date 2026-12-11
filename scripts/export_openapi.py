"""Write the API's OpenAPI schema to web/openapi.json (input for the typed client)."""

from __future__ import annotations

import json
from pathlib import Path

from kg.api.app import create_app

out = Path(__file__).resolve().parents[1] / "web" / "openapi.json"
out.write_text(json.dumps(create_app().openapi(), indent=2), encoding="utf-8")
print(out)
