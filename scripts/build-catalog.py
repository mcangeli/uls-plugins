#!/usr/bin/env python3
"""Publish plugin-owned static preview assets without importing plugin code."""
import argparse
import base64
import json
from pathlib import Path
import struct
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def build(root=ROOT):
    legacy = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
    entries = []
    for entry in legacy["plugins"]:
        folder = root / "plugins" / entry["id"]
        manifest = tomllib.loads((folder / "uls-plugin.toml").read_text(encoding="utf-8"))
        assert manifest["id"] == entry["id"] and manifest["version"] == entry["version"]
        meta = json.loads((folder / "preview.json").read_text(encoding="utf-8"))
        assert set(meta) == {"category", "version", "label"} and meta["version"] == entry["version"]
        assert meta["category"] in {"Animation", "Entertainment", "Productivity", "Seasonal", "Sports", "Travel", "Other"}
        assert isinstance(meta["label"], str) and 0 < len(meta["label"]) <= 120
        image = (folder / "preview.png").read_bytes()
        assert 33 <= len(image) <= 9000 and image[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        assert struct.unpack(">IIBBBBB", image[16:29]) == (64, 32, 8, 2, 0, 0, 0)
        info = dict(meta, api_version=manifest["api_version"], png=base64.b64encode(image).decode("ascii"))
        entries.append(dict(entry, presentation=info))
    payload = json.dumps({"schema_version": 2, "plugins": entries}, indent=2) + "\n"
    assert len(payload.encode("utf-8")) <= 262144
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the published catalog is stale")
    args = parser.parse_args()
    destination = ROOT / "catalog-v2.json"
    data = build()
    if args.check:
        if not destination.is_file() or destination.read_text(encoding="utf-8") != data:
            raise SystemExit("Run python3 scripts/build-catalog.py and commit the updated catalog")
    else:
        destination.write_text(data, encoding="utf-8")
