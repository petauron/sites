# Sites contributor rules

- Keep `petauron/sites` an independently released, zero-dependency static website collection. Vastora is an optional deployment manager, never a runtime or source dependency.
- Use only the Python standard library for packaging and publication scripts. Ask before adding any dependency. Do not add binaries, a database, CMS, upload endpoint, public admin API, or arbitrary install hooks.
- Every site under `sites/<id>/` must be registered in `sites.json` and contain `sites/<id>/index.html`. Keep every archive member non-executable (`0644`) and free of symlinks or path traversal.
- Change code through a feature branch and PR. Preserve CI script checks, packaging verification, immutable release identities, and checksum verification. No PAT, manually moved tags, fabricated checks, or Actions artifact storage.
- Use Release Please v5: create/publish GitHub Releases with default `GITHUB_TOKEN`, and create/update version PRs with the organization `petauron-nova` GitHub App token (`RELEASE_APP_CLIENT_ID` / `RELEASE_APP_PRIVATE_KEY`). Keep a release draft until its assets and verification complete. Never push directly to `main`. Publish only from a merged PR commit after verifying its exact-head CI and the release commit checks.
- Do not add or run local tests, builds, linters, or browser QA unless explicitly requested. Required CI runs for authorized PR/release work.
- Do not commit private addresses, environment domains, credentials, accounts, production configuration, or logs. Use `example.com` and documentation addresses.
- Track approved changes in repository issues and link PRs with `Closes #<number>` (code/docs + required CI completion; production deployment and verification stay separate).
