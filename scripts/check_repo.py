#!/usr/bin/env python3
"""Enforce the repository's zero-dependency static-site rules."""

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from html.parser import HTMLParser
from ipaddress import IPv4Address, IPv4Network
from itertools import takewhile
import os
from pathlib import Path
import re
import subprocess
import sys
import tokenize

from package import load_catalog


FORBIDDEN_NAMES = {
    "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock",
    "pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "poetry.lock",
    "requirements.txt", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock",
    "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
}
FORBIDDEN_NAME_PATTERN = re.compile(r"requirements-.*\.txt|Dockerfile\..*")
TEXT_SUFFIXES = {".md", ".json", ".yml", ".yaml", ".py", ".sh", ".html", ".css", ".js", ".txt"}
PRIVATE_NETWORKS = tuple(map(IPv4Network, (
    "10.0.0." + "0/8",
    "172.16.0." + "0/12",
    "192.168.0." + "0/16",
    "100.64.0." + "0/10",
)))
# Documentation addresses are outside these networks. Dotted numbers with
# adjacent numeric components are not standalone IPv4 candidates.
IPV4_CANDIDATE = re.compile(
    r"(?<![0-9])(?<![0-9]\.)(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9]|\.[0-9])"
)
PEM_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*" + r"PRIVATE KEY-----")
TOKEN = re.compile(r"gh" + r"p_|gh" + r"o_|github" + r"_pat_|AKIA[0-9A-Z]{16}")

WORKFLOW_PAT = re.compile(
    r"""\b(?:secrets\s*(?:\.\s*(?:GH_)?PAT\b|\[\s*['"](?:GH_)?PAT['"]\s*\])"""
    r"|PERSONAL_ACCESS_TOKEN\b)",
    re.IGNORECASE,
)
WORKFLOW_R2 = re.compile(
    r"\b(?:R2_ACCESS_KEY_ID|R2_SECRET_ACCESS_KEY|R2_ACCOUNT_ID|R2_BUCKET|distribute_tag)\b",
    re.IGNORECASE,
)
ARTIFACT_ACTION = re.compile(r"\bactions/(?:upload|download)-artifact(?=[@/\s'\"#]|$)", re.IGNORECASE)
YAML_KEY = re.compile(r"""^(?P<item>\s*-\s+)?\s*(?P<key>['"]?[\w-]+['"]?):(?:[ \t]+|$)(?P<value>.*)$""")
EXTERNAL_ACTION = re.compile(r"[^/\s:@]+(?:/[^/\s@]+)+(?:@.*)?")
PINNED_ACTION = re.compile(r"[^@]+@[0-9a-f]{40}")

EXTERNAL_URL = re.compile(r"^(?:https?://|//)", re.IGNORECASE)
URL_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
CSS_IMPORT = re.compile(r"@import\b", re.IGNORECASE)
CSS_EXTERNAL_URL = re.compile(r"""\burl\(\s*['"]?\s*(?:https?://|//)""", re.IGNORECASE)
JS_SINK = re.compile(
    r"\.\s*(?:innerHTML|outerHTML)\b|\bdocument\s*\.\s*write\s*\(|\beval\s*\(|\bnew\s+Function\s*\("
)


def _repo_files(directory: Path) -> Iterator[Path]:
    for parent, dirs, files in os.walk(directory):
        dirs[:] = [name for name in dirs if name not in {".git", "dist"}]
        for name in files:
            if name != ".git":
                yield Path(parent) / name


def _read_text(path: Path, root: Path, errors: list[str]) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        errors.append(f"{path.relative_to(root)}: cannot read UTF-8 text")
        return None


def check_python_stdlib_only(root: Path) -> list[str]:
    scripts = list((root / "scripts").glob("*.py"))
    siblings = {path.stem for path in scripts}
    allowed = sys.stdlib_module_names | siblings
    errors = []
    for path in scripts:
        rel = path.relative_to(root)
        try:
            with tokenize.open(path) as source:
                tree = ast.parse(source.read(), filename=str(rel))
        except (OSError, SyntaxError, UnicodeError):
            errors.append(f"{rel}: cannot parse Python source")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
                permitted = allowed
            elif isinstance(node, ast.ImportFrom):
                names = [node.module] if node.module else [alias.name for alias in node.names]
                permitted = allowed if node.level == 0 else siblings if node.level == 1 else set()
            else:
                continue
            for name in names:
                if name.split(".", 1)[0] not in permitted:
                    errors.append(f"{rel}:{node.lineno}: non-standard Python import {name!r}")
    return errors


def check_no_forbidden_manifests(root: Path) -> list[str]:
    return [
        f"{path.relative_to(root)}: forbidden dependency manifest or runtime file"
        for path in _repo_files(root)
        if path.name in FORBIDDEN_NAMES or FORBIDDEN_NAME_PATTERN.fullmatch(path.name)
    ]


@dataclass
class _WorkflowEntry:
    line: int
    indent: int
    item: bool
    key: str
    value: str


def _workflow_entries(source: str) -> list[_WorkflowEntry]:
    """Read block-mapping keys without treating shell block scalars as YAML."""
    entries = []
    scalar_indent = None
    for line_no, line in enumerate(source.splitlines(), start=1):
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        if scalar_indent is not None and len(line) - len(stripped) > scalar_indent:
            continue
        scalar_indent = None
        match = YAML_KEY.fullmatch(line)
        if not match:
            continue
        raw = match["value"].strip()
        quoted = re.fullmatch(r"""(?:"([^"]*)"|'([^']*)')(?:\s+#.*)?""", raw)
        if quoted:
            value = quoted[1] if quoted[1] is not None else quoted[2]
        else:
            value = re.split(r"\s+#", raw, maxsplit=1)[0]
            if value.startswith("#"):
                value = ""
            if re.fullmatch(r"[|>][+-]?[1-9]?[+-]?", value):
                scalar_indent = match.start("key")
        entries.append(_WorkflowEntry(
            line_no, match.start("key"), match["item"] is not None,
            match["key"].strip("\"'"), value,
        ))
    return entries


def _mapping_value(entries: list[_WorkflowEntry], index: int, key: str) -> str | None:
    parent = entries[index]
    if parent.value:
        return None
    children = list(takewhile(lambda entry: entry.indent > parent.indent, entries[index + 1:]))
    if not children:
        return None
    matches = [
        entry.value for entry in children
        if entry.indent == children[0].indent and not entry.item and entry.key == key
    ]
    return matches[0] if len(matches) == 1 else None


def _checkout_has_persist_disabled(entries: list[_WorkflowEntry], index: int) -> bool:
    indent = entries[index].indent
    start = index
    while entries[start].indent >= indent and not (entries[start].item and entries[start].indent == indent):
        if start == 0:
            return False
        start -= 1
    if not entries[start].item or entries[start].indent != indent:
        return False
    end = start + 1
    while end < len(entries) and (
        entries[end].indent > indent or (entries[end].indent == indent and not entries[end].item)
    ):
        end += 1
    with_blocks = [i for i in range(start, end) if entries[i].indent == indent and entries[i].key == "with"]
    if len(with_blocks) != 1:
        return False
    value = _mapping_value(entries, with_blocks[0], "persist-credentials")
    return value is not None and value.lower() == "false"


def check_workflows(root: Path) -> list[str]:
    errors = []
    for path in (root / ".github" / "workflows").glob("*"):
        if path.suffix not in {".yml", ".yaml"}:
            continue
        source = _read_text(path, root, errors)
        if source is None:
            continue
        rel = path.relative_to(root)
        for line_no, line in enumerate(source.splitlines(), start=1):
            for pattern, message in (
                (ARTIFACT_ACTION, "Actions artifact upload/download is forbidden"),
                (WORKFLOW_PAT, "personal access token reference is forbidden"),
                (WORKFLOW_R2, "direct R2 distribution reference is forbidden"),
            ):
                if pattern.search(line):
                    errors.append(f"{rel}:{line_no}: {message}")
        entries = _workflow_entries(source)
        permissions = [i for i, entry in enumerate(entries) if entry.indent == 0 and entry.key == "permissions"]
        if len(permissions) != 1 or _mapping_value(entries, permissions[0], "contents") != "read":
            errors.append(f"{rel}: top-level permissions must include contents: read")
        for index, entry in enumerate(entries):
            if entry.key != "uses" or entry.value.startswith(("./", "docker://")):
                continue
            if EXTERNAL_ACTION.fullmatch(entry.value) and not PINNED_ACTION.fullmatch(entry.value):
                errors.append(f"{rel}:{entry.line}: external action must be pinned to a 40-character lowercase commit SHA")
            if entry.value.lower().startswith("actions/checkout@") and not _checkout_has_persist_disabled(entries, index):
                errors.append(f"{rel}:{entry.line}: actions/checkout requires with.persist-credentials: false")
    return errors


def _has_private_ip(line: str) -> bool:
    for match in IPV4_CANDIDATE.finditer(line):
        try:
            address = IPv4Address(match[0])
        except ValueError:
            continue
        if any(address in network for network in PRIVATE_NETWORKS):
            return True
    return False


def check_privacy_and_secrets(root: Path) -> list[str]:
    errors = []
    for path in _repo_files(root):
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        source = _read_text(path, root, errors)
        if source is None:
            continue
        rel = path.relative_to(root)
        for line_no, line in enumerate(source.splitlines(), start=1):
            if PEM_KEY.search(line):
                errors.append(f"{rel}:{line_no}: PEM private key material")
            if TOKEN.search(line):
                errors.append(f"{rel}:{line_no}: credential token prefix")
            if _has_private_ip(line):
                errors.append(f"{rel}:{line_no}: private IPv4 address")
    return errors


class _PageChecks(HTMLParser):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        self.errors: list[str] = []
        self.has_lang = False
        self.has_viewport = False
        self.has_heading = False
        self.inside_heading = False
        self.script_position: tuple[int, int] | None = None
        self.script_has_body = False

    def report(self, message: str, position: tuple[int, int] | None = None) -> None:
        line, offset = position or self.getpos()
        self.errors.append(f"{self.path}:{line}:{offset + 1}: {message}")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # Preserve the first attribute value, as browsers do for duplicates.
        values = dict(reversed(attrs))
        if any(name.startswith("on") for name, _ in attrs):
            self.report("inline event handler is forbidden")
        if tag in {"iframe", "object", "embed"}:
            self.report(f"<{tag}> is forbidden")
        if tag == "html":
            self.has_lang |= bool((values.get("lang") or "").strip())
        elif tag == "meta":
            self.has_viewport |= (values.get("name") or "").strip().lower() == "viewport"
        elif tag == "h1":
            self.inside_heading = True
        elif tag == "img":
            alt = values.get("alt")
            if alt is None or (alt != "" and not alt.strip()):
                self.report('<img> requires descriptive alt text or explicit alt=""')

        if tag in {"script", "img", "source"}:
            url = values.get("src") or ""
        elif tag == "link" and "stylesheet" in (values.get("rel") or "").lower().split():
            url = values.get("href") or ""
        else:
            return
        url = url.translate(str.maketrans("\\", "/", "\t\r\n")).strip()
        external = EXTERNAL_URL.match(url)
        if external:
            self.report(f"external URL on <{tag}> is forbidden")
        if tag == "script":
            self.script_position = self.getpos()
            self.script_has_body = False
            if not external and (not url or url.startswith(("#", "?")) or URL_SCHEME.match(url)):
                self.report("<script> requires a non-empty local src")

    def handle_endtag(self, tag: str) -> None:
        if tag == "h1":
            self.inside_heading = False
        elif tag == "script" and self.script_position is not None:
            if self.script_has_body:
                self.report("inline <script> body is forbidden", self.script_position)
            self.script_position = None

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self.handle_starttag(tag, attrs)
            self.set_cdata_mode(tag)
        else:
            super().handle_startendtag(tag, attrs)

    def handle_data(self, data: str) -> None:
        if data.strip():
            if self.script_position is not None:
                self.script_has_body = True
            elif self.inside_heading:
                self.has_heading = True


def _check_html(path: Path, source: str) -> list[str]:
    parser = _PageChecks(path)
    try:
        parser.feed(source)
        parser.close()
    except AssertionError:
        parser.report("invalid HTML markup")
    if parser.script_position is not None:
        parser.report("unclosed <script> element", parser.script_position)
    for valid, message in (
        (source.lstrip().lower().startswith("<!doctype html>"), "file must start with <!doctype html>"),
        (parser.has_lang, "<html> requires a non-empty lang attribute"),
        (parser.has_viewport, "missing viewport meta tag"),
        (parser.has_heading, "missing <h1> with non-empty text"),
    ):
        if not valid:
            parser.errors.append(f"{path}: {message}")
    return parser.errors


def _check_site_modes(root: Path) -> list[str]:
    if not (root / ".git").exists():
        return []
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-s", "-z", "--", "sites"],
            check=True, capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return ["sites/: cannot read Git index file modes"]
    errors = []
    for record in result.stdout.split(b"\0"):
        if record:
            metadata, name = record.split(b"\t", 1)
            mode = metadata.split()[0].decode("ascii")
            if mode != "100644":
                errors.append(f"{os.fsdecode(name)}: Git file mode {mode} must be 100644")
    return errors


def check_static_sites(root: Path) -> list[str]:
    errors = _check_site_modes(root)
    try:
        _, _, ids = load_catalog(root)
    except (OSError, ValueError, SystemExit):
        errors.append("sites.json: missing or invalid site catalog")
        return errors

    readme = _read_text(root / "README.md", root, errors)
    if readme is not None:
        code_spans = set(re.findall(r"`([^`\r\n]+)`", readme))
        for site_id in set(ids) - code_spans:
            errors.append(f"README.md: missing site ID `{site_id}`")
        for site_id in set(re.findall(r"`sites/([^`/\s]+)/index\.html`", readme)) - set(ids):
            errors.append(f"README.md: stale site entry `sites/{site_id}/index.html`")

    for site_id in ids:
        site_dir = root / "sites" / site_id
        for name in ("index.html", "en/index.html"):
            entry = site_dir / name
            if not entry.is_file():
                errors.append(f"{entry.relative_to(root)}: missing bilingual entry page")
        for path in site_dir.rglob("*"):
            suffix = path.suffix.lower()
            if suffix not in {".html", ".css", ".js"} or not path.is_file():
                continue
            source = _read_text(path, root, errors)
            if source is None:
                continue
            rel = path.relative_to(root)
            if suffix == ".html":
                errors.extend(_check_html(rel, source))
            elif suffix == ".css":
                css = CSS_COMMENT.sub("", source)
                if CSS_IMPORT.search(css):
                    errors.append(f"{rel}: CSS @import is forbidden")
                if CSS_EXTERNAL_URL.search(css):
                    errors.append(f"{rel}: external CSS url() is forbidden")
            elif JS_SINK.search(source):
                errors.append(f"{rel}: unsafe JavaScript DOM/code sink")
    return errors


def check_repo(root: Path) -> list[str]:
    errors = set()
    for check in (
        check_python_stdlib_only, check_no_forbidden_manifests, check_workflows,
        check_privacy_and_secrets, check_static_sites,
    ):
        errors.update(check(root))
    return sorted(errors)


def main() -> None:
    errors = check_repo(Path(__file__).resolve().parents[1])
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
