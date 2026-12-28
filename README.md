# KidsWay Bucks Bank

Current release: **1.4.0**. See `CHANGELOG.md` for changes.

A self-hosted rewards bank for volunteers. Scan a laminated KidsWay Card, add or spend whole-number Bucks, and finish for the next child. Runs with Python's standard library; no package install, external font, CDN, or internet connection is required for banking.

## The bank and its records

The local SQLite database is the source of truth. Volunteers manage accounts and balances in the browser. Excel reports are available on demand for reviewing records; spreadsheet edits do not change the bank.

Backups are manual downloads from **Manage bank → Export & restore**. There is no Google Drive integration, automatic export folder or scheduled report writer. Keep the live database on local storage and download a backup before a major upgrade or server move.

## Start with Docker Compose

1. Extract the whole project folder onto your Docker host.
2. Optionally copy `.env.example` to `.env` and adjust it. The defaults use port 8080 on the host's loopback address and no password.
3. Run `docker compose up -d --build` from this folder.
4. Open `http://localhost:8080`. Enter your volunteer name in the sidebar before making changes.

For multiple devices on your trusted church network, set `BANK_BIND=0.0.0.0` and set a strong `BANK_PASSWORD` in `.env`, then recreate with `docker compose up -d`. Other devices open `http://YOUR-SERVER-IP:8080`. Restrict the host firewall to your volunteer network. Keep it off public port forwards. Use HTTPS through your existing reverse proxy for shared-password access; set `COOKIE_SECURE=1` when doing so. No reverse-proxy configuration is bundled because the hostname and proxy are deployment-specific.

Password enabled means a shared volunteer password, not separate admin accounts or permissions. All authenticated volunteers can manage accounts, branding, reports and backups. Volunteer names are labels entered by the operator, not verified identities. With the password disabled, anyone able to reach the app can view children's names and change records. Restrict access and backup sharing to the ministry team.

To disable the password, clear `BANK_PASSWORD` and recreate the container. To avoid storing it in an environment variable, put it in `secrets/bank_password.txt` and run `docker compose -f compose.yaml -f compose.secret.yaml up -d --build`. Do not commit that file. [Docker Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/).

Data persists in the Compose named volume `bank-data`. Rebuilding or restarting retains accounts and card numbers. **Do not run `docker compose down -v` unless you intend to erase the volume.** One application container must own one data volume; do not scale replicas against the SQLite file.

## Normal Sunday workflow

1. **Cards & printing:** 500 unique random 10-digit card numbers are generated exactly once on first start. They are available inventory, not 500 fake children. Print one page of eight cards as a test. Use 100% / Actual size, Letter paper, no browser headers/footers. Check the physical size and scan through your actual laminate before printing the full batch.
2. Configure a USB barcode scanner as a keyboard (HID) using **Code 39 enabled**, with an **Enter/CR suffix** and no prefix or checksum output. Cards encode the printed 10 digits with Code 39 start/stop symbols. The scanner's exact model is unknown and hardware compatibility has not been verified.
3. **Bank desk:** click the card-number field and scan. Manual entry works too. Scanning a new card opens registration. Search Accounts first to avoid creating a duplicate child, then enter name, a group/note that distinguishes matching names, and any opening paper Bucks balance. Write their name on the laminated card.
4. Add or spend Bucks, enter a reason, and review the child's name, amount and resulting balance before confirming. The app prevents negative balances. Click **Finish & next child** when done to clear the previous child and focus the scanner field.
5. **Forgotten/lost card:** search by name and confirm the group/note. You can transact from their account without a physical card. Choose **Replace a lost card**, then scan an available preprinted card. The old card becomes disabled; the account, balance and history remain. Never delete a child or copy balances to a second account to replace a card.
6. **Mistake:** use **Reverse** on the original transaction and supply a correction reason. The original remains visible. A reversal cannot make a balance negative, and an entry can be reversed only once. Enter a new correct transaction if needed.
7. **More cards:** generate a batch of 1–1,000 cards through the app, select that batch, and print. No database edits are needed.
8. **Branding:** Manage bank accepts a replacement logo, welcome artwork and headline. Original supplied image bytes are bundled unchanged. The logo displays without recoloring or cropping. Decorative colors and shapes are CSS, so there are no external design assets to manage.

Cards identify accounts; they are not secret credentials. Do not encode names or balances in the barcode. Use only the minimum child information needed to distinguish accounts. Inactive churchwide directory entries do not need importing: enroll children as they participate.

## Phone and tablet camera scanning

Choose **Scan with camera** on the Bank desk, allow camera access, and hold the card steady with the entire barcode in view. The rear camera is preferred; a camera selector appears when the browser lists more than one camera. The scanner reads Code 39, checks for the 10-digit card number, and waits for two consistent reads before opening the account. New/unassigned cards follow the same registration flow as a handheld scanner.

**Replace a lost card** also has **Scan with camera**. It fills in the replacement number and returns to the existing confirmation form; reading a card does not itself replace anything or change a balance. The camera stops after a successful read, on cancellation, and when the page is hidden or left. You can always choose **Enter number instead**.

Camera frames are decoded on the phone/tablet, using a bundled local ZXing decoder. They are not uploaded or stored. No external CDN or internet connection is required for decoding.

**HTTPS is required on phones and tablets.** Open the bank through a trusted HTTPS hostname handled by your reverse proxy. `http://192.168.x.x:8080` can serve the bank, but browsers will not allow camera access there. The browser's localhost exception applies only on the device running the server; `localhost` on a phone points to the phone, not your Docker host. Use a certificate trusted by each device; do not rely on bypassing certificate warnings. [Browser camera requirements](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia).

For your existing reverse proxy, forward the HTTPS hostname to the bank's HTTP port and preserve the Host header. Keep `COOKIE_SECURE=1` for HTTPS sign-in. If the proxy is another Docker container, connect it to the bank's network and use `bank:8080`, or use your existing host-routing arrangement. Camera permission is limited to this app's own origin; open it directly rather than embedding it in another site. This update does not create a hostname, certificate, tunnel, public endpoint or camera permission on your devices.

**Cloudflare Tunnel:** HTTPS from the phone to Cloudflare and HTTP from the tunnel to the local container is a supported arrangement. The browser sees the public HTTPS address. Preserve the original Host header and allow the app's own JavaScript assets through the same hostname. The script tags opt out of Rocket Loader so Cloudflare does not reorder the scanner dependency. Asset URLs carry a release version, and a failed initial decoder download is retried when you choose the camera. No Cloudflare account setting changes are required by this code.

If the scanner says **“The barcode scanner could not load”**, check `https://YOUR-HOST/scanner-decoder.js?v=1.4.0`: it must return JavaScript, not a JSON error, HTML login/challenge page or 404. The public `/health` endpoint should report `version: "1.4.0"` and `scanner_ready: true`. Deploy the entire project and rebuild; copying only `app.js` or `camera.js` is insufficient. Startup now refuses an incomplete or mismatched scanner package. If you have custom Cloudflare cache rules overriding the app's `Cache-Control: no-store`, clear the cached app assets after rebuilding. This does not require disabling HTTPS or broadening the Content Security Policy.

Try the normal browser directly (Safari on iOS/iPadOS or Chrome on Android). If permission was denied, allow the bank's camera permission in browser/site settings and choose **Try camera again**. Use good light, avoid laminate glare, and try a different rear lens if the barcode will not focus. Actual mobile hardware scanning still needs a test on your devices.

Printed cards now say **KIDSWAY CARD**. The card size and barcode numbers are unchanged, with a lower name line and a 9 mm handwriting area. Existing printed cards still work.

## Updating an existing installation

Download a restore backup first. Replace the application source files with the updated package, keeping your existing `.env`, secrets, deployment overrides and data volume. Rebuild in the same Compose project directory with `docker compose up -d --build` (include your usual `-f` overrides). Keep the same Compose project name so it uses the existing volume. Do not delete the volume or reinitialize cards; the app adds the birthday, grade and status fields automatically at startup. Existing accounts stay active with birthday and grade blank; no values are guessed from group notes. Reload the browser after the rebuild so it gets the new scripts.

## Birthdays, grades and inactive accounts

Use **Edit student details** in an account to set an optional full birthday, school grade, or account status. Registration also includes birthday and grade fields. Ages appear on accounts and in the account list. Birthdays are kept off printed cards. Only collect birthdays if your ministry needs them; backups and Excel reports include them and should stay with authorized volunteers.

**Grades & birthdays** lists active students whose birthdays are today or in the next 14 days. Birthday Bucks are added manually at the Bank desk. Reminders use `BANK_TIMEZONE` (default `America/New_York`); set it to your ministry’s IANA timezone in `.env` and recreate the container if needed. February 29 birthdays are observed on February 28 in non-leap years.

Grades are separate from the free-form group note: Preschool, Pre-K, Kindergarten and grades 1–5. Choose **Inactive** with a reason when a child leaves or moves away. Their card, balance and history remain; normal earning/spending is blocked until reactivation. Transaction corrections remain available. Accounts defaults to active students, with filters for all accounts, inactive students, graduates, and grade. Scanning an inactive card opens its saved account and explains its status.

### Annual grade promotion

1. Set current grades on active accounts first. Unknown grades and inactive accounts are skipped.
2. In **Grades & birthdays**, enter the **destination school year**, such as `2027-2028`, and choose **Preview grade promotion**. Review every student’s current and next grade, skipped students, balances and graduate count.
3. Type the same school year and confirm. Students advance one step: Preschool → Pre-K → Kindergarten → 1 → 2 → 3 → 4 → 5 → Graduated. Fifth graders move to 6th and become inactive graduates immediately. Existing cards still open the same accounts.

Each school year can be applied once. Earlier years cannot follow a later promotion. The suggested year is the upcoming school year (August start); check it for your ministry’s calendar. A preview expires after 15 minutes, a server restart, a restore, or any change to the bank. Refresh the preview if another volunteer makes a change. Promotion updates all selected accounts in one database transaction and records the volunteer and school year.

A pre-promotion backup is saved before changing any grades. Its download appears on Grades & birthdays after promotion; save it off-server if needed. Only the most recent copy is retained. To undo promotion, restore that ZIP in Manage bank. **Restoring also rolls back all transactions and other changes made after the backup**, so pause other stations first.

### Recognizing graduates

The **KidsWay graduates** report filters by graduation year and a minimum Bucks balance **at graduation**, sorted with the highest balances first. That balance is saved at the moment they graduate; later corrections do not rewrite it. Current balance is shown separately. Manual graduation through Edit student details also records a milestone and sets grade 6 / inactive. If you reactivate a graduate, choose an eligible grade first; their previous graduation remains in history. Graduating again creates another milestone.

The Excel download includes birthday, age, grade, status and inactivity reason on Accounts, plus Graduations and Promotion history sheets. Full bank backups preserve all of these. Version 1.4 backups require version 1.4 or later to restore; compatible 1.3 backups restore with birthday and grade blank and active status.

## Export, restore and server moves

**Export:** In Manage bank, choose **Download bank backup**. Save the ZIP somewhere separate from the bank server. It includes the database (accounts, balances, card numbers, history, settings and audit records), custom branding, and format information. Active sign-in sessions are excluded. The Excel report is a human-readable report, not a restore backup.

**Restore:** Enter your volunteer name, select a bank backup ZIP (maximum 20 MB), and choose **Check backup & preview**. Review the account count, total Bucks, cards, transactions and backup date. Pause work at other stations, type **RESTORE**, and confirm. This replaces the entire current bank with the backup state: transactions made after that backup are lost. An exported blank/new bank is also a valid restore and would replace existing accounts with an empty bank, so check the preview carefully.

The app validates the archive paths, expanded size, SQLite integrity, supported schema, foreign keys, active card assignments, branding references and reconciliation of balances to transaction history before changing records. It writes restored records in one SQLite transaction. If another station changes records after the preview, the restore is rejected and must be previewed again. Uploaded previews expire after 15 minutes or a server restart/restore. Both current backups and ZIPs generated by the earlier app without a manifest are supported when their database structure is compatible.

**Recovery:** Before applying a restore, the bank saves one pre-restore recovery ZIP in the existing data volume. The operation stops if that copy cannot be saved. After restoring, Manage bank provides **Download pre-restore recovery copy**. Keep that download if you may need to undo the restore. This copy is overwritten by the next restore; it is not a scheduled backup system or protection against losing the server itself.

Sign-in sessions are cleared after a restore. Every station must reload, and sign in again if a password is enabled. Old browser tabs cannot submit transactions until they reload. The shared password comes from Docker configuration and is not changed or restored from a backup.

**Move servers:** Download a backup from the old server, start the app on the new server, and restore the ZIP through Manage bank. Verify a known child, balance and card before switching your hostname/tunnel to the new server. The Docker Compose port and named-volume configuration is unchanged.

**Upgrading from the old export feature:** Remove `-f compose.exports.yaml` from deployment commands and stop any external Drive/rclone synchronization you configured yourself. That Compose override and the `EXPORT_DIR`/`BANK_EXPORT_PATH` settings are no longer used. Existing export files are left intact. The app does not modify your external Drive account or scheduled host jobs.

## Development and checks

Python 3.13+ is recommended. Run `python bank.py` locally (default data folder: `./data`), then open `http://localhost:8080`. `DATA_DIR`, `PORT`, and `HOST` can override defaults. Never point a development instance at production data.

Run `python -m unittest discover -s tests -v` for the isolated backend suite. It creates temporary databases, not real children. See `VALIDATION.md` for the delivery checks and limitations.

Run `node --test tests/test_camera.cjs` for camera lifecycle tests and a real decoder check against the app's generated barcodes. Node is used only for development checks; the running Docker app does not require Node. The camera decoder and its licenses are bundled under `static/vendor/`.

## Private GitHub repository and GHCR

The project includes `.github/workflows/container.yml`. Once this source is pushed to a **private** GitHub repository, the workflow runs the Python and camera tests, builds a disposable container, and verifies that the actual container serves the packaged scanner JavaScript with the expected checksum. Only then does it publish to `ghcr.io/simpleitsystem/kidsway-bucks-bank` for `linux/amd64` and `linux/arm64`. The private repository is [SiMPLEiTSYSTEM/kidsway-bucks-bank](https://github.com/SiMPLEiTSYSTEM/kidsway-bucks-bank). Check its Actions run and package page for publication status.

Pushes to `main` publish `:latest` and `:sha-COMMIT`. Version tags such as `v1.4.0` publish the matching version tag plus a commit tag. Pull requests run checks without publishing. The workflow also supports manual runs. Publishing is gated to private repositories and uses GitHub's temporary `GITHUB_TOKEN` with `packages: write`; no registry password is committed. Action dependencies are pinned to verified commit SHAs. New GHCR packages are private by default; keep the package private in GitHub Packages. [GitHub's container publishing guide](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images).

After the first successful publish:

1. Sign Docker into `ghcr.io` using your GitHub username and a token permitted to read that private package (`read:packages` for a classic PAT). Use `docker login ghcr.io -u YOUR-USERNAME` interactively, or your secret manager with `--password-stdin`; do not paste tokens into command arguments or commit them. Organization SSO may require authorization for the token. [GitHub Container Registry authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
2. Set `BANK_IMAGE=ghcr.io/simpleitsystem/kidsway-bucks-bank:latest` in `.env` using the lowercase image name from the workflow. The source repo being private and the container package being private are separate settings; keep both private.
3. In the **same Compose project directory/name** as your existing deployment, run `docker compose -f compose.ghcr.yaml pull` followed by `docker compose -f compose.ghcr.yaml up -d`. Add your existing secrets override to both commands when applicable. `compose.ghcr.yaml` replaces the base Compose file; it is not an override of `compose.yaml`.
4. Keep the existing `bank-data` volume. The student fields are added automatically; accounts and cards are retained. Check `/health`, sign in through HTTPS, and test a card before the next service.

The image contains application source and supplied branding, not the live database, children, passwords or backups. `.gitignore` and `.dockerignore` exclude runtime records and secrets. The repository does not grant a public license for the ministry branding; third-party scanner license notices are included separately.

## What is intentionally out of scope

No bidirectional Excel/Sheets input, directory import, email, child login, individual volunteer roles, offline writes from disconnected devices, inventory/prize catalog, or cloud synchronization. All stations need a connection to the one bank server; an internet outage is fine if that local connection works. The app rejects stale balance/card edits from another station and protects retried identical transactions with idempotency keys. It does not replace tested backups, server patching, network access control, or physical scanner/printing acceptance tests.
