#!/usr/bin/env python3
"""Enforce the repository's zero-dependency static-site rules."""

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from ipaddress import IPv4Address, IPv4Network
from itertools import takewhile
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tokenize
from urllib.parse import unquote
from xml.etree import ElementTree

from package import load_catalog


FORBIDDEN_NAMES = {
    "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock",
    "pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "poetry.lock",
    "requirements.txt", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock",
    "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
}
FORBIDDEN_NAME_PATTERN = re.compile(r"requirements-.*\.txt|Dockerfile\..*")
TEXT_SUFFIXES = {".md", ".json", ".yml", ".yaml", ".py", ".sh", ".html", ".css", ".js", ".svg", ".txt"}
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
URL_NORMALIZATION = str.maketrans("\\", "/", "\t\r\n")
LINK_RESOURCE_RELATIONS = {
    "apple-touch-icon", "apple-touch-icon-precomposed", "apple-touch-startup-image",
    "compression-dictionary", "dns-prefetch", "icon", "import", "manifest", "mask-icon",
    "modulepreload", "pingback", "preconnect", "prefetch", "preload", "prerender",
    "serviceworker", "stylesheet", "subresource",
}
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
CSS_IMPORT = re.compile(r"@import\b", re.IGNORECASE)
CSS_EXTERNAL_URL = re.compile(r"""\burl\(\s*['"]?\s*(?:https?://|//)""", re.IGNORECASE)
CSS_KEYFRAMES = re.compile(r"@keyframes\b", re.IGNORECASE)
CSS_MOTION = re.compile(
    r"(?:^|(?<=[;{]))\s*(?:transition(?:-duration)?|animation(?:-name)?)\s*:\s*([^;}]+)",
    re.IGNORECASE,
)
CSS_NONE = re.compile(r"none(?:\s*!\s*important)?", re.IGNORECASE)
CSS_REDUCED_MOTION = re.compile(
    r"@media\b[^{};]*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)[^{};]*\{", re.IGNORECASE,
)
JS_SINK = re.compile(
    r"(?:\.|\?\.) (?:innerHTML|outerHTML)(?= |$)"
    r"|(?:^| )(?:insertAdjacentHTML|eval|Function) (?:\?\. )?\("
    r"|(?:^| )document (?:\.|\?\.) write(?:ln)? (?:\?\. )?\("
)
JS_LEXEME = re.compile(
    r"""(?P<space>\s+)|(?P<comment>//[^\r\n]*|/\*[\s\S]*?\*/)"""
    r"""|(?P<literal>"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*')"""
    r"""|(?P<word>[\w$]+)|\?\.|=>|\.\.\.|[^\s]"""
)
JS_TEMPLATE_PART = re.compile(r"(?:\\[\s\S]|[^\\$\x60]|\$(?!\{))*(?:(?P<interpolation>\$\{)|\x60|$)")
JS_REGEX = re.compile(r"/(?:\\[^\r\n]|\[(?:\\[^\r\n]|[^\]\\\r\n])*\]|[^/\\[\r\n])+/[a-z]*")
JS_GROUP_ENDS = {"(": ")", "[": "]", "{": "}"}
JS_EXPRESSION_PREFIXES = {
    "=", "(", "[", ",", ":", "?", "!", "&", "|", ";", "=>", "return", "throw", "case",
}
JS_CONTROL_HEADERS = {"if", "for", "while", "switch", "with", "catch", "await"}
JS_LINE_BREAK = re.compile(r"[\r\n\u2028\u2029]")
ARIA_LABEL_ATTRIBUTES = ("aria-labelledby", "aria-describedby")


def _repo_files(directory: Path) -> Iterator[Path]:
    for parent, dirs, files in os.walk(directory):
        current = Path(parent)
        dirs[:] = [name for name in dirs if name != ".git" and not (current == directory and name == "dist")]
        for name in files:
            if name != ".git":
                yield current / name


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


def _srcset_urls(srcset: str) -> Iterator[str]:
    while srcset := srcset.lstrip(" \t\r\n\f,"):
        url, *rest = srcset.split(maxsplit=1)
        yield url.rstrip(",")
        srcset = rest[0] if rest else ""
        # Commas within a URL (including data URLs) are part of that URL.
        # After a descriptor, the next comma starts a new candidate.
        if not url.endswith(","):
            srcset = srcset.partition(",")[2]


class _PageChecks(HTMLParser):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        self.errors: list[str] = []
        self.ids: set[str] = set()
        self.id_references: list[tuple[str, str, tuple[int, int]]] = []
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
        if element_id := values.get("id"):
            self.ids.add(element_id)
        href = (values.get("href") or "").strip()
        if href.startswith("#") and len(href) > 1:
            self.id_references.append(("href", unquote(href[1:]), self.getpos()))
        for name in (*ARIA_LABEL_ATTRIBUTES, "aria-controls"):
            for reference in (values.get(name) or "").split():
                self.id_references.append((name, reference, self.getpos()))

        if any(name.startswith("on") for name, _ in attrs):
            self.report("inline event handler is forbidden")
        if tag in {"iframe", "object", "embed", "style"}:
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
        elif tag == "link" and LINK_RESOURCE_RELATIONS.intersection((values.get("rel") or "").lower().split()):
            url = values.get("href") or ""
        else:
            return
        url = url.translate(URL_NORMALIZATION).strip()
        external = EXTERNAL_URL.match(url)
        if external:
            self.report(f"external URL on <{tag}> is forbidden")
        if tag in {"img", "source"} and any(
            EXTERNAL_URL.match(candidate.translate(URL_NORMALIZATION).strip())
            for candidate in _srcset_urls(values.get("srcset") or "")
        ):
            self.report(f"external URL in <{tag}> srcset is forbidden")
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
    for attribute, target, position in parser.id_references:
        if target not in parser.ids:
            parser.report(f"{attribute} references missing ID {target!r}", position)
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


def _check_svg(path: Path, source: str) -> list[str]:
    try:
        svg = ElementTree.fromstring(source)
    except ElementTree.ParseError as error:
        return [f"{path}: invalid SVG XML ({error})"]
    if svg.tag.rsplit("}", 1)[-1] != "svg":
        return [f"{path}: root element must be <svg>"]

    errors = []
    if not svg.get("viewBox", "").strip():
        errors.append(f"{path}: SVG requires a non-empty viewBox")
    ids = {element.get("id") for element in svg.iter() if element.get("id")}
    for element in svg.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag.lower() in {"script", "foreignobject", "style"}:
            errors.append(f"{path}: SVG <{tag}> is forbidden")
        for name, value in element.attrib.items():
            attribute = name.rsplit("}", 1)[-1].lower()
            if attribute.startswith("on"):
                errors.append(f"{path}: SVG inline event handler {attribute!r} is forbidden")
            if attribute == "href" and EXTERNAL_URL.match(value.translate(URL_NORMALIZATION).strip()):
                errors.append(f"{path}: external SVG href on <{tag}> is forbidden")
        for attribute in ARIA_LABEL_ATTRIBUTES:
            for target in element.get(attribute, "").split():
                if target not in ids:
                    errors.append(f"{path}: {attribute} references missing ID {target!r}")
    for svg_filter in svg.findall(".//{*}filter"):
        turbulence = svg_filter.find(".//{*}feTurbulence")
        saturation = svg_filter.find(".//{*}feColorMatrix[@type='saturate']")
        if turbulence is not None and saturation is None:
            name = svg_filter.get("id", "(unnamed)")
            errors.append(f"{path}: filter {name!r} uses feTurbulence without feColorMatrix type=\"saturate\"")
    return errors


def _check_css(path: Path, source: str) -> list[str]:
    css = CSS_COMMENT.sub("", source)
    errors = []
    if CSS_IMPORT.search(css):
        errors.append(f"{path}: CSS @import is forbidden")
    if CSS_EXTERNAL_URL.search(css):
        errors.append(f"{path}: external CSS url() is forbidden")
    motion = CSS_KEYFRAMES.search(css) or any(
        value.strip() and not CSS_NONE.fullmatch(value.strip())
        for value in CSS_MOTION.findall(css)
    )
    if motion and not CSS_REDUCED_MOTION.search(css):
        errors.append(f"{path}: CSS motion requires @media (prefers-reduced-motion: reduce)")
    return errors


def _js_tokens(source: str) -> Iterator[re.Match[str]]:
    offset = 0
    previous = ";"
    template = False
    braces = 0
    interpolations = []
    while offset < len(source):
        if template:
            part = JS_TEMPLATE_PART.match(source, offset)
            if part is None:
                return
            yield part
            offset = part.end()
            template = False
            previous = "<literal>"
            if part.lastgroup == "interpolation":
                interpolations.append(braces)
                braces += 1
                previous = "("
            continue
        token = JS_LEXEME.match(source, offset)
        if token[0] == "/" and previous in JS_EXPRESSION_PREFIXES:
            token = JS_REGEX.match(source, offset) or token
        offset = token.end()
        if token.lastgroup in {"space", "comment"}:
            continue
        if token[0] == "\x60":
            template = True
            continue
        if token[0] == "{":
            braces += 1
        elif token[0] == "}":
            braces -= 1
            if interpolations and braces == interpolations[-1]:
                interpolations.pop()
                template = True
        yield token
        previous = token[0]


def _js_group_pairs(values: list[str]) -> dict[int, int]:
    pairs = {}
    openers = []
    for index, value in enumerate(values):
        if value in JS_GROUP_ENDS:
            openers.append(index)
        elif openers and value == JS_GROUP_ENDS[values[openers[-1]]]:
            pairs[openers.pop()] = index
    return pairs


def _js_binding_status(values: list[str], pairs: dict[int, int], start: int) -> int | None:
    if values[start] == "...":
        start += 1
    if values[start] == "status":
        return start
    if values[start] not in {"{", "["} or start not in pairs:
        return None

    end = pairs[start]
    index = start + 1
    while index < end:
        if index == start + 1 or values[index - 1] == ",":
            after_key = pairs.get(index, index) + 1
            binding = after_key + 1 if values[start] == "{" and values[after_key] == ":" else index
            found = _js_binding_status(values, pairs, binding)
            if found is not None:
                return found
        index = pairs.get(index, index) + 1
    return None


def _js_ends_on_line_break(source: str, tokens: list[re.Match[str]], index: int) -> bool:
    previous = tokens[index - 1]
    current = tokens[index]
    gap = source[previous.end():current.start()]
    return (
        JS_LINE_BREAK.search(gap) is not None
        and (
            previous.lastgroup in {"word", "literal"}
            or previous.re in {JS_REGEX, JS_TEMPLATE_PART}
            or previous[0] in {")", "]", "}"}
        )
        and previous[0] not in {
            "new", "await", "yield", "void", "typeof", "delete", "in", "instanceof", "function", "class", "extends",
        }
        and current.lastgroup == "word"
        and current[0] not in {"in", "instanceof", "extends"}
    )


def _js_declaration_status(
    source: str, tokens: list[re.Match[str]], values: list[str], pairs: dict[int, int], start: int,
) -> int | None:
    while start < len(tokens):
        found = _js_binding_status(values, pairs, start)
        if found is not None:
            return found
        index = pairs.get(start, start) + 1
        if values[index] == "=":
            index += 1
            while values[index] and values[index] not in {",", ";", ")", "]", "}"}:
                if values[index - 1] != "=" and _js_ends_on_line_break(source, tokens, index):
                    break
                index = pairs.get(index, index) + 1
        if values[index] != ",":
            return None
        start = index + 1
    return None


def _js_global_status(source: str, tokens: list[re.Match[str]], values: list[str]) -> Iterator[int]:
    pairs = _js_group_pairs(values)
    openers = {end: start for start, end in pairs.items()}
    scope = []
    function_bodies = set()
    for index, value in enumerate(values[:-1]):
        previous = values[index - 1]
        if index in pairs:
            if value == "{" and previous == ")" and index - 1 in openers:
                parameters = openers[index - 1]
                # Shorthand methods have a name before their parameter list.
                # A call followed by a separate block has a line break here.
                if (
                    scope and values[scope[-1]] == "{" and parameters > 0
                    and tokens[parameters - 1].lastgroup == "word"
                    and values[parameters - 1] not in JS_CONTROL_HEADERS
                    and not JS_LINE_BREAK.search(source, tokens[index - 1].end(), tokens[index].start())
                ):
                    function_bodies.add(index)
            scope.append(index)
        elif scope and index == pairs[scope[-1]]:
            scope.pop()
        elif value == "=>" and values[index + 1] == "{":
            function_bodies.add(index + 1)
        elif value == "function" and previous not in {".", "?."}:
            name = index + (2 if values[index + 1] == "*" else 1)
            parameters = name if values[name] == "(" else name + 1
            if parameters not in pairs or values[parameters] != "(":
                continue
            body = pairs[parameters] + 1
            if values[body] == "{":
                function_bodies.add(body)
            prefix = index - 1 if previous == "async" else index
            if (
                not scope and values[name] == "status"
                and (prefix == 0 or values[prefix - 1] in {";", "}", "export", "default"}
                     or _js_ends_on_line_break(source, tokens, prefix))
            ):
                yield name
        elif value in {"const", "let", "var"} and previous not in {".", "?."}:
            if scope and (value != "var" or any(block in function_bodies for block in scope)):
                continue
            found = _js_declaration_status(source, tokens, values, pairs, index + 1)
            if found is not None:
                yield found


def _check_js(path: Path, source: str) -> list[str]:
    tokens = list(_js_tokens(source))
    # Keep literal text opaque and retain the executable parts of templates.
    values = [
        "{" if token.lastgroup == "interpolation"
        else "<literal>" if token.lastgroup == "literal" or token.re in {JS_REGEX, JS_TEMPLATE_PART}
        else token[0]
        for token in tokens
    ]
    errors = []
    if JS_SINK.search(" ".join(values)):
        errors.append(f"{path}: unsafe JavaScript DOM/code sink")
    for index in _js_global_status(source, tokens, values + [""]):
        line = source.count("\n", 0, tokens[index].start()) + 1
        errors.append(f"{path}:{line}: top-level status declaration shadows window.status")
    return errors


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
        catalog, _, ids = load_catalog(root)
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

    sites_root = root / "sites"
    brands = {}
    for site in json.loads(catalog)["sites"]:
        site_id = site["id"]
        for language, name in (("zh-CN", "index.html"), ("en", "en/index.html")):
            brand = site["name"][language]
            entry = sites_root / site_id / name
            brands[entry] = brand
            if readme is not None and brand not in readme:
                errors.append(f"README.md: missing {language} brand name {brand!r} for {site_id}")
            if not entry.is_file():
                errors.append(f"{entry.relative_to(root)}: missing bilingual entry page")

    for path in sites_root.rglob("*"):
        suffix = path.suffix.lower()
        if suffix not in {".html", ".css", ".js", ".svg"} or not path.is_file():
            continue
        source = _read_text(path, root, errors)
        if source is None:
            continue
        rel = path.relative_to(root)
        if suffix == ".html":
            brand = brands.get(path)
            if brand is not None and brand not in unescape(source):
                errors.append(f"{rel}: missing catalog brand name {brand!r}")
            errors.extend(_check_html(rel, source))
        elif suffix == ".svg":
            errors.extend(_check_svg(rel, source))
        elif suffix == ".css":
            errors.extend(_check_css(rel, source))
        else:
            errors.extend(_check_js(rel, source))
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
