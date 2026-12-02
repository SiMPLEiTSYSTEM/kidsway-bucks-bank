# Changes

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
