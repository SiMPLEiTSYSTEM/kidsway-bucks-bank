# Delivery validation

## Release 1.4.1

- 28 backend tests cover bank operations plus blank branding defaults, legacy image-reference removal, older backup compatibility and preservation of private uploaded branding.
- JavaScript syntax and all 10 existing camera tests are checked for this release.
- Original image files are absent from the current source tree, distribution ZIP and new build context. Historical commits / old image versions are outside this current-release cleanup.
- Navigation uses a fixed icon column and left-aligned label column, with capitalized button text.

## Release 1.4.0

- 26 isolated Python tests pass, including birthday / age edge cases, inactive transaction blocking and reactivation, manual graduation, preserved graduation balances after corrections, promotion skipping and graduation, idempotent retry, stale / expired / modified previews, once-per-school-year protection, rollback on write failure, pre-promotion recovery, new backups and actual v1.3 database upgrade / restore. Damaged new-format backups missing student history are rejected instead of treated as legacy backups.
- HTTP tests exercise birthdays, active/inactive and grade filters, promotion preview/application, and graduation report filters.
- JavaScript syntax checks pass for app.js, students.js and camera.js. All 10 existing camera/decoder tests pass.
- Browser workflow and responsive visual verification for this release could not be completed: the browser connection stalled and local preview requests timed out. Prior-release browser checks below do not establish verification of the new screens.
- Container build, runtime smoke test and AMD64/ARM64 publication are checked by the repository workflow on push. See that commit’s Actions result for the actual outcome.
- No real student records or deployed bank data were changed during development.

## Prior release checks

Validated on Windows with Python 3.14 and Node syntax checking. The Docker image targets Python 3.13; no third-party Python runtime dependencies are used.

Passed:

- Sixteen isolated backend tests cover the original banking/card/scanner-package checks plus validated restore round trips, legacy backup support, pre-restore recovery, corrupt/traversal/inconsistent archive rejection, changed-bank and changed-file rejection, rollback on write failure, sign-in invalidation and stale-station rejection after a restore.
- HTTP shared-password login, authenticated access, unauthorized access rejection, logout invalidation, and cross-origin mutation rejection.
- Excel export XML parsing and literal treatment of formula-like user text. Reports and backup ZIPs are manual downloads; automatic exports have been removed.
- Backup ZIP extraction, SQLite integrity check, restoration of balances/card inventory/custom branding, and exclusion of active sign-in sessions from backups.
- Code 39 numeric/start-stop encoding comparison with standard wide/narrow values, SVG structure, and quiet-zone checks. Reference: [ZXing Code39Reader](https://github.com/zxing/zxing/blob/master/core/src/main/java/com/google/zxing/oned/Code39Reader.java).
- JavaScript syntax (`node --check static/app.js`).
- Ten camera/decoder tests (`node --test tests/test_camera.cjs`): rear-camera preference, Code 39 restriction, two-frame confirmation, ignoring unrelated numbers, preventing duplicate results, releasing tracks on success/cancel/switch, cancellation while permission is pending, ignoring stale camera results, permission-error recovery, insecure-browser fallback, real bundled decoding of three generated barcodes at two scales, recovery from failed initial decoder loading, failed-download messaging and cancellation while a decoder retry is pending.
- Browser verification of the Bank desk at a 390-pixel phone viewport, the camera dialog and cancellation back to manual entry, and the revised printable card layout. The handwriting area measures 9 mm, with the line approximately 3.5 mm above the card edge. No browser console errors appeared during these checks.
- Docker Compose configuration (`docker compose config --quiet`).
- SHA-256 comparison confirms both supplied branding images are included byte-for-byte unchanged.
- Distribution archive integrity check.
- Release 1.2.0 browser check confirms the card heading midpoint matches the whole card midpoint (within 0.01 pixel) with space between the text and the logo/dot. Local camera initialization gets past decoder loading without console errors.
- `python scripts/smoke.py http://127.0.0.1:8767` verified local HTTP health, release version, scanner readiness, JavaScript response type and the served decoder checksum.
- GitHub workflow syntax and action expressions passed actionlint 1.7.12. The GHCR Compose configuration also passed Docker Compose validation with a placeholder image name. These static checks do not establish a published image.
- Release 1.3.0 browser verification completed the full manual workflow in an isolated empty test bank: download ZIP, select it, preview the totals, type RESTORE, apply it, return to the bank desk and find the pre-restore recovery download. No console errors appeared. No live ministry records were used.

Hosted diagnosis: the supplied test site's previous `/vendor/zxing-browser-0.1.5.min.js` URL returned a JSON server-error body when opened in the browser. This confirms the decoder was not being served successfully; the remote host filesystem was not accessible, so the exact missing-file/permissions/deployment cause was not established. The corrected package is ready to deploy; the remote container has not been changed from this chat.

Not verified here:

- Physical phone/tablet camera scanning, lens focus, browser/device permission prompts and HTTPS setup have not been tested on the ministry's actual devices. Camera lifecycle tests use simulated streams; the bundled decoder is additionally tested against generated barcode pixels. The first draft's browser tool failure was resolved for this update; desktop/phone-sized layout and scanner-dialog cancellation have now been checked visually.
- Docker image build/container launch: Docker CLI is installed, but the local Docker engine is not running. Compose configuration validation does not prove a successful container build or launch.
- Actual scanner model, keyboard suffix behavior, laminate reflections, printer output dimensions and barcode scan reliability. Test one sheet with your actual equipment before printing all cards.
- Opening the generated workbook in desktop Excel or Google Sheets. Workbook package/XML checks pass, but Office visual verification was unavailable.
- Cloud synchronization has been removed. Any external sync jobs configured on the user's host must be stopped by the host administrator.
- The optional Compose secrets override requires a real password file before use. It contains no credentials.
- The GitHub Actions workflow and GHCR publication have been prepared but cannot be claimed successful until the private repository is connected, pushed and its workflow completes. Docker is not running locally, so the new CI container smoke test has not yet run in an actual image here.

Before live use: start the container, create a test child, add/spend/reverse Bucks, replace a test card, restart the container, and verify the balance/history. Download a backup and practice restoring it to a disposable deployment. Keep that separate from the ministry's live bank.
