#!/usr/bin/env python3
"""Build immutable multi-site static bundle; no third-party Python dependency."""
import gzip
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import posixpath
import re
import tarfile
from urllib.parse import unquote, urlsplit

SITE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
SITE_MEMBER_PATTERN = re.compile(
    r"^(?:[a-z0-9][a-z0-9._-]*/)*[a-z0-9][a-z0-9._-]*\.(?:html|css|js|jpg|jpeg|png|webp|svg|woff2|ico)$"
)
MAX_SITE_COUNT = 32
MAX_TOTAL_FILES = 2048
MAX_TOTAL_BYTES = 128 * 1024 * 1024


class _LinkExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for attr, value in attrs:
            if attr in ("href", "src") and value is not None:
                self.refs.append(value)


def verify_relative_links(site_id: str, site_files: dict[str, bytes]) -> None:
    """Ensure every local href/src in HTML files stays within sites/<site_id>/ and exists."""
    for rel_html, raw_bytes in sorted(site_files.items()):
        if not rel_html.endswith(".html"):
            continue
        parser = _LinkExtractor()
        parser.feed(raw_bytes.decode("utf-8"))
        parser.close()
        html_dir = posixpath.dirname(rel_html)
        for raw_ref in parser.refs:
            ref = raw_ref.strip()
            if not ref:
                continue
            parsed = urlsplit(ref)
            if parsed.scheme or parsed.netloc:
                continue
            path = unquote(parsed.path)
            if not path:
                continue
            is_dir_ref = path.endswith(("/", "/.", "/..")) or path in (".", "..")
            if path.startswith("/"):
                base = path.lstrip("/")
                normalized = posixpath.normpath(base) if base else "."
            else:
                joined = posixpath.join(html_dir, path) if html_dir else path
                normalized = posixpath.normpath(joined)
            if normalized == ".." or normalized.startswith("../"):
                raise SystemExit(
                    f"link escapes site root in sites/{site_id}/{rel_html}: {raw_ref}"
                )
            if normalized == ".":
                candidate = "index.html"
            elif is_dir_ref:
                candidate = f"{normalized}/index.html"
            else:
                candidate = normalized
            if candidate not in site_files:
                raise SystemExit(
                    f"broken relative link in sites/{site_id}/{rel_html}: {raw_ref} -> {candidate}"
                )


def load_catalog(root: Path) -> tuple[bytes, str, list[str]]:
    catalog_path = root / "sites.json"
    if catalog_path.is_symlink() or not catalog_path.is_file():
        raise SystemExit("sites.json is missing or invalid")
    raw = catalog_path.read_bytes()
    if not 0 < len(raw) <= 65536:
        raise SystemExit("sites.json size is out of bounds")
    data = json.loads(raw.decode("utf-8"))
    if (
        not isinstance(data, dict)
        or set(data.keys()) != {"schemaVersion", "defaultSite", "sites"}
        or data["schemaVersion"] != 1
        or not isinstance(data["sites"], list)
        or not 1 <= len(data["sites"]) <= MAX_SITE_COUNT
    ):
        raise SystemExit("invalid sites.json structure")
    ids: list[str] = []
    seen: set[str] = set()
    for entry in data["sites"]:
        if (
            not isinstance(entry, dict)
            or set(entry.keys()) != {"id", "name", "description", "entry"}
            or not isinstance(entry["id"], str)
            or not SITE_ID_PATTERN.fullmatch(entry["id"])
            or entry["id"] in seen
            or entry["entry"] != "index.html"
        ):
            raise SystemExit("invalid site entry in sites.json")
        for field in ("name", "description"):
            localized = entry[field]
            if (
                not isinstance(localized, dict)
                or set(localized.keys()) != {"en", "zh-CN"}
                or any(not isinstance(v, str) or not v.strip() for v in localized.values())
            ):
                raise SystemExit(f"invalid {field} in sites.json for {entry['id']}")
        seen.add(entry["id"])
        ids.append(entry["id"])
    default_site = data["defaultSite"]
    if not isinstance(default_site, str) or default_site not in seen:
        raise SystemExit("defaultSite must reference a declared site")
    return raw, default_site, ids


def write_package(out: Path, name: str, payload: dict[str, bytes]) -> tuple[str, str]:
    manifest = {
        "files": [
            {"path": path, "sha256": hashlib.sha256(content).hexdigest(), "executable": False}
            for path, content in sorted(payload.items())
        ]
    }
    archive_path = out / name
    with archive_path.open("wb") as destination:
        with gzip.GzipFile(filename="", mode="wb", fileobj=destination, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                content_files = {
                    **payload,
                    "manifest.json": json.dumps(manifest, separators=(",", ":")).encode(),
                }
                for path, content in sorted(content_files.items()):
                    entry = tarfile.TarInfo(path)
                    entry.size = len(content)
                    entry.mode = 0o644
                    archive.addfile(entry, io.BytesIO(content))
    return name, hashlib.sha256(archive_path.read_bytes()).hexdigest()


def build_bundle(root: Path) -> tuple[str, str]:
    version = (root / "version.txt").read_text().strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-alpha\.[0-9]+)?", version):
        raise SystemExit("invalid release version")

    sites_json_bytes, _, declared_ids = load_catalog(root)
    sites_root = root / "sites"
    if sites_root.is_symlink() or not sites_root.is_dir():
        raise SystemExit("sites directory is missing")
    disk_dirs: set[str] = set()
    for child in sorted(sites_root.iterdir()):
        if child.is_symlink() or not child.is_dir():
            raise SystemExit("unexpected entry under sites/: " + child.name)
        disk_dirs.add(child.name)
    if disk_dirs != set(declared_ids):
        raise SystemExit("sites/ directories must match sites.json declarations")

    static_files: dict[str, bytes] = {
        "LICENSE": (root / "LICENSE").read_bytes(),
        "README.md": (root / "README.md").read_bytes(),
        "sites.json": sites_json_bytes,
    }
    total_files = 0
    total_bytes = 0
    for site_id in declared_ids:
        site_dir = sites_root / site_id
        site_files: dict[str, bytes] = {}
        for file in sorted(site_dir.rglob("*")):
            if file.is_symlink():
                raise SystemExit("sites cannot contain symbolic links")
            if file.is_dir():
                continue
            rel = file.relative_to(site_dir).as_posix()
            if not file.is_file() or not SITE_MEMBER_PATTERN.fullmatch(rel):
                raise SystemExit(f"unexpected site member: sites/{site_id}/{rel}")
            data = file.read_bytes()
            if rel.endswith(".html"):
                data.decode("utf-8")
            total_files += 1
            total_bytes += len(data)
            if total_files > MAX_TOTAL_FILES or total_bytes > MAX_TOTAL_BYTES:
                raise SystemExit("site bundle exceeds static file or byte budget")
            site_files[rel] = data
            static_files[f"sites/{site_id}/{rel}"] = data
        if "index.html" not in site_files:
            raise SystemExit(f"missing index.html for site: {site_id}")
        verify_relative_links(site_id, site_files)

    out = root / "dist"
    out.mkdir(exist_ok=True)
    archive_name, archive_sha = write_package(out, f"sites-v{version}.tar.gz", static_files)
    archives = {archive_name: archive_sha}
    (out / "SHA256SUMS").write_text(f"{archive_sha}  {archive_name}\n")
    (out / "release.json").write_text(
        json.dumps({"version": version, "archives": archives}, indent=2) + "\n"
    )
    return archive_name, archive_sha


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    build_bundle(root)


if __name__ == "__main__":
    main()
