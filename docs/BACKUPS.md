# Backups

- **Every night at 01:30 (Lagos)** a GitHub Action (`.github/workflows/backup.yml`) copies the whole database
  (including uploaded invoice PDFs), encrypts it with AES-256, and uploads it to Backblaze B2.
  Backups older than 30 days are deleted.
- **On the 1st of every month** another Action (`.github/workflows/restore-test.yml`) restores the newest backup
  into an empty database and checks that every row, the protections on financial records, and the app's
  migrations came back. It also fails if the newest backup is more than 2 days old.
- GitHub emails the repository owner when either Action fails. **Treat a failure email as urgent.**
  Make sure the repository owner's GitHub notification email is monitored — check it isn't going to spam.
  GitHub also pauses scheduled Actions on public repositories after 60 days without a commit; check the
  Actions tab periodically or keep the repository private.

## One-time setup

### 1. Backblaze B2
1. Sign up at backblaze.com (B2 Cloud Storage).
2. **Buckets → Create a Bucket**: name e.g. `adewumi-laundryhouse-backups-<random>`, **Private**,
   default encryption **enabled**.
3. Open the bucket's **Lifecycle Settings** → choose **"Keep only the last version of the file"**
   (so deleted backups really free their space).
4. Note the bucket's **Endpoint**, e.g. `s3.eu-central-003.backblazeb2.com`. The middle part
   (`eu-central-003`) is the **region**.
5. **Application Keys → Add a New Application Key**: allow access to **this bucket only**,
   **Read and Write**. Copy the **keyID** and **applicationKey** (shown once).

### 2. A backup passphrase
Make a long random passphrase (e.g. from your password manager, 30+ characters).
**Store it in two safe places** (password manager + written down and locked away).
Without it, the backups can't be opened by anyone, including you.

### 3. GitHub secrets
GitHub → the repository → **Settings → Secrets and variables → Actions**.

**Secrets** (New repository secret):

| Name | Value |
|---|---|
| `BACKUP_DATABASE_URL` | Neon **direct** (not pooled) connection string |
| `BACKUP_PASSPHRASE` | the passphrase from step 2 |
| `B2_KEY_ID` | keyID |
| `B2_APP_KEY` | applicationKey |
| `B2_BUCKET` | bucket name |
| `B2_ENDPOINT` | `https://` + the endpoint, e.g. `https://s3.eu-central-003.backblazeb2.com` |
| `B2_REGION` | e.g. `eu-central-003` |

**Variables** tab: `PG_MAJOR` = the Neon Postgres version (e.g. `17`).

### 4. Prove it works
**Actions → Nightly database backup → Run workflow.** When it's green, run
**Actions → Monthly restore test → Run workflow.** Both must be green.

If the repository is **public**, GitHub pauses scheduled Actions after 60 days without any commits.
Check the Actions tab now and then, or keep the repository private.

## Restoring after a disaster

Use this if the live database is lost or badly damaged. Stay calm; don't delete anything else.

1. In Backblaze, download the newest `db/laundryhouse-YYYY-MM-DD-HHMM.dump.gpg` (or the last good one).
2. Decrypt it on your laptop:
   ```bash
   gpg --decrypt --output laundryhouse.dump laundryhouse-YYYY-MM-DD-HHMM.dump.gpg   # asks for the passphrase
   ```
3. In Neon, create a **new** database (or a new project in Frankfurt) and copy its **direct** connection string.
4. Restore into it (start the line with a space to keep it out of your shell history):
   ```bash
    pg_restore --no-owner --no-acl --dbname='<new direct connection string>' laundryhouse.dump
   ```
5. Check it from the project folder:
   ```bash
    DATABASE_URL='<new direct connection string>' python manage.py migrate --check
   ```
6. In Render → Environment, set `DATABASE_URL` to the new database's **pooled** string. Render redeploys.
7. Update `BACKUP_DATABASE_URL` in GitHub to the new **direct** string.
8. Delete the decrypted `laundryhouse.dump` from your laptop.

Anything recorded after the backup was taken (at most about a day) must be re-entered from paper
receipts and drop-off tickets.
