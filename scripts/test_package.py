#!/usr/bin/env python3
"""Unit tests for scripts/package.py using Python stdlib unittest only."""
import hashlib
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

import package


def _write_minimal_repo(root: Path, *, sites: list[dict] | None = None, default_site: str = "demo") -> None:
    (root / "version.txt").write_text("0.1.0\n", encoding="utf-8")
    (root / "LICENSE").write_text("Apache-2.0\n", encoding="utf-8")
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")
    if sites is None:
        sites = [
            {
                "id": "demo",
                "name": {"en": "Demo Site", "zh-CN": "示例站"},
                "description": {"en": "Demo description", "zh-CN": "示例说明"},
                "entry": "index.html",
            }
        ]
    (root / "sites.json").write_text(
        json.dumps({"schemaVersion": 1, "defaultSite": default_site, "sites": sites}, indent=2),
        encoding="utf-8",
    )
    site_dir = root / "sites" / "demo"
    (site_dir / "assets").mkdir(parents=True, exist_ok=True)
    (site_dir / "en").mkdir(parents=True, exist_ok=True)
    (site_dir / "assets" / "style.css").write_text("body { color: #111; }\n", encoding="utf-8")
    (site_dir / "assets" / "mark.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>\n", encoding="utf-8")
    (site_dir / "index.html").write_text(
        "<!doctype html><link rel='stylesheet' href='assets/style.css'>"
        "<a href='en/index.html#top'>EN</a><a href='en/'>EN dir</a>"
        "<a href='en/.'>EN dot</a><a href='#section'>Jump</a>"
        "<a href='https://example.com'>Ext</a><img src='assets/mark.svg'>",
        encoding="utf-8",
    )
    (site_dir / "en" / "index.html").write_text(
        "<!doctype html><link rel='stylesheet' href='../assets/style.css'>"
        "<a href='../index.html'>ZH</a><a href='../'>Root</a>",
        encoding="utf-8",
    )


class PackageTests(unittest.TestCase):
    def test_build_bundle_valid_and_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(root)
            name1, sha1 = package.build_bundle(root)
            name2, sha2 = package.build_bundle(root)
            self.assertEqual(name1, "sites-v0.1.0.tar.gz")
            self.assertEqual(sha1, sha2)

            archive_path = root / "dist" / name1
            self.assertEqual(hashlib.sha256(archive_path.read_bytes()).hexdigest(), sha1)
            release = json.loads((root / "dist" / "release.json").read_text(encoding="utf-8"))
            self.assertEqual(release, {"version": "0.1.0", "archives": {name1: sha1}})

            with tarfile.open(archive_path, "r:gz") as tf:
                names = {m.name for m in tf.getmembers()}
                self.assertIn("manifest.json", names)
                self.assertIn("sites.json", names)
                self.assertIn("sites/demo/index.html", names)
                self.assertIn("sites/demo/en/index.html", names)

    def test_rejects_invalid_site_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(
                root,
                sites=[
                    {
                        "id": "Bad_Site",
                        "name": {"en": "Bad", "zh-CN": "错"},
                        "description": {"en": "Bad", "zh-CN": "错"},
                        "entry": "index.html",
                    }
                ],
                default_site="Bad_Site",
            )
            with self.assertRaises(SystemExit) as ctx:
                package.build_bundle(root)
            self.assertIn("invalid site entry", str(ctx.exception))

    def test_rejects_undeclared_site_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(root)
            extra = root / "sites" / "unlisted"
            extra.mkdir(parents=True)
            (extra / "index.html").write_text("<h1>Hi</h1>", encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                package.build_bundle(root)
            self.assertIn("must match sites.json", str(ctx.exception))

    def test_rejects_missing_index_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(root)
            (root / "sites" / "demo" / "index.html").unlink()
            with self.assertRaises(SystemExit) as ctx:
                package.build_bundle(root)
            self.assertIn("missing index.html", str(ctx.exception))

    def test_rejects_symlink_inside_site(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(root)
            (root / "sites" / "demo" / "assets" / "link.css").symlink_to("style.css")
            with self.assertRaises(SystemExit) as ctx:
                package.build_bundle(root)
            self.assertIn("symbolic links", str(ctx.exception))

    def test_rejects_forbidden_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(root)
            (root / "sites" / "demo" / "run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                package.build_bundle(root)
            self.assertIn("unexpected site member", str(ctx.exception))

    def test_rejects_broken_relative_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(root)
            (root / "sites" / "demo" / "index.html").write_text(
                "<a href='missing.html'>Broken</a>", encoding="utf-8"
            )
            with self.assertRaises(SystemExit) as ctx:
                package.build_bundle(root)
            self.assertIn("broken relative link", str(ctx.exception))

    def test_rejects_path_escape_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(root)
            (root / "sites" / "demo" / "en" / "index.html").write_text(
                "<a href='../../README.md'>Escape</a>", encoding="utf-8"
            )
            with self.assertRaises(SystemExit) as ctx:
                package.build_bundle(root)
            self.assertIn("link escapes site root", str(ctx.exception))

    def test_rejects_encoded_path_escape_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_minimal_repo(root)
            (root / "sites" / "demo" / "en" / "index.html").write_text(
                "<a href='%2e%2e/%2e%2e/README.md'>Escape</a>", encoding="utf-8"
            )
            with self.assertRaises(SystemExit) as ctx:
                package.build_bundle(root)
            self.assertIn("link escapes site root", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
