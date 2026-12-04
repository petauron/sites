# Sites domain guidance

- Keep `petauron/sites` an independently released, zero-dependency static website collection; Vastora is an optional deployment manager, never a runtime or source dependency.
- Keep site styling self-contained (system font stacks, semantic CSS variables, crisp inline/standalone SVG or WebP artwork) with zero external font/script/CSS CDNs so sites render identically under strict `default-src 'none'` CSP.
- Keep Chinese (`index.html`) and English (`en/index.html`) pages structurally and editorially aligned, with consistent brand names across `sites.json`, `README.md`, and HTML `<title>`/`<h1>`.
- Ask before adding any third-party dependency; do not run local tests/builds unless explicitly requested; track approved work in issues (`Closes #<number>`) and keep code/CI separate from release or production deployment.
