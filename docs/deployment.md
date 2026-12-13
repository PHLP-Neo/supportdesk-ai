# SupportDesk AI deployment runbook

Last updated: 13 December 2026 (Asia/Shanghai).

## Current status

The last verified public release (8 December) supports the React customer workflow. The local build through `d2538f6` adds conversations, staff editing, audit history and a Playwright sign-in page check. Deployment of these additions to Oracle has not been confirmed.

For an existing VM, follow [Upgrade the customer release](#upgrade-the-customer-release). The replacement-host and initial seeding steps are for first setup.

### Local verification through 13 December

- The developer reported 129 passing pytest cases against PostgreSQL, including organisation boundaries, staff-only notes, rollback on audit failure and two concurrent updates. Frontend build and lint passed.
- Manual checks covered assigning and clearing an agent, changing several fields in one save, clearing a category and cycling through open → in progress → resolved → open. The customer view hid the editor. A stale save in a second tab showed a conflict warning and preserved the first tab's change.
- One Chromium Playwright test passed locally. It checks the signed-out form. The GitHub Actions workflow currently runs backend checks only.

### Last verified public deployment (8 December)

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

Not yet verified or completed: backup restoration, AI features, and full-workflow performance under the agreed 30-second response target. That target is a project preference, not a measured result or a change to the full assessment criteria. The frontend release commit and static-artifact checksum have not been captured in the shared output.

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

## Upgrade the customer release

Use this procedure for the existing VM. The commands below describe the next deployment. Stop on errors and keep the old UI active until the new API passes its checks.

1. On the VM, record the current Git revision, running image and static release. Preserve the old image before loading a replacement under the same tag.

   ```bash
   cd ~/supportdesk-ai
   git rev-parse HEAD
   previous_ui=$(readlink -f /var/www/supportdesk-ai/current)
   previous_api=$(sudo docker inspect --format '{{.Image}}' supportdesk-ai-api-1)
   echo "$previous_ui"
   echo "$previous_api"
   sudo docker image tag "$previous_api" supportdesk-ai:before-staff
   ```

2. From a clean local checkout, record `git rev-parse HEAD` and build both artifacts from that revision. Follow [Build locally and transfer the image](#build-locally-and-transfer-the-image). Compare the pulled VM revision with the build revision. Record the local image ID with `docker image inspect supportdesk-ai:dev --format '{{.Id}}'` and compare it with the loaded image on the VM.

3. Before migrating, save a private database dump, copy it off the VM and verify a restore in a separate database. A successful dump alone does not establish recoverability. On the VM:

   ```bash
   umask 077
   dump="$HOME/supportdesk-$(date -u +%Y%m%dT%H%M%SZ).dump"
   sudo docker compose exec -T db pg_dump -U supportdesk -d supportdesk -Fc > "$dump"
   echo "$dump"
   ```

4. On the VM, check the starting revision and apply migrations from the **new image**. The comments migration (`021191fdb5be`) precedes audit events (`5150cfcaf953`). The latter is the expected head at `d2538f6`. Existing accounts need no reseeding.

   ```bash
   sudo docker compose run --rm --no-deps api python -m alembic current
   sudo docker compose run --rm --no-deps api python -m alembic upgrade head
   sudo docker compose run --rm --no-deps api python -m alembic current
   sudo docker compose run --rm --no-deps api python -m alembic check
   sudo docker compose up -d --no-build api
   sudo docker compose logs --tail=80 api
   curl -fsS --retry 8 --retry-delay 2 --retry-all-errors http://127.0.0.1:8001/health
   ```

5. Check the public HTTPS `/docs` for PATCH on a ticket and the comments, history and assignees routes. Then publish the frontend using the static release steps below. Retain the previous directory. Record the artifact checksum with `sha256sum` before and after transfer.
6. Repeat the customer acceptance check below on a disposable ticket. As an agent, post a public reply and an internal note, then change priority and assignment together. Confirm one history entry for the save. Reopen as the customer and verify that only the public reply appears and the editor is absent. Try a stale edit in two staff tabs and verify HTTP 409, one successful update and no extra audit entry. Record results and release identifiers before marking this version live.

**Recovery if the release fails.** Restore the recorded UI target with `sudo ln -sfnT "$previous_ui" /var/www/supportdesk-ai/current` in the same VM shell. If the API also needs rollback, confirm the prior app works with the migrated schema and Compose settings before retagging `supportdesk-ai:before-staff` as `supportdesk-ai:dev` and running `sudo docker compose up -d --no-build --force-recreate api`. Recheck health and ticket access. Changing the image leaves database migrations in place. Avoid automatic downgrades that would remove conversations or history. This rollback has not yet been rehearsed.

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
sudo ln -sfnT "$release_dir" /var/www/supportdesk-ai/current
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

Use Git Bash at the repository root with the virtual environment active. Close any SSH tunnel on port 8001 first. Vite forwards local requests from port 5173 to port 8001. The API image includes a copy of the Python source. Rebuild after backend changes if a route works in pytest but returns 404 through Vite.

```bash
docker compose up -d db
python -m alembic upgrade head
POSTGRES_DB=supportdesk_test python -m alembic upgrade head
POSTGRES_DB=supportdesk_test python -m pytest tests -q
docker compose up -d --build api
npm --prefix frontend run build
npm --prefix frontend run lint
npm --prefix frontend run dev
```

With Vite running, use another local terminal from the repository root:

```bash
cd frontend
npx playwright install chromium
npx playwright test e2e/login.spec.ts --headed
```

These commands assume dependencies and the local development and pytest databases are already installed. The sign-in smoke test uses the development server. A separate `supportdesk_e2e` database was created and its connection verified with `POSTGRES_DB=supportdesk_e2e python -m backend.check_database`. That override applies only to the command it prefixes. The current Playwright configuration does not start a separate API or switch databases. Isolated account setup, authenticated journeys and browser CI are pending.

## Remaining work toward the full project release

- Retain `restart: unless-stopped` on both Compose services. Both actual container policies were inspected, and automatic recovery after a VM reboot was verified. A deliberately stopped container remains stopped under this policy.
- Create an off-host PostgreSQL backup and verify restoration before relying on the deployment for retained data.
- Add the planned classifier, retrieval and AI drafting features, with provider credentials confined to the backend and application-level usage limits.
- Measure first-request and repeated-request latency, memory and swap activity for complete user workflows. Verify the agreed 30-second target rather than inferring it from idle memory.
- Extend CI to build and check the image; current backend CI success does not itself verify a cloud deployment.

The successful cloud ticket workflow is a deployment milestone. It does not mark the entire feasibility milestone, application specification or public launch complete.
