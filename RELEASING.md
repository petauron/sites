# Sites releases

Keep source open under Apache-2.0. Push only feature branches and merge reviewed PRs; never push `main` directly after initial branch hardening. Publication checks the merged PR and its real CI result.

CI checks packaging scripts and version metadata, packages the single architecture-independent static bundle (`sites-v<version>.tar.gz`), verifies `SHA256SUMS`, `release.json`, `sites.json`, and every `manifest.json` member against the repository `sites/` tree. It adds no third-party tools or libraries, makes no external downloads, and retains no Actions artifacts.

On `main`, the release workflow requires a merged PR for the source commit and its successful exact-head CI run. Pinned Release Please v5 creates and updates the version PR using a short-lived installation token from the organization `petauron-nova` GitHub App (`RELEASE_APP_CLIENT_ID` / `RELEASE_APP_PRIVATE_KEY`) so normal `pull_request` CI runs automatically, while release creation and publication continue using `GITHUB_TOKEN`. Review and merge that PR. Do not manually bump versions or move tags.

Publication binds the Release Please SHA, checkout, `version.txt`, and draft target. It packages `sites-v<version>.tar.gz`, uploads to the draft, downloads and compares every asset, verifies `SHA256SUMS`, and copies the verified archive, `release.json`, and `SHA256SUMS` to `releases/sites/v<version>/` in R2 before publishing. A release remains a draft on failure; do not overwrite published assets.

Use the organization secrets `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`, and organization variables `R2_BUCKET` and `R2_ACCOUNT_ID`, with `petauron/sites` included in their allowed scope. Conditional writes refuse overwrite; read-back hashes must match. For an already-published release, dispatch Release with `distribute_tag=v<version>`; it verifies the successful source release run and copies its existing assets without rebuilding or changing the release.

After publishing a stable version from `main`, Sites sends a zero-payload `catalog-reconcile` event with a short-lived GitHub App token scoped to Catalog. Catalog verifies the published version independently and also reconciles on its existing schedule.
