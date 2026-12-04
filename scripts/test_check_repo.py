from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from check_repo import check_repo, main


SHA = "a" * 40
WORKFLOW = f"""\
name: CI
on: push
permissions:
  contents: read
jobs:
  verify:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@{SHA} # pinned
        with:
          persist-credentials: false
      - name: Check
        run: echo OK
"""
PAGE = """\
<!doctype html>
<html lang="en">
<head><meta name="Viewport" content="width=device-width"></head>
<body>
  <h1>A <span>heading</span></h1>
  <img src="/leaf.svg" alt=" A leaf ">
  <a href="/guide"><img src="/divider.svg" alt=""><span>Guide</span></a>
  <img src="/paper.svg" alt="" role="presentation">
  <a href="https://example.com/">External reference</a>
  <script src="/app.js"> </script>
</body>
</html>
"""
WORKFLOW_PATH = ".github/workflows/ci.yml"
PAGE_PATH = "sites/demo/en/index.html"


class CheckRepoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        localized = {"en": "Demo", "zh-CN": "示例"}
        self.write("sites.json", json.dumps({
            "schemaVersion": 1,
            "defaultSite": "demo",
            "sites": [{"id": "demo", "name": localized, "description": localized, "entry": "index.html"}],
        }))
        self.write("README.md", "| `demo` | `sites/demo/index.html` |\n")
        self.write("sites/demo/index.html", PAGE.replace('lang="en"', 'lang="zh-CN"'))
        self.write(PAGE_PATH, PAGE)
        self.write("sites/demo/app.js", "document.querySelector('h1').textContent = 'Demo';\n")
        self.write("sites/demo/style.css", 'body { background: url("/paper.svg"); }\n')
        self.write(WORKFLOW_PATH, WORKFLOW)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def assert_violation(self, fragment, path):
        errors = check_repo(self.root)
        self.assertTrue(any(path in error and fragment in error for error in errors), errors)

    def test_valid_minimal_repo(self):
        self.write("scripts/helpers.py", "")
        self.write("scripts/main.py", "from pathlib import Path\nimport os, helpers as local\n")
        self.assertEqual(check_repo(self.root), [])

    def test_third_party_imports(self):
        path = "scripts/main.py"
        for statement in ("import os, requests as http", "from requests.api import get", "if True:\n    import requests"):
            with self.subTest(statement=statement):
                self.write(path, statement)
                self.assert_violation("non-standard Python import 'requests", path)

    def test_invalid_python_source(self):
        self.write("scripts/main.py", "import [")
        self.assert_violation("cannot parse Python source", "scripts/main.py")

    def test_forbidden_manifests_in_nested_directories(self):
        for name in ("package.json", "requirements-dev.txt", "Dockerfile.prod", "compose.yaml"):
            with self.subTest(name=name):
                path = self.write(f"extra/nested/{name}", "")
                self.assert_violation("forbidden dependency manifest or runtime file", f"extra/nested/{name}")
                path.unlink()

    def test_git_and_dist_directories_are_ignored(self):
        self.write("dist/package.json", "")
        self.write("dist/receipt.txt", "gh" + "p_fixture")
        self.write("other/.git/compose.yml", "192.168." + "1.2")
        self.assertEqual(check_repo(self.root), [])

    def test_action_pinning_and_artifact_rules(self):
        for action, message in (
            ("example/action@v2", "pinned to a 40-character"),
            ("example/action/tools@v2", "pinned to a 40-character"),
            (f"example/action@{SHA.upper()}", "pinned to a 40-character"),
            (f"example/action@{SHA}0", "pinned to a 40-character"),
            (f"actions/upload-artifact@{SHA}", "artifact upload/download"),
            (f"actions/download-artifact@{SHA}", "artifact upload/download"),
        ):
            with self.subTest(action=action):
                path = ".github/workflows/other.yaml"
                self.write(path, WORKFLOW.replace("actions/checkout@" + SHA, action))
                self.assert_violation(message, path)

    def test_named_steps_and_local_action_references(self):
        self.write(WORKFLOW_PATH, WORKFLOW.replace(
            f"- uses: actions/checkout@{SHA}",
            f'- name: Checkout\n        uses: "actions/checkout@{SHA}"',
        ) + f"""\
      - uses: ./local/action
      - uses: docker://example.com/image:v1
      - uses: example/action/path@{SHA}
      - run: |
          uses: sample/text@v1
          permissions:
            contents: write
""")
        self.assertEqual(check_repo(self.root), [])

    def test_workflow_pat_and_r2_references(self):
        for expression, message in (
            ("${{ secrets.PAT }}", "personal access token"),
            ("${{ secrets.GH_PAT }}", "personal access token"),
            ("${{ secrets.PERSONAL_ACCESS_TOKEN }}", "personal access token"),
            ("${{ secrets['PAT'] }}", "personal access token"),
            ("$PERSONAL_ACCESS_TOKEN", "personal access token"),
            ("$R2_ACCESS_KEY_ID", "direct R2"),
            ("$R2_SECRET_ACCESS_KEY", "direct R2"),
            ("$R2_ACCOUNT_ID", "direct R2"),
            ("$R2_BUCKET", "direct R2"),
            ("${{ inputs.distribute_tag }}", "direct R2"),
        ):
            with self.subTest(expression=expression):
                self.write(WORKFLOW_PATH, WORKFLOW.replace("echo OK", f"echo {expression}"))
                self.assert_violation(message, WORKFLOW_PATH)

    def test_checkout_persist_credentials_must_be_false_in_own_with_block(self):
        expected = "with.persist-credentials: false"
        for replacement in (
            "",
            "        with:\n          persist-credentials: true\n",
            "        env:\n          persist-credentials: false\n",
            "      - uses: ./local/action\n        with:\n          persist-credentials: false\n",
        ):
            with self.subTest(replacement=replacement):
                self.write(WORKFLOW_PATH, WORKFLOW.replace(
                    "        with:\n          persist-credentials: false\n", replacement,
                ))
                self.assert_violation(expected, WORKFLOW_PATH)

    def test_requires_top_level_contents_read(self):
        for replacement in ("", "permissions:\n  contents: write\n", "permissions:\n  items:\n    contents: read\n"):
            with self.subTest(replacement=replacement):
                self.write(WORKFLOW_PATH, WORKFLOW.replace("permissions:\n  contents: read\n", replacement).replace(
                    "    steps:", "    permissions:\n      contents: read\n    steps:",
                ))
                self.assert_violation("top-level permissions must include contents: read", WORKFLOW_PATH)

    def test_secrets_are_rejected_without_echoing_values(self):
        for payload, message in (
            ("-----BEGIN " + "PRIVATE KEY-----", "PEM private key material"),
            ("-----BEGIN " + "OPENSSH PRIVATE KEY-----", "PEM private key material"),
            ("gh" + "p_fixture", "credential token prefix"),
            ("gh" + "o_fixture", "credential token prefix"),
            ("github" + "_pat_fixture", "credential token prefix"),
            ("AKIA" + "A" * 16, "credential token prefix"),
        ):
            with self.subTest(message=message):
                self.write("notes.txt", payload)
                self.assertEqual(check_repo(self.root), [f"notes.txt:1: {message}"])

    def test_private_addresses_are_rejected(self):
        for address in ("10.1." + "2.255", "172.16." + "0.0", "172.31." + "1.254",
                        "192.168." + "0.1", "100.64." + "0.1", "100.127." + "2.3"):
            with self.subTest(network=address.split(".", 1)[0]):
                self.write("notes.txt", f"Address is ({address}).")
                self.assertEqual(check_repo(self.root), ["notes.txt:1: private IPv4 address"])

    def test_documentation_ips_and_non_ip_numbers_are_allowed(self):
        for value in ("192.0.2.1", "198.51.100.1", "203.0.113.1", "172.15.0.1", "172.32.0.1",
                      "100.63.0.1", "100.128.0.1", "10.0.0." + "256", "110.0.0.1000",
                      "1100.64.0.1", "1.10.0." + "0.1", "10.0." + "0.1.2", "M10.26 12.75",
                      "2026.12.04", "v10.0.1"):
            with self.subTest(value=value):
                self.write("notes.txt", value)
                self.assertEqual(check_repo(self.root), [])

    def test_both_bilingual_pages_are_required(self):
        for path in ("sites/demo/index.html", PAGE_PATH):
            with self.subTest(path=path):
                (self.root / path).unlink()
                self.assert_violation("missing bilingual entry page", path)

    def test_readme_missing_id_and_stale_entry(self):
        self.write("README.md", "| demo | `sites/removed/index.html` |\n")
        self.assertEqual(check_repo(self.root), [
            "README.md: missing site ID `demo`",
            "README.md: stale site entry `sites/removed/index.html`",
        ])

    def test_invalid_catalog(self):
        self.write("sites.json", '{"sites": [{}]}')
        self.assert_violation("missing or invalid site catalog", "sites.json")

    def test_html_structure_and_accessibility(self):
        for before, after, message in (
            ("<!doctype html>", "", "must start with <!doctype html>"),
            ('lang="en"', 'lang=" "', "non-empty lang"),
            ('name="Viewport"', 'name="other"', "missing viewport"),
            ("<h1>A <span>heading</span></h1>", "<h1> <!-- empty --> </h1>", "missing <h1>"),
        ):
            with self.subTest(message=message, after=after):
                self.write(PAGE_PATH, PAGE.replace(before, after))
                self.assert_violation(message, PAGE_PATH)

    def test_image_alt_must_be_explicit_and_not_whitespace_only(self):
        for invalid_alt in ("", "alt", 'alt="   "', 'alt=" &#9;"', 'aria-hidden="true"'):
            with self.subTest(invalid_alt=invalid_alt):
                self.write(PAGE_PATH, PAGE.replace('alt=" A leaf "', invalid_alt))
                self.assert_violation('requires descriptive alt text or explicit alt=""', PAGE_PATH)

    def test_html_inline_code_and_embeds(self):
        for markup, message in (
            ("<script>console.log(1)</script>", "non-empty local src"),
            ('<script src="/app.js">console.log(1)</script>', "inline <script> body"),
            ('<script src="/app.js" />console.log(1)</script>', "inline <script> body"),
            ('<script src=" "> </script>', "non-empty local src"),
            ('<script src="data:text/javascript,0"></script>', "non-empty local src"),
            ('<button onClick="doSomething()">Go</button>', "inline event handler"),
            ('<iframe src="/demo"></iframe>', "<iframe> is forbidden"),
            ('<object data="/demo"></object>', "<object> is forbidden"),
            ('<embed src="/demo">', "<embed> is forbidden"),
        ):
            with self.subTest(markup=markup):
                self.write(PAGE_PATH, PAGE.replace("</body>", markup + "</body>"))
                self.assert_violation(message, PAGE_PATH)

    def test_multiple_images_on_one_line_have_distinct_errors(self):
        self.write(PAGE_PATH, PAGE.replace("</body>", '<img src="/a"><img src="/b"></body>'))
        errors = check_repo(self.root)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all('requires descriptive alt text or explicit alt=""' in error for error in errors))

    def test_html_external_resource_urls(self):
        for markup, tag in (
            ('<script src="HTTPS://example.com/script.js"></script>', "script"),
            ('<link rel="alternate STYLESHEET" href="//example.com/style.css">', "link"),
            ('<img alt="Leaf" src=" http://example.com/leaf.svg">', "img"),
            ('<source src="//example.com/demo">', "source"),
        ):
            with self.subTest(tag=tag):
                self.write(PAGE_PATH, PAGE.replace("</body>", markup + "</body>"))
                self.assert_violation(f"external URL on <{tag}>", PAGE_PATH)

    def test_css_imports_and_external_urls(self):
        path = "sites/demo/assets/fonts.css"
        for css, message in (
            ('@import "https://fonts.googleapis.com/css2?family=Demo";', "CSS @import"),
            ('@import "local.css";', "CSS @import"),
            ('body { background: URL( "https://example.com/bg.png" ); }', "external CSS url()"),
            ("body { background: url(http://example.com/bg.png); }", "external CSS url()"),
            ("body { background: url('//example.com/bg.png'); }", "external CSS url()"),
        ):
            with self.subTest(css=css):
                self.write(path, css)
                self.assert_violation(message, path)

    def test_javascript_dom_and_eval_sinks(self):
        path = "sites/demo/assets/browser.js"
        for js in (
            "node.innerHTML = html;", "node.outerHTML = html;", "document.write(html);",
            "eval(code);", "new Function(code);",
        ):
            with self.subTest(js=js):
                self.write(path, js)
                self.assert_violation("unsafe JavaScript DOM/code sink", path)

    def test_git_site_mode_comes_from_index(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

        git("init", "-q")
        git("add", "--chmod=+x", "--", PAGE_PATH)
        self.assert_violation("Git file mode 100755 must be 100644", PAGE_PATH)
        git("update-index", "--chmod=-x", "--", PAGE_PATH)
        self.assertEqual(check_repo(self.root), [])

    def test_main_reports_sorted_errors_to_stderr(self):
        self.write("package.json", "{}")
        self.write("scripts/main.py", "import requests\n")
        errors = check_repo(self.root)
        self.assertEqual(len(errors), 2)
        self.assertEqual(errors, sorted(errors))
        stderr = io.StringIO()
        with patch("check_repo.__file__", str(self.root / "scripts/check_repo.py")), redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as failure:
                main()
        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(stderr.getvalue().splitlines(), errors)


if __name__ == "__main__":
    unittest.main()
