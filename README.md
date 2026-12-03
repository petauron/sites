# Petauron Sites

`petauron/sites` is a versioned, zero-dependency collection of standalone static websites packaged into a single architecture-independent archive (`sites-v<version>.tar.gz`).

## Included sites

Sites are registered in [sites.json](sites.json) and stored under `sites/<id>/`:

| Site ID | Name | Entry |
| --- | --- | --- |
| `sugar-glider` | Sugar Glider Club / 蜜袋鼯俱乐部 | `sites/sugar-glider/index.html` |
| `botanical-press` | Botanical Press / 植物标本集 | `sites/botanical-press/index.html` |
| `kilde-roastery` | Kilde Roastery / 溪岸烘焙坊 | `sites/kilde-roastery/index.html` |
| `alder-studio` | Alder Studio / 桤木建筑事务所 | `sites/alder-studio/index.html` |

## Adding or updating a site

1. Add or update static files under `sites/<id>/` (allowed extensions: `.html`, `.css`, `.js`, `.jpg`, `.jpeg`, `.png`, `.webp`, `.svg`, `.woff2`, `.ico`; no symlinks, executables, or backend code).
2. Register the site metadata in `sites.json` (each site requires `index.html`).
3. Open a pull request. CI packages `dist/sites-v<version>.tar.gz`, checks `SHA256SUMS` and `release.json`, and verifies every file digest in `manifest.json`.

## Release bundle structure

Each release publishes:

- `sites-v<version>.tar.gz` — deterministic static archive containing `LICENSE`, `README.md`, `sites.json`, `sites/<id>/**`, and `manifest.json` (`executable: false`, mode `0644`)
- `release.json` — release version and archive SHA-256 inventory
- `SHA256SUMS` — standard SHA-256 checksum file

A host web server (such as Vastora's platform-managed shared Caddy) serves the selected `sites/<id>/` directory directly as read-only static files.

## License

Apache-2.0. See [LICENSE](LICENSE).
