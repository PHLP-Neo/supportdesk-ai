# SupportDesk AI deployment runbook

Last updated: 22 December 2026 (Asia/Shanghai).

## Current status

The hosted demo runs **v1.0.0-rc.2** at [supportdesk.phlpneo.com](https://supportdesk.phlpneo.com/). The API, frontend, classifier worker, and dispatcher were deployed from commit `abdfe2a` on 20 December 2026. The database is at Alembic revision `361c0597aa1c`. After cutover, the public health and storage checks passed, and a visitor received a category suggestion without manual dispatch.

### Hosted rc.1 cutover and recovery points (19 December 2026)

- At 21:14 Asia/Shanghai the API and frontend cutover completed. PostgreSQL 17 with pgvector 1.0.0, service `db-rc`, reached Alembic revision `7b177b31017d` on a separate volume. The original PostgreSQL volume was retained. Public health and the SeaweedFS bucket check passed. Staff downloaded an existing attachment through the public site by 21:18.
- The final paired PostgreSQL and SeaweedFS backup passed SHA-256 verification on the VM and again after copying to a separate machine. The pinned rollback image is `supportdesk-ai:rollback-v0.5.0-before-v1.0.0-rc.1`. The former frontend release and original database volume are also retained. Once public writes resume, a database rollback to the original volume loses later writes. Preserve and account for those writes before any database rollback.
- At the rc.1 cutover, the frontend symlink pointed to the v1.0.0-rc.1 release. At the rc.1 cutover, the service definitions were the base `compose.yaml` plus `compose.cutover.yaml`, `compose.classifier-rehearsal.yaml`, `compose.classifier-api.yaml`, and `compose.classifier-dispatcher.yaml` from the release directory.

### Hosted self-service classification (19 December 2026)

- The manually dispatched hosted rehearsal produced a suggestion in 27.1 s on the first job and 2.7 s on the next job, measured from dispatch. The agent overrode the suggestion on ticket #34, and the audit row recorded the proposed and saved categories and the model version.
- At 22:39 Asia/Shanghai a fresh visitor sandbox produced a bug suggestion for ticket #40 without a manual publish. Job #3 succeeded on its first attempt and the saved category stayed unclassified. The visitor estimated 5 to 15 s from click to display.
- The classifier worker runs with one Celery slot and a 336 MiB memory limit. The hosted manual rehearsal peaked at 316.5 MiB, with no limit or OOM events. In the post-job snapshot, the worker, classifier-only dispatcher, and Redis used about 307 MiB combined. Redis and both job services have no published host ports. All three were confirmed running with `restart: unless-stopped`. Recovery after a host reboot remains unverified.
- The dispatcher regression passed 281 backend tests and [Application CI](https://github.com/PHLP-Neo/supportdesk-ai/actions/runs/50498072803). The hosted demo verifies the visitor workflow. The separate GCP benchmark below measures the paced ticket workload.

### Admin background jobs dashboard (19 December 2026)

Verified locally at 17:16 Asia/Shanghai on commit `e68a666`. Administrators can list and filter jobs within their organisation and retry failed jobs. Backend tests covered role and organisation boundaries, filtering, pagination, and retry. Playwright verified that a retried job moves from Failed to Queued using controlled job responses. The full local regression passed with 280 backend tests, 18 Playwright tests, and a clean frontend build and lint run.

### GCP 10-user benchmark (19 December 2026)

Completed at 07:33 UTC. Three five-minute measurement windows on a regenerated 10,000-ticket fixture recorded 8,854 requests and zero failures. Throughput was 9.83–9.84 req/s, read p95 was 19.98–20.74 ms, and public comment p95 was 20.47–20.82 ms. Raw evidence was copied to Cloud Shell before both temporary VMs were stopped.

### Classifier evaluation and agent correction (19 December 2026)

The frozen TF-IDF + LinearSVC candidate scored 0.6263 macro-F1 on 142,320 official held-out issues, compared with 0.5503 for logistic regression and 0.1722 for the majority baseline. Excluding 896 rows that shared an ID or normalized text with the training or development sample gave a macro-F1 of 0.6262. Question recall was 25.6% and documentation recall was 35.0%.

At 19:46 Asia/Shanghai, the local agent workflow verified that a queued suggestion left the saved category unchanged until the agent clicked Save changes. For ticket #225, the agent changed the suggestion from feature to bug. Audit feedback recorded the override and model version `nlbse-tfidf-linear-svc-v1`.

At 20:01 Asia/Shanghai, the [classifier worker image](../Dockerfile.classifier-worker) loaded the frozen artifact from a read-only mount and reproduced the local prediction with networking disabled. The image pins scikit-learn 1.9.1 and joblib 1.6.0. The artifact used in the smoke test had SHA-256 `246c156dacc33f89c35c8272dbefd0351034003098c17782b41b9512d330fec7`.

At 20:15 Asia/Shanghai, the worker consumed classifier job #1 from Redis and persisted the versioned suggestion in PostgreSQL on its first attempt. Synthetic ticket #32 retained its category and version. The worker, Redis, and PostgreSQL ran in the isolated local recovery project.

### Local pgvector and hybrid retrieval readiness (18 December 2026)

- Tested PostgreSQL 17 with pgvector 1.0.0 using image digest `sha256:5b07d56d9dff59b4dcfa6bb385f1870c9c4a2f30389bab4444e8d361e0739061`. Restored a logical copy of `supportdesk_e2e` into a disposable container and preserved current snapshot 5 with 30 revisions and 178 chunks. A fresh database reached migration `7b177b31017d` and `alembic check` found no schema drift. Repeated embedding imports kept 178 rows.
- At commit `2ec5bfb`, 277 backend tests passed. Local staff search and synchronous and queued drafts used the real offline query encoder and stubbed generation. The queued smoke invoked the worker function directly. An unpublished version returned no passages and its draft request did not call the provider. Scoped regression tests also covered other organisations, superseded publications, and retired sources.
- The staff API evaluation saved 75 retrieval records across 25 development cases. Exact evidence hit@5 on the 23 answerable cases was 1/23 for full-question keyword search, 19/23 for pgvector, and 21/23 for hybrid. Median API latencies were 64.8, 58.3, and 131.4 ms respectively with the model preloaded. The unpublished-version control returned zero results in all three modes. The unsupported-topic control returned five candidates in both vector modes. Draft abstention on that case remains to be scored.
- Hybrid retrieval is opt-in. The v1.0.0-rc.1 database supports pgvector. Before enabling hybrid retrieval on the hosted demo, verify cold startup, warm response times, memory and swap on the VM. Local Windows model load took 24.59 s and warm encoding took 0.02 s. Keep the existing keyword fallback available during rollout.

### Held-out retrieval and draft evaluation (18 December 2026)

- The local 50-case development run and frozen 30-case held-out run used snapshot 5. On the held-out answerable cases, exact hit@5 was 2/20 for full-question keyword search, 18/20 for OR keyword, and 19/20 for both pgvector and hybrid. Held-out MRR@10 was 0.1000, 0.7500, 0.7392, and 0.7875 respectively. Median warm search API latency was 59.3, 88.1, 50.6, and 119.3 ms respectively.
- Paired draft runs used the same live model with pgvector and OR-keyword context. Both generated answers for 19 of 20 answerable cases and abstained on all ten negative controls. All four unpublished-version requests abstained without contacting the provider. A citation review found that OR keyword answered one TestClient question correctly despite missing supporting evidence in its citations.
- Pgvector remains the provisional rollout candidate based on held-out hit@5 and warm search latency. Hybrid ranked relevant passages earlier on average. Hosted semantic retrieval is a separate rollout decision. The staff API timeout and both synthetic instruction-in-document checks passed in a disposable database. The simulated timeout returned HTTP 503, the instruction-only case abstained, and the mixed-evidence case returned a cited draft without the marker. The ticket and conversation stayed unchanged in all three checks. VM resource checks remain pending.

### v0.3.0 visitor demo deployment

**v0.3.0 went live on 14 December 2026** at [supportdesk.phlpneo.com](https://supportdesk.phlpneo.com). The release uses commit `d749ad7b4e933b035999168984cb72e1ce67e94a`, verified by [Application CI #62](https://github.com/PHLP-Neo/supportdesk-ai/actions/runs/49254148081).

1. Build the Linux amd64 API image and frontend archive from the same committed source. Verify the SHA-256 manifest before loading the image on the VM.
2. Take a fresh PostgreSQL dump and verify the off-host copy. Rehearse migration `606fa552fb97` to `ed63a9d7efba` on a restored database. The rehearsal preserved 2 organisations, 6 users, 4 tickets and 1 attachment record. All existing organisations retained a null demo expiry.
3. Keep the current API image and frontend symlink target for rollback. Apply the migration in a one-off container using the v0.3.0 image. Run `python -m alembic check` and confirm health before switching the live API and frontend.
4. Deploy the image and frontend with `VISITOR_DEMO_ENABLED=false`. Verify public health, confirm the demo button is hidden, and exercise ordinary sign-in and an existing attachment download.
5. Enable the demo for a smoke test by recreating only the API. Use two independent browser profiles. Verify ticket creation and refresh, same-ticket access after switching roles, saved agent changes in the customer view, cross-sandbox denial, and hidden attachment uploads. Persist `VISITOR_DEMO_ENABLED=true` in the private VM environment after acceptance.

Nginx limits the exact `/api/v1/demo/start` path by client IP. The zone in `/etc/nginx/conf.d/supportdesk-demo-limit.conf` uses `rate=1r/m`. The HTTPS location uses `burst=1 nodelay` and returns `429` when the limit rejects a request. Three rapid HTTPS probes returned `404`, `404` and `429` while the demo was off. The app has a separate ten-sandbox cap. An active visitor cookie can reuse its sandbox, and expired sandboxes are reclaimed on a new start.

The production smoke test used ticket 10. Reload preserved the ticket and visitor session. A second visitor could neither list nor directly open the ticket. The first visitor changed its priority as an agent and saw the same value after switching back to customer. Uploads remained disabled. The developer saved the enabled flag in the VM environment. Public health and demo status were checked after enablement.

To disable the demo, set `VISITOR_DEMO_ENABLED=false` in the VM environment and recreate only the API. For a full rollback, restore frontend target `/var/www/supportdesk-ai/releases/20261214T041417Z`, retag `supportdesk-ai:rollback-v0.2.0` as `supportdesk-ai:dev` and recreate only the API. Keep the additive expiry migration and both storage volumes. Confirm public health and verify the regular sign-in flow after rollback.

**v0.2.0 went live earlier on 14 December**, using commit `5c3b986` and Application CI #46.

### v0.2.0 attachment deployment

1. Preserve the current image, frontend symlink target, Compose file, private environment and Nginx configuration. Create a PostgreSQL custom dump and verify the off-host copy by SHA-256. Rehearse restoration and migration in a separate database. Keep secrets and dumps outside Git.
2. Build the backend and frontend locally from the same commit. Transfer both archives and compare their SHA-256 checksums with the local manifest before loading the image. The public API uses the Compose tag `supportdesk-ai:dev` pointing to `supportdesk-ai:v0.2.0`.
3. Set `client_max_body_size 6m;` in the HTTPS server block. Validate and reload Nginx. Each upload request carries one file up to 5 MiB. Each ticket allows three files.
4. Configure unique production `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY` and `STORAGE_BUCKET` in the VM's private `.env`. Retain the HTTPS origin and secure session cookies. Start only storage with `sudo docker compose up -d --no-deps storage`. SeaweedFS 4.57 persists data in `storage_data` at `/data`. The API uses `http://storage:8333`. The host binding is loopback only.
5. Use a temporary Compose override pointing the API to the new image. Run `python -m backend.check_storage` and `python -m backend.check_storage_roundtrip` in one-off API containers before upgrading. Verify the starting revision, run `python -m alembic upgrade 606fa552fb97` and `python -m alembic check`. The migration from `5150cfcaf953` preserved 2 organisations, 6 users, 3 tickets, 2 comments and 1 audit event. The new attachments table was empty.
6. Retag the verified release as `supportdesk-ai:dev` and recreate only the API with `sudo docker compose up -d --no-build --no-deps --force-recreate api`. Verify public health and storage before switching the frontend symlink as described below.

### Production checks and recovery

The customer uploaded a 27-byte text file to ticket 4, refreshed and downloaded it. Its SHA-256 matched the original. The developer reported the account checks passed. The denied request returned "Ticket not found". After upload, `sudo docker compose exec api python -m backend.reconcile_attachments` reported one record, one object and zero orphan or missing candidates. This command compares keys only and never deletes files.

A post-test snapshot showed 87.41 MiB for the API, 71.16 MiB for storage and 17.97 MiB for PostgreSQL. The host reported 524 MiB available and 235 MiB swap used. Sustained load remains unmeasured.

For rollback, restore the previous frontend symlink, retag `supportdesk-ai:rollback-v0.1.0` as `supportdesk-ai:dev` and recreate only the API. Preserve the additive table and storage volume. A PostgreSQL dump excludes the file bytes. Back up both stores and rehearse recovery together before relying on attachment recovery.

## Local attachment recovery rehearsal (14 December 2026)

The Playwright environment retained all 11 files after container replacement. A separate restore then recovered all 11 files from backups. The original volume stayed intact throughout.

| Resource | Playwright source | Isolated restore |
|---|---|---|
| PostgreSQL database | `supportdesk_e2e` | `supportdesk_recovery` |
| Compose project | `supportdesk-e2e` | `supportdesk-recovery` |
| SeaweedFS 4.57 host port | 8334 | 8335 |
| Docker volume | `supportdesk-e2e_storage_e2e_data` | `supportdesk-recovery_storage_e2e_data` |

Both instances use the bucket name `supportdesk-e2e`. Keep test credentials separate from production.

1. Pause test runs and other writers for the entire backup. Record the attachment count, keys, sizes and SHA-256 values. Verify the source bytes before backup.
2. Create a custom PostgreSQL dump with `pg_dump -Fc`. Stop only the source storage service, mount its volume read-only in a helper container and archive its contents with `tar --sparse -czf`. Restart the source service even if archiving fails. Verify both archive checksums before restoring.
3. Restore the dump into a fresh database with `pg_restore --exit-on-error --single-transaction`. Use a separate Compose project and host port. Create the recovery container without starting it, confirm the new volume is empty and extract the storage archive there. Start the recovery service.
4. Point the checks at the recovered database and storage endpoint. Verify the migration revision, run `python -m backend.check_storage` and `python -m backend.reconcile_attachments`, then download each object. Compare byte length and SHA-256 against the restored rows and compare the resulting manifest with the pre-backup baseline.

The restore used revision `606fa552fb97`. All 11 keys matched with zero missing or orphan candidates. Every file passed both byte checks. In database object-key order, the SHA-256 of the concatenated UTF-8 keys and corresponding lowercase file digests matched the source at `4995470eab04be89a8610021d1a8a0674371b8bada14535ef25548a72110db2b`. This digest belongs to the original fixture set. Generate a fresh baseline when fixtures change.

This exercise covered local recovery with writes paused. Production still needs a coordinated off-host backup of both stores and an isolated restore drill using that backup.

## Combined restore and upgrade rehearsal (19 December 2026)

Completed at 16:03 Asia/Shanghai. Verified the PostgreSQL and SeaweedFS backup checksums, then restored both archives into an isolated local Compose project. At `ce41ac3558cc`, all three recovered attachments matched the source manifest, with zero missing or extra objects. Upgraded the recovered database to `7b177b31017d`, confirmed no schema drift with `alembic check`, and downloaded all three attachments again. Every size and SHA-256 digest still matched the source.

At 16:32 Asia/Shanghai, the release-candidate API started against the upgraded recovery copy. Staff sign-in, access to ticket #3, and download of attachment #1 passed. The downloaded file matched the recovered size and SHA-256.

### v0.1.0 release record

- The VM switched from `84824b9` to a detached checkout of `7ea16f2`. Both archives were built locally and passed `sha256sum -c` on the VM.
- A custom-format PostgreSQL 17 dump was copied off-host and its SHA-256 verified. Restoring to `supportdesk_restore_test` and rehearsing the two migrations preserved counts of 2 organisations, 6 users and 2 tickets. Production showed the same counts immediately after migration, with zero comments and audit events. Alembic reported no schema drift.
- The public API exposed ticket updates, comments, history and assignees. The developer confirmed ticket creation, assignment, priority and status changes, public replies, staff-only notes, customer-visible history and isolation from an agent in another organisation. The two-tab stale-write check was performed locally.

| Artifact | SHA-256 |
|---|---|
| `supportdesk-api-v0.1.0.tar.gz` | `60fbbe03720f74944b3f1307489f8a2f665c8c831094d46af83b96c266a9aabd` |
| `supportdesk-frontend-v0.1.0.tar.gz` | `f9bb2d5e7560d015dacf909a18341c478d582ebfaef81220367ca077d2843ed3` |

### Local verification through 13 December

- The developer reported 129 passing pytest cases against PostgreSQL, including organisation boundaries, staff-only notes, rollback on audit failure and two concurrent updates. Frontend build and lint passed.
- Manual checks covered assigning and clearing an agent, changing several fields in one save, clearing a category and cycling through open → in progress → resolved → open. The customer view hid the editor. A stale save in a second tab showed a conflict warning and preserved the first tab's change.
- Four Chromium tests passed locally, covering the sign-in page, customer persistence, staff actions and note privacy, and stale edits. [Application CI](https://github.com/PHLP-Neo/supportdesk-ai/actions/runs/49065810076) passed for the release commit, including backend tests, frontend build and lint, and browser tests.

### Initial public deployment (8 December)

Verified through the developer's terminal output and browser checks:

- Oracle VM running Ubuntu 24.04 LTS on x86-64.
- Docker Engine and Compose installed; `hello-world` completed successfully.
- PostgreSQL 17 and FastAPI running in separate Compose containers.
- Alembic migration and demo-account commands were issued during setup. Successful login and ticket creation demonstrate that the required schema and accounts are present; retain migration output separately for a formal deployment record.
- `/health` returns `{"status":"ok"}` on the VM.
- Through an SSH tunnel, a customer created ticket 1, titled `Oracle VM persistence check`, with HTTP 201 and retrieved it with HTTP 200.
- A direct SQL query executed on the VM confirmed that ticket in the VM's PostgreSQL database.
- GoDaddy DNS points `supportdesk.phlpneo.com` to the VM; public HTTP and HTTPS connectivity were demonstrated.
- Host iptables and the attached Oracle security list allow TCP ports 80 and 443.
- Nginx terminates HTTPS and proxies requests to the loopback API port. The developer reported the public health/Swagger and ticket workflow working.
- Application settings were checked inside the VM's API container: the allowed origin is `https://supportdesk.phlpneo.com` and secure cookies are enabled.
- Certbot's renewal dry run succeeded and `certbot.timer` has a scheduled run. This verifies simulated renewal and scheduling, not a completed unattended live renewal.
- React/TypeScript frontend deployed as static files served by Nginx at the public root URL, using Bootstrap 5.3.8 and the personal website's charcoal theme.
- After deployment, the developer confirmed login, ticket creation through the product UI, detail retrieval, persistence after browser refresh, and logout. The supplied screenshot also shows the signed-in customer and an existing VM ticket in the product UI. This is a manual acceptance check, not an automated browser test or a latency measurement.

Initial Compose source commit deployed: `4f06bde` (`Run FastAPI backend alongside PostgreSQL in Compose`). A later configuration commit enabled deployment-specific origins and secure cookies; its hash was not captured in the shared output. The image was built on the developer's computer and transferred manually. The mutable image tag alone does not establish its source revision.

The initial release did not capture a frontend source revision or artifact checksum. The v0.1.0 record above includes both.

## Host and resource decisions

| Item | Current configuration |
|---|---|
| VM name | `supportdesk-ai` |
| Provider / region | Oracle Cloud / Australia Southeast (Melbourne) |
| Shape | `VM.Standard.E2.1.Micro` |
| Physical memory | Approximately 1 GB; Linux reports 952 MiB |
| CPU | Micro shape baseline of one-eighth OCPU, with bursting; the console's OCPU count is not a dedicated full core |
| Root filesystem | Approximately 45 GB |
| Swap | 4 GiB at `/swapfile` |
| VM repository | `~/supportdesk-ai` |
| Public hostname | `https://supportdesk.phlpneo.com` |

A1 provisioning attempts with 2 OCPUs / 12 GB and 1 OCPU / 6 GB failed with out-of-capacity errors. The micro VM was retained to continue deployment. No user-facing feature has been removed on the basis of this hardware decision. Build and training work should run on the developer's computer or CI where practical.

Observed after starting both containers: roughly 545 MiB available host RAM and 33 MiB swap used. These are dated snapshots, not capacity guarantees. An initial connection reset occurred before the successful health check; subsequent logs showed normal Uvicorn startup.

## Network layout

```text
Developer browser: http://127.0.0.1:8001
  -> local SSH port forward
  -> VM 127.0.0.1:8001
  -> API container :8000
  -> Compose service db:5432
  -> PostgreSQL named volume
```

The host also publishes PostgreSQL at `127.0.0.1:55432`. Both published ports are loopback-only. The container's `0.0.0.0:8000` listener does not itself make the API publicly accessible through the host.

The configured public paths are HTTPS -> host Nginx -> frontend static files for the UI, and HTTPS -> host Nginx -> loopback API port -> PostgreSQL for `/api/` requests. Health and API documentation requests are also proxied. The SSH tunnel remains an optional diagnostic route. The existing personal website's DNS records are separate.

## Preparing a replacement host

Use Ubuntu 24.04 LTS x86-64 for the current image. An ARM host requires an ARM64-compatible image build. Save the SSH private key securely outside Git.

Check the host before configuring it:

```bash
uname -m
free -h
swapon --show
df -h /
```

On the current host, a 4 GiB swap file was created with:

```bash
sudo test ! -e /swapfile && sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
```

These are initial-setup commands. Stop if the filename already exists or any command fails; do not reformat an existing swap file. Persist it with:

```bash
grep -qE '^/swapfile[[:space:]]' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

Check `free -h`, `swapon --show`, and the `/etc/fstab` entry. Swap activation after a VM reboot was verified. Swap provides a slower overflow buffer; it does not provide extra CPU or equivalent physical RAM.

Install Docker Engine, Buildx and the Compose plugin using [Docker's official Ubuntu apt-repository instructions](https://docs.docker.com/engine/install/ubuntu/). Then:

```bash
sudo systemctl enable --now docker
sudo docker run --rm hello-world
sudo docker compose version
```

## Repository and secrets

On the VM:

```bash
git clone https://github.com/PHLP-Neo/supportdesk-ai.git
cd ~/supportdesk-ai
umask 077
cp -n .env.example .env
vim .env
chmod 600 .env
```

Replace the password placeholder with a new, long database password for this host. Do not copy a local development password by default. `.env` is ignored by Git and excluded from the Docker build context. Never commit it or an SSH private key. The runbook intentionally omits the public IP: obtain it from the instance details and substitute it for `<VM_PUBLIC_IP>` below.

Changing `POSTGRES_PASSWORD` after database initialisation does not automatically change the existing PostgreSQL role's password. Password rotation needs a coordinated database and application update; recreating the data volume would erase data.

Compose supplies `POSTGRES_HOST=db` and `POSTGRES_PORT=5432` to the API. Inside that container, `localhost` refers to itself, not the database container. Local default origins are `http://127.0.0.1:8001` and `http://localhost:8001`. On the VM, `.env` overrides these with the public HTTPS origin as documented below.

## Build locally and transfer the image

Run in local Git Bash, from the repository root:

```bash
docker build -t supportdesk-ai:dev .
docker run --rm supportdesk-ai:dev python -m pip check
docker run --rm --env-file .env supportdesk-ai:dev python -c "import os; from backend.main import app; print('Application:', app.title); print('User ID:', os.getuid())"
```

Expected: no broken requirements, application imports successfully, UID `10001`. This verifies packaging and import, not database access. The Dockerfile uses `python:3.14-slim`, installs runtime requirements, includes backend/migrations/Alembic configuration and starts one Uvicorn process as a non-root user.

Commit and push source changes before deploying. Record the source commit and image ID for each later release. Tags and the Python base tag are currently mutable; digest pinning and automated image publishing remain future improvements.

```bash
docker image save supportdesk-ai:dev | gzip > /tmp/supportdesk-ai-dev.tar.gz
scp -i "/c/path/to/private-key" /tmp/supportdesk-ai-dev.tar.gz ubuntu@<VM_PUBLIC_IP>:~/
```

Replace placeholders before running commands. Stop on errors. The `/tmp` archive is outside the local repository. On the VM:

```bash
cd ~/supportdesk-ai
git pull --ff-only
git log -1 --oneline
sudo docker image load -i ~/supportdesk-ai-dev.tar.gz
sudo docker image ls supportdesk-ai:dev
```

## Upgrade the customer release to v0.1.0

These instructions describe the 13 December upgrade from the initial release. Preserve the existing rollback files before any future upgrade. The generic first-install commands elsewhere in this runbook use a development tag. For v0.1.0 use the verified archives and exact revision below.

1. Before changing the VM, record the running image, current UI link and Compose file. Copy a private database dump off-host and verify restoration. The saved files for this release are listed below.
2. Verify both archives from the VM home directory with `sha256sum -c supportdesk-v0.1.0.sha256`. In `~/supportdesk-ai`, check for local edits, fetch origin and switch to `7ea16f2` with `git switch --detach 7ea16f2`. Validate with `sudo docker compose config --quiet`.
3. After preserving the old image, run the following on the VM, stopping on any error. Confirm the starting revision is `fef41b2666b1` before migrating. The upgrade adds comments at `021191fdb5be` and audit events at `5150cfcaf953`.

```bash
sudo docker image load -i ~/supportdesk-api-v0.1.0.tar.gz
sudo docker tag supportdesk-ai:v0.1.0 supportdesk-ai:dev
sudo docker compose run --rm --no-deps api python -m alembic current
sudo docker compose run --rm --no-deps api python -m alembic upgrade 5150cfcaf953
sudo docker compose run --rm --no-deps api python -m alembic check
sudo docker compose up -d --no-build --no-deps --force-recreate api
sudo docker compose logs --tail=80 api
curl -fsS --retry 8 --retry-delay 2 --retry-all-errors https://supportdesk.phlpneo.com/health
```

Check the public API routes before switching the UI. Extract the frontend archive into a fresh release directory, verify the index and assets, then switch the symlink. Run the customer and staff checks listed in the release record.

### Recovery points for v0.1.0

- Previous UI path saved in `~/backups/frontend-before-v0.1.0.txt`. Verify that directory still contains the old index and assets before switching the link back.
- Previous API image tagged `supportdesk-ai:rollback`. Previous Compose file saved as `~/backups/compose-before-v0.1.0.yaml`. Check compatibility with the migrated database before retagging the prior image as `supportdesk-ai:dev` and recreating only the API.
- Restoring the earlier dump would discard later writes. Keep the migrated schema during an application rollback where compatible. The application rollback itself has not been rehearsed.

## Start the database and application (first setup)

On the VM, from `~/supportdesk-ai`, run sequentially and stop on errors:

```bash
sudo docker compose up -d db
sudo docker compose ps
```

Wait for the database to report healthy. Then:

```bash
sudo docker compose run --rm --no-deps api python -m alembic upgrade head
sudo docker compose run --rm --no-deps api python -m backend.check_database
sudo docker compose run --rm --no-deps api python -m backend.seed_demo
sudo docker compose up -d --no-build api
```

The database check should return `('supportdesk', 'supportdesk')`. The seed command prompts for a demo-account password of at least 12 characters. It creates two organisations and six users on a new database; rerunning it preserves existing account passwords. Demo credentials are separate from the database password.

### Demo accounts

| Organisation | Email | Role |
|---|---|---|
| A | `customer1.a@example.com` | customer |
| A | `customer2.a@example.com` | customer |
| A | `agent.a@example.com` | agent |
| A | `admin.a@example.com` | admin |
| B | `customer.b@example.com` | customer |
| B | `agent.b@example.com` | agent |

The PostgreSQL data directory is stored in a named volume (`postgres_data` in Compose), independently of the API container. A volume is persistence, not an off-host backup. Do not run `docker compose down -v` against data you want to retain.

## Verify the deployment

On the VM:

```bash
sudo docker compose logs --tail=80 api
curl -fsS http://127.0.0.1:8001/health
sudo docker compose ps
sudo docker stats --no-stream
free -h
```

Allow startup to finish before interpreting a failed request. The API should log `Application startup complete`; `/health` should return `{"status":"ok"}`. This endpoint does not check database readiness.

Use the public HTTPS site for authenticated checks. The VM's secure session cookie and allowed origin require HTTPS on the public hostname. For optional loopback diagnostics, stop the local API container if it occupies Windows port 8001 (`docker compose stop api`, run locally). In a separate local Git Bash terminal:

```bash
ssh -N -o ExitOnForwardFailure=yes -i "/c/path/to/private-key" -L 127.0.0.1:8001:127.0.0.1:8001 ubuntu@<VM_PUBLIC_IP>
```

Keep the tunnel terminal open. Open `http://127.0.0.1:8001/docs`. The browser connects to a local SSH listener which forwards requests to the VM; the local-looking URL alone does not prove the destination.

Return to `https://supportdesk.phlpneo.com/docs` for these steps:

1. Log in using a seeded VM account and its VM demo password.
2. Create a ticket; expect HTTP 201 and retain the returned ID.
3. Retrieve that ID; expect HTTP 200 and matching contents.
4. To independently confirm its location, query the database from the VM:

```bash
sudo docker compose exec db psql -U supportdesk -d supportdesk -c "SELECT id, title FROM tickets WHERE id = 1;"
```

Adjust the ID to the ticket created during your check. In the recorded deployment, this returned `1 | Oracle VM persistence check`.

Local container testing demonstrated retrieval after an API restart. On the VM, a full reboot was also tested: both containers restarted without manual startup, PostgreSQL became healthy, Nginx was active, and the swap file reactivated. The developer confirmed the public health/login checks and supplied an HTTP 200 response for the pre-existing ticket 1, `Oracle VM persistence check`, retaining its original contents and timestamps. This verifies recovery and persistence across the tested reboot; it does not verify off-host backup restoration.

## Public DNS, firewall and HTTPS

GoDaddy manages the domain's DNS. Add an A record named `supportdesk` pointing to the current VM public IPv4 address (600-second TTL was used). Do not alter the personal website's `@` or `www` records. Verify the address resolves before requesting a certificate.

The Oracle subnet security list has stateful ingress rules for TCP 80 and 443 from `0.0.0.0/0`, with all source ports. On this Ubuntu image, UFW was absent and the host INPUT chain ended in a REJECT rule. The following rule was inserted before that rejection, while preserving SSH access:

```bash
sudo iptables -I INPUT 5 -p tcp -m state --state NEW -m multiport --dports 80,443 -j ACCEPT
sudo netfilter-persistent save
sudo iptables -S INPUT
```

This insertion position matches the recorded ruleset only. On a replacement host, inspect the current rules first. Do not blindly repeat the insertion and create duplicate rules. IPv6 public access was not configured or tested.

Install the host proxy and certificate tooling:

```bash
sudo apt update
sudo apt install -y nginx certbot python3-certbot-nginx
sudo systemctl enable --now nginx
```

For a new host, create `/etc/nginx/sites-available/supportdesk-ai` with an HTTP server block containing `listen 80;`, `server_name supportdesk.phlpneo.com;`, `root /var/www/html;` and `index index.html index.nginx-debian.html;`. Enable it with a symlink under `/etc/nginx/sites-enabled/`, validate using `sudo nginx -t`, and reload Nginx. Verify the public welcome page, then obtain a certificate:

```bash
sudo certbot --nginx -d supportdesk.phlpneo.com --redirect
```

Follow the email and terms prompts. Before connecting Nginx to the application, set these additional values in the VM's private `.env`:

```dotenv
ALLOWED_ORIGINS='["https://supportdesk.phlpneo.com"]'
SESSION_COOKIE_SECURE=true
```

The API environment section in `compose.yaml` must forward them:

```yaml
      ALLOWED_ORIGINS: '${ALLOWED_ORIGINS:-["http://127.0.0.1:8001","http://localhost:8001"]}'
      SESSION_COOKIE_SECURE: "${SESSION_COOKIE_SECURE:-false}"
```

Run `sudo docker compose up -d --no-build api` after updating the source and settings. Confirm them without printing secrets:

```bash
sudo docker compose exec api python -c "from backend.config import settings; print('Origins:', settings.allowed_origins); print('Secure cookie:', settings.session_cookie_secure)"
```

For the initial backend-only deployment, the welcome-page root/index directives were replaced with the proxy location below, preserving Certbot's generated TLS directives. The following is the historical backend-only configuration supplied by the developer; use the later frontend configuration when deploying the current product UI:

```nginx
server {
    server_name supportdesk.phlpneo.com;

    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    listen 443 ssl;
    ssl_certificate /etc/letsencrypt/live/supportdesk.phlpneo.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/supportdesk.phlpneo.com/privkey.pem;
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;
}

server {
    if ($host = supportdesk.phlpneo.com) {
        return 301 https://$host$request_uri;
    }
    listen 80;
    server_name supportdesk.phlpneo.com;
    return 404;
}
```

This is the post-certificate configuration, not a bootstrap file: its certificate and TLS include files must already exist. Certificate file paths are safe to record; private-key contents must never be committed.

Validate and reload after edits:

```bash
sudo nginx -t
sudo systemctl reload nginx
```

Verify `https://supportdesk.phlpneo.com/health` and `/docs`, then log in, create a ticket and retrieve it through the public HTTPS address. With secure cookies enabled and only the public HTTPS origin allowed, the earlier plain-HTTP SSH-tunnel login workflow is no longer the deployment acceptance path. Use the public address for browser authentication checks.

Nginx supplies forwarded headers, but trusted proxy handling inside Uvicorn has not been explicitly configured or verified. Check generated redirects, request scheme and client-address handling before depending on them; the successful endpoint workflow alone does not establish this behaviour.

Certificate renewal checks:

```bash
sudo certbot renew --dry-run
systemctl list-timers --all | grep certbot
```

The recorded dry run reported all simulated renewals succeeded. The timer listed a future run for `certbot.service`.

## Reboot recovery check (verified)

Both the `db` and `api` services contain `restart: unless-stopped`, alongside `image:` at the service level. Apply configuration changes with `sudo docker compose up -d --no-build`, then verify the running containers:

```bash
sudo docker inspect --format '{{.Name}}: {{.HostConfig.RestartPolicy.Name}}' supportdesk-ai-api-1 supportdesk-ai-db-1
```

Both must report `unless-stopped`. To repeat the recovery test, reboot the VM with `sudo reboot`, reconnect after it starts, and run the following without manually starting services:

```bash
uptime
sudo docker compose -f ~/supportdesk-ai/compose.yaml ps
swapon --show
systemctl is-active nginx
```

Then check the public HTTPS health endpoint, log in through Swagger and retrieve a ticket that existed before reboot. In the recorded check, both containers were up, PostgreSQL was healthy, swap showed 4 GiB, Nginx was active, and ticket 1 was returned with HTTP 200.

Compose startup ordering is not an ongoing readiness guarantee. During host boot, allow time for the database and API to become ready and inspect logs if requests fail.

## Frontend build and deployment (manual acceptance passed)

The UI supports login/logout, restoration of an existing session, paginated accessible tickets, ticket creation, and authenticated detail retrieval. React controls behaviour; only Bootstrap's CSS is imported. The frontend uses relative `/api/v1` URLs, so production requests use the same HTTPS origin as the UI. No API keys or database credentials belong in frontend code or build-time variables.

Local development uses Vite at `http://127.0.0.1:5173` with an `/api` proxy to the local API at port 8001. The local root `.env` must allow the frontend development origin and set `SESSION_COOKIE_SECURE=false`; the VM retains the public HTTPS origin and `true`. Do not replace VM settings with local development settings.

From the local repository root, after committing and pushing the intended source:

```bash
npm --prefix frontend ci
npm --prefix frontend run build
npm --prefix frontend run lint
tar -czf /tmp/supportdesk-frontend.tar.gz -C frontend/dist .
scp -i "/c/path/to/private-key" /tmp/supportdesk-frontend.tar.gz ubuntu@<VM_PUBLIC_IP>:~/
```

Run on the VM in one shell, stopping on errors:

```bash
release_dir="/var/www/supportdesk-ai/releases/$(date -u +%Y%m%dT%H%M%SZ)"
sudo mkdir -p "$release_dir"
sudo tar -xzf ~/supportdesk-frontend.tar.gz -C "$release_dir" --no-same-owner
sudo chmod -R u=rwX,go=rX "$release_dir"
ls "$release_dir"
```

Confirm `index.html` and `assets` exist before updating the serving path. For later deployments, record the previous symlink target so a failed frontend release can be rolled back to a retained release directory.

```bash
sudo ln -s "$release_dir" /var/www/supportdesk-ai/current.next
sudo mv -Tf /var/www/supportdesk-ai/current.next /var/www/supportdesk-ai/current
```

The frontend deployment instructions replaced `/etc/nginx/sites-available/supportdesk-ai` with this configuration, retaining the existing certificate paths:

```nginx
server {
    listen 443 ssl;
    server_name supportdesk.phlpneo.com;

    ssl_certificate /etc/letsencrypt/live/supportdesk.phlpneo.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/supportdesk.phlpneo.com/privkey.pem;
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;

    client_max_body_size 6m;
    root /var/www/supportdesk-ai/current;
    index index.html;

    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;

    location /api/ {
        proxy_pass http://127.0.0.1:8001;
    }

    location ~ ^/(health|docs|redoc|openapi\.json)(/|$) {
        proxy_pass http://127.0.0.1:8001;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}

server {
    listen 80;
    server_name supportdesk.phlpneo.com;
    return 301 https://supportdesk.phlpneo.com$request_uri;
}
```

Validate using `sudo nginx -t` and reload with `sudo systemctl reload nginx` only after validation succeeds. The VM does not run Node.js or Vite to serve the frontend; build work remains local.

Acceptance check at `https://supportdesk.phlpneo.com` using VM demo credentials:

1. Log in through the product UI.
2. Create a ticket titled `First public UI ticket` with a description.
3. Open its details.
4. Refresh the browser and confirm the ticket remains available.
5. Sign out and confirm the login form returns.

The developer confirmed this workflow on 8 December 2026 (Asia/Shanghai). The exact new ticket ID was not supplied, so no ID is asserted here. This completes the planned customer-creates-a-persistent-ticket-through-the-deployed-UI checkpoint. The earlier reboot check was performed before the frontend deployment; post-deployment frontend reboot recovery has not been separately retested.

## Local checks before release

Follow the [local setup and test instructions](../README.md) for the current checkout. Playwright starts a separate API on 8002 and Vite on 5174 against `supportdesk_e2e`. Keep the VM and its credentials separate from automated tests. For the regular local UI, rebuild the API image after Python changes with `docker compose up -d --build api`. Close any SSH tunnel on local port 8001 first.

## Remaining work toward the full project release

The isolated restore rehearsal passed using the paired `rc.1` production backup. It verified ticket and comment access, attachment integrity, cross-organisation isolation, and published knowledge search. The paired `rc.2` cutover backup was copied off-host and passed checksum verification.

- Document the recurring backup schedule and retention policy. Run an isolated restore from the `rc.2` backup.
- Rehearse host reboot recovery for the deployed stack. Verify the public frontend, API readiness, and a visitor category suggestion after reboot.
- Extend the manual release workflow ([release-api-smoke.yml](../.github/workflows/release-api-smoke.yml), which builds and smoke-tests the API image) to publish verifiable release artifacts/checksums and cover the classifier-worker image and frontend bundle.
- If semantic retrieval is enabled on the hosted demo, measure cold and warm response times on that VM. Report these separately from the GCP ticket-workload benchmark.
