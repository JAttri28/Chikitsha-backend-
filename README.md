# Backend account activation

## Database upgrade

Back up the production database, then apply the additive migration from the
backend directory:

```sh
cd Backend
venv/bin/alembic upgrade head
```

The migration adds `users.password_set_at` and populates it only from a
historical, successfully used account-activation token (`used_at`). Accounts
without that evidence remain `NULL` and may require explicit reconciliation;
`is_active` and account creation time are not treated as proof of password
setup. Password hashes and clinical records are not modified.

The existing schema cannot identify every legacy account's password setup
state: users created before activation-token history was recorded have no
reliable completion marker. Before enabling the new login gate, reconcile those
accounts from a trusted source (for example, audited account-creation
credentials or a verified password-setup record). Keep unresolved accounts
`NULL`. For a user who can securely verify their existing password, use an
audited reconciliation operation that sets the marker without changing the
password hash. For an account whose password cannot be verified, obtain the
account holder's consent before issuing an activation/recovery token that will
replace the hash after successful setup. Do not infer completion from
`is_active`.

### Reconcile accounts whose existing passwords can be verified

After applying the reviewed migration, run the command from this directory.
Each target phone must be supplied explicitly; the operator must be an active
Admin and verify their own password; the existing password for each target is
prompted with terminal echo disabled; and the operator must type the exact
confirmation phrase. If any password check or confirmation fails, the
transaction is rolled back. Existing hashes are not rewritten.

```sh
venv/bin/python reconcile_legacy_accounts.py \
  --operator-phone 9915611601 \
  --phone 9915611601
```

Repeat `--phone` for every additional account to reconcile. The command records
an `AuditLog` entry linking the Admin operator to each reconciled account; it
never records entered passwords.

### Recover an account whose existing password cannot be verified

The account holder should use the existing **Forgot password?** flow. The
request response is identical for known and unknown phone numbers, requests
are rate-limited, and a one-time reset token is delivered only through the
configured account channel. A valid, unexpired token and the new password are
required before the password hash and `password_set_at` are updated together.
Recovery does not enable a disabled account. In production, configure a
verified email/SMS delivery provider; development token exposure remains
restricted to explicitly configured development/test environments.

## Create the first production Admin

Run this only after migrations have completed and the database has no Admin
account:

```sh
cd Backend
venv/bin/python bootstrap_admin.py
```

The command prompts for the initial Admin's name and phone number. Optional
`BOOTSTRAP_ADMIN_NAME`, `BOOTSTRAP_ADMIN_PHONE`, and `BOOTSTRAP_ADMIN_EMAIL`
environment variables can be used by a protected deployment job. It does not
accept or generate a default password. It prints a one-time activation token
after the account has been committed; deliver it to the Admin through a
protected channel and do not save it in deployment logs. A second bootstrap
attempt is rejected.

For development only, `venv/bin/python bootstrap_dev_admin.py` applies the same
activation flow and refuses to run unless `APP_ENV` is `development` or `test`.

### Reissue a compromised initial Admin activation token

Use this only for the existing, not-yet-activated Admin account, and only from
an interactive Railway Shell attached to the deployed backend:

```sh
python /app/rotate_admin_activation.py
```

Enter the Admin's registered phone number, then type `REISSUE` at the
confirmation prompt. The command stops unless exactly one Admin matches. It
uses the shared activation service, which enforces the rate limit, revokes
unused prior tokens, stores only the replacement token hash, and applies the
configured expiry. The account itself is not changed. The new token is printed
once to the interactive terminal after the transaction commits; keep it
private and do not copy it into chat, deployment logs, or files. Do not run
this command through a deployment/logging task or a non-interactive shell.
Then open `https://<backend-domain>/docs` and call `POST /api/v1/auth/activate`
with the token and a new password of at least 12 characters:

```json
{
  "token": "<new token from the interactive terminal>",
  "new_password": "<new password>"
}
```

Additional Admin, ASHA, and Doctor accounts are created by an authenticated
Admin in the application. An ASHA worker can register patients after recording
consent. Creation and authorized token-regeneration responses contain the raw
token once; the database stores only its SHA-256 hash. Activation tokens expire
after `ACTIVATION_TOKEN_EXPIRE_HOURS` (24 by default), and each account is
limited to five token issues per hour by default.

## Run and validate

Configure database, JWT, delivery, and provider credentials through the
deployment environment or a protected `.env` file. Production traffic must use
HTTPS at the application or its trusted reverse proxy.

### Deploy the API to Railway

1. Create a Railway project from this GitHub repository and deploy the backend
   service from the repository root. Railway uses the included `Dockerfile` and
   [`railway.json`](./railway.json).
2. Add Railway PostgreSQL and Redis services. In the backend service, set
   `DATABASE_URL` to `${{Postgres.DATABASE_URL}}` and `REDIS_URL` to
   `${{Redis.REDIS_URL}}`. Replace `Postgres` and `Redis` with the exact service
   names if you named them differently.
3. Set these backend service variables:

   ```env
   APP_ENV=production
   JWT_SECRET_KEY=<a unique, randomly generated secret>
   TOKEN_DELIVERY_MODE=provider
   ENABLE_DEV_TOKEN_EXPOSURE=false
   CORS_ALLOWED_ORIGINS=https://<your-frontend-domain>
   ```

   Store secrets using Railway's variable UI; do not commit them to the
   repository. Set up a verified SMS or email provider before relying on
   account activation, password recovery, or notifications.
4. For report storage without Azure credentials, follow the local-storage
   setup below before deploying. It requires a Railway volume.
5. Deploy. The Railway config runs `alembic upgrade head` as a pre-deploy
   command and checks `/ready`, which requires both PostgreSQL and Redis to be
   reachable. Do not also run migrations from the API start command.
6. After the first successful deployment, create the initial Admin from an
   interactive Railway Shell with `python /app/bootstrap_admin.py`. Deliver
   the one-time activation token through a protected channel; do not put it in
   deployment logs.

The API container can run without the optional Celery services, but appointment
reminders and scheduled follow-up notifications require separate Railway
services using this repository: run
`celery -A app.worker.celery_app:celery_app worker --loglevel=INFO` for a worker
and `celery -A app.worker.celery_app:celery_app beat --loglevel=INFO` for the
scheduler. Configure the same database and Redis variables on both services.
Configure an SMS/email provider if those tasks must send messages.

### Local report storage on Railway (demo use)

For a short-lived demonstration using synthetic data only, configure the
backend service variables as follows:

```env
APP_ENV=production
STORAGE_PROVIDER=local
DEMO_ALLOW_LOCAL_STORAGE_IN_PRODUCTION=true
MEDIA_ROOT=/app/storage/reports
RAILWAY_RUN_UID=0
```

This explicit override is disabled by default. Create a Railway volume
attached to the backend service and mount it at `/app/storage/reports` before
deploying. `RAILWAY_RUN_UID=0` lets the container entrypoint set the mounted
directory's ownership, then it drops privileges and runs the API as `appuser`.
The volume persists across deployments but is attached to one service and is
not shared across replicas. Without the volume, report files can be lost when
Railway replaces the container. Do not use this mode for real patient reports
or other production data; use Azure Blob Storage or another durable,
multi-replica object store instead.

For the local Compose deployment, run these commands from `Backend` and keep
the explicit project name so this application does not connect to another
Compose project:

```powershell
docker compose -p swasthyasetu-new -f compose.yaml up -d --build
docker compose -p swasthyasetu-new -f compose.yaml ps
Invoke-WebRequest http://127.0.0.1:8001/health
Invoke-WebRequest http://127.0.0.1:8001/ready
```

The host API port is `8001`; the container listens on `8000`. `/health` is
liveness-only and `/ready` checks PostgreSQL and Redis. Do not run Alembic
migrations as part of normal application startup.

```sh
cd Backend
venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
venv/bin/python -m pytest -q
```

Run the Flutter app from the repository root with the platform-specific API
base URL:

```powershell
cd ..
flutter run -d chrome --dart-define=API_BASE_URL=http://127.0.0.1:8001/api/v1
flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001/api/v1
flutter build appbundle --release --dart-define=API_BASE_URL=https://YOUR_PRODUCTION_DOMAIN/api/v1
```

The Admin user list and ASHA patient list show activation status. Account
creators can regenerate a token only for an account whose initial password has
not been set; ASHA workers can do so only for patients they registered.
Activation is available at the sign-in screen's “Have an activation token?”
link. New accounts remain unable to sign in until a password is successfully
set, even if an Admin enables the account.

## OpenSMS phone OTP gateway

Phone OTP login is backend-managed and does not send OTP traffic directly from
Flutter. Configure the gateway only in the backend environment:

```env
OPENSMS_BASE_URL=
OPENSMS_API_KEY=replace-with-the-key-generated-by-the-phone-app
OPENSMS_TIMEOUT_SECONDS=10
OPENSMS_ENABLED=false
OTP_HMAC_SECRET=SET_LOCALLY
```

The installed API contract and backend-container TCP route have been verified:
the gateway sends `POST /sms/` with a bearer authorization header and JSON
`number`/`text` fields. The TCP check does not verify HTTP delivery. A 2xx
response means only that the HTTP request was accepted; it is not a delivery
receipt. A timeout or upstream 5xx has an ambiguous outcome: the OTP remains
verifiable and the endpoint returns a neutral 202 response. The gateway makes
one request without automatic retries. Keep `OPENSMS_ENABLED=false` until the
backend API container has the locally configured API key and OTP HMAC secret,
then enable it only for that container. Never share either secret or include
real values or device-specific Tailscale addresses in shared documentation.

The phone API uses HTTP locally. Never configure a Wi-Fi/LAN address or send
the API key over unprotected HTTP. Use a verified Tailscale IP on port `9292`
only when Windows, Docker, and Android are connected to the same authenticated
Tailscale network, or use an HTTPS gateway with a valid trusted certificate.
The backend rejects HTTP gateway URLs outside Tailscale's overlay IP ranges.
This guard does not establish that Docker traffic traverses that encrypted
route. Do not expose port `9292` publicly.

The currently assumed request shape is:

```json
{"number":"+919000000001","text":"Your SwasthyaSetu login OTP is 123456. It expires in 5 minutes."}
```

The request uses `Authorization: Bearer <backend API key>`. Compose injects
OpenSMS credentials and `OTP_HMAC_SECRET` only into the API container; worker
and scheduler receive empty values. OTP values are cryptographically
generated, stored only as HMAC hashes in Redis, and are not logged. New OTPs
use the dedicated HMAC secret; unversioned, still-active OTP state from before
the key transition remains verifiable with its legacy key until expiry. If
Redis or the dedicated key is unavailable for a new request, OTP requests fail
closed with HTTP 503.

OTP requests are limited in Redis to five per phone number and ten per client
IP in a rolling 15-minute window. A 60-second resend cooldown and five-minute
OTP expiry remain in force; verification permits five attempts. A provider
401/403 is reported as an authentication failure and the unsent OTP state is
removed. Do not retry until the OpenSMS API key is corrected.

If OpenSMS returns HTTP 401, verify the key in the OpenSMS Android app and
replace `OPENSMS_API_KEY` locally in `Backend/.env`; never paste it into chat or
documentation. Swagger's browser authorization is separate from the backend
credential. The documented API has no read-only authentication check, so do
not test a key by calling `POST /sms/`. Recreate only the API service after
updating the local setting.

## Health Agent

The existing LangGraph Health Agent is exposed through authenticated endpoints:

- `POST /api/v1/ai-agent/chat`
- `GET /api/v1/ai-agent/conversations`
- `GET /api/v1/ai-agent/conversations/{conversation_id}/messages`

The feature is disabled by default. Keep `AI_AGENT_ENABLED=false` until the
deployment's privacy, consent, and safety checks are complete. To enable it,
configure `GROQ_API_KEY` only in the backend deployment environment, then set
`AI_AGENT_ENABLED=true`. `GROQ_MODEL` defaults to
`openai/gpt-oss-120b`; `GROQ_BASE_URL` defaults to Groq's OpenAI-compatible
endpoint. Never place the provider key in Flutter configuration.

Patient-linked context is only supplied after a patient's explicit
`AI_HEALTH_DATA_PROCESSING` consent and a current self, ASHA-assignment, or
doctor authorization check. The app explains that relevant health information
and conversation messages are processed by Groq and that conversations are
stored by SwasthyaSetu. Consent withdrawal blocks further patient-context use
and access to linked conversation history; it does not delete already-stored
messages. Generic conversations without a selected patient do not load health
records. The agent's emergency screening runs before provider generation, so
emergency guidance does not require Groq availability.

Only patients, authorized ASHA workers, and doctors may use the endpoints;
administrators are not granted clinical AI access. The Health Agent provides
general information and summaries, not a confirmed diagnosis or a prescription.

## LGD location master

The location tables use Local Government Directory (LGD) codes from the
Ministry of Panchayati Raj. The additive migration creates nullable profile
references and location master tables without changing legacy patient/ASHA
address text. The authenticated lookup routes are
`/api/v1/locations/states`, `/districts`, `/subdistricts`, and paginated
`/villages`. ASHA/Admin users can submit a missing-village request; only Admins
can review it. Approval does not add an unverified location to the master.
The Flutter selector uses the SwasthyaSetu API and PostgreSQL, not a public
third-party API. Location selection is manual and does not request GPS access.

### Imported snapshot and source limitations

The database currently contains the **secondary-source candidate snapshot**
published by [ramSeraph/opendata](https://github.com/ramSeraph/opendata), in
its [`lgd` directory](https://github.com/ramSeraph/opendata/tree/master/lgd).
It is not a direct government export, is not government-certified, and is not
claimed complete or current. The source repository's `UNLICENSE` must not be
assumed to license the underlying government-derived dataset.

- Snapshot date: `2026-11-27`
- Converter commit: `30dbb16cb1eb7ef1342908a0096bb2ddfbe12d4a`
- Imported at: `2026-11-27T14:18:34.741514+00:00`
- Import version: `ramseraph-opendata-lgd-2026-11-27-30dbb16`
- Recorded source URL: <https://github.com/ramSeraph/opendata/tree/master/lgd>
- Detailed source files, checksums and limitations:
  [`data/lgd/source/staging_provenance.json`](data/lgd/source/staging_provenance.json)

The repository README describes an upstream scraper using Tesseract CAPTCHA
solving. This integration used the already-published release assets and did
not run that scraper or solve a CAPTCHA; the upstream collection method
nevertheless remains a provenance concern. The snapshot contains 677,748
villages. The LGD dashboard previously observed on 2026-11-27 at 16:01 IST
reported 677,758 village entities, a 10-record difference. Completeness against
that later dashboard figure is not established.

The original staged source archives, Parquet assets, manifests, normalized
CSVs, and provenance record remain under `data/lgd/`. Normalized CSV SHA-256:

| File | SHA-256 |
|---|---|
| `states.csv` | `61ca1e61f48a1d971eae542ebfcba05d8639427a9bbc145191adb78b534a765a` |
| `districts.csv` | `99759f37119d132ce45a9894685e111c881fda9badff0b0c82fbd28f1023dc6c` |
| `subdistricts.csv` | `8e7a13b2964ddbdcda869d642ad26419a9178e7795e58c8e0a5410a1bb2c9c42` |
| `villages.csv` | `cb5a96cca72626fb65395553e6a12890eb4a148610092a29222eb35e84ba2eb3` |

The imported database counts are 36 States/UTs, 790 districts, 7,112
sub-districts, and 677,748 villages. The initial import inserted 685,686
records, updated 0, left unchanged 0, and rejected 0. A repeated import of the
same version inserted 0, updated 0, left 685,686 unchanged, and rejected 0.
The import ledger retains the per-run counts. Rajasthan (LGD state code `8`)
has 41 districts, 425 sub-districts, and 52,597 village rows in this snapshot.

Administrative `is_active` is `NULL` for all 685,686 imported rows because the
source does not supply an administrative active/inactive flag. Village
`source_status` is retained separately (`Inhabitant`, `Un-Inhabitant`, or
`Forest`); it is not interpreted as administrative status. The source
`source_category` is also retained separately (`Rural`, `Urban`, `Unmapped`,
`Both`, or source-spelled `unmapped`). Do not infer an active flag from these
classifications. LGD local-body/ward records are not included in this import.

### Validating and importing future snapshots

Review the LGD portal and OGD catalog monthly. Prefer an authorized direct
government export when one is available. If a normal portal download requires
CAPTCHA, perform it manually; do not automate, evade, or proxy around access
controls. Preserve the original source files and record the actual source,
collection/download date, version, converter (if any), and SHA-256 checksums.
Do not treat a mirror as official or rely on it at runtime. Review source
licensing rather than assuming the repository licence covers the data.

Normalize UTF-8 CSVs using these headers and keep every LGD code as a string:

```text
states.csv:       lgd_code,name,status
districts.csv:    lgd_code,state_code,name,status
subdistricts.csv: lgd_code,district_code,name,status
villages.csv:     lgd_code,subdistrict_code,name,status
```

`status` and `replaced_by_lgd_code` are optional. Recognized active/inactive
values are mapped to booleans; blank or explicit unknown values remain `NULL`.
The mirror-specific `source_village_status` and `source_village_category`
columns are optional and stored separately. Validate required columns,
checksums, unique codes, parent references, and counts before writing.
`--validate-only` performs these checks without database access.

Back up and verify the intended `healthcare` database before any schema/data
write. The location migration is additive. For a new snapshot, use a unique
version and preserve all files/provenance; rerunning the same version is
idempotent and adds a run-count entry without duplicating location rows. The
importer never deletes rows absent from a later snapshot or changes existing
patient, user, role, assignment, or clinical records.

The backend image includes `import_lgd_dataset.py`. From `Backend`, validate
the staged canonical files before importing them (mount the local directories
read-only into the one-off container):

```powershell
docker compose -p swasthyasetu-new -f compose.yaml run --rm --no-deps `
  -v "${PWD}\data\lgd\normalized:/app/lgd-normalized:ro" `
  -v "${PWD}\data\lgd\source\staging_provenance.json:/app/staging_provenance.json:ro" `
  backend python import_lgd_dataset.py --validate-only `
  --states /app/lgd-normalized/states.csv `
  --districts /app/lgd-normalized/districts.csv `
  --subdistricts /app/lgd-normalized/subdistricts.csv `
  --villages /app/lgd-normalized/villages.csv `
  --provenance /app/staging_provenance.json
```

After confirming a fresh, readable backup and reviewing the source, run the
import with `--version`, `--downloaded-at`, the same CSV paths, and
`--provenance`. The importer checks hashes and hierarchy before its single
transaction and prints inserted/updated/unchanged/rejected totals. Use a new
version for a new snapshot. When an authorized official export becomes
available, replace the mirror candidate with that export only after its source
and licence are documented and its row counts/relationships are independently
validated; do not silently merge snapshots from different sources or versions.
