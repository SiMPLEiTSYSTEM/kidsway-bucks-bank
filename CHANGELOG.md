# Changes

## 1.4.1

- Align navigation icons and wrapped labels consistently to the left.
- Display every word in button labels capitalized, including Bank Desk, Grades & Birthdays and Manage Bank.
- Remove bundled logo and welcome artwork; render text-only defaults and empty branding previews.
- Clear old bundled-image references during upgrade and legacy backup restore while preserving private uploads.
- Exclude local artwork from future source commits and container builds.

## Deployment update

- Simplify the default Compose file to literal port/settings and a local ./bank-data bind folder.
- Document UID 10001 folder ownership, HTTPS cookie settings and GHCR pull troubleshooting.

- Use the published GHCR image directly in compose.yaml, without BANK_IMAGE or a separate registry Compose file.
- Keep compose.ghcr.yaml as a compatibility file with the same literal image reference.
- Allow the container workflow to publish after the source repository becomes public.
- Update deployment documentation for ordinary anonymous image pulls from a public GHCR package.

## 1.4.0

- Add optional birthday, calculated age and a 14-day birthday list for active students.
- Add structured grades, account status and inactive reasons, with searchable inactive / graduate records.
- Pause earning and spending for inactive accounts while preserving cards, Bucks, corrections and history.
- Add annual grade promotion with review, typed confirmation, stale-preview checks, once-per-year protection and a pre-promotion recovery backup.
- Graduate fifth graders into inactive sixth-grade accounts and save their Bucks balance at graduation.
- Add graduation recognition filters, graduation history and expanded Excel reports.
- Upgrade existing databases automatically and support old/new backup restore.
- Add configurable ministry timezone, keeping existing ports and named volumes.

## 1.3.0 — December 2, 2026

- Remove the automatic export worker, Google Drive export configuration and export-folder UI.
- Replace the backup section with manual Export & restore, including archive validation, a restore preview and typed confirmation.
- Save a pre-restore recovery ZIP and restore records in one database transaction.
- Detect intervening station changes after preview and invalidate sessions/stale browser writes after restoring.
- Support compatible backups from earlier versions and include backup format metadata in new exports.
- Retain manual Excel report downloads and the existing Compose port/named-volume configuration.

## 1.2.0 — December 2, 2026

- Center both printed heading lines on the whole card while preserving the stacked layout and font sizes.
- Serve the bundled scanner at a simple top-level asset URL, retaining the old asset route as an alias.
- Verify the packaged scanner and checksum before startup; expose release and scanner readiness through health checks.
- Version browser assets, opt the application scripts out of Cloudflare Rocket Loader, and retry a failed decoder download when camera scanning is requested.
- Preserve camera cancellation while the decoder is being recovered.
- Add regression tests for incomplete deployment and failed/late decoder loading.
- Add private-repository GitHub Actions checks, a container asset smoke test and GHCR publishing for AMD64/ARM64.
- Add a Compose configuration for pulling a private GHCR image while keeping the same application data volume.

## 1.1.0 — December 1, 2026

- Add local phone/tablet camera decoding at the bank desk and during card replacement.
- Rename printed cards to KIDSWAY CARD and enlarge the handwriting area to 9 mm.

## 1.0.0 — December 1, 2026

- Initial rewards bank, card inventory and printing, account lookup, transaction ledger, corrections, lost-card replacement, branding, reports/backups and Docker Compose deployment.
