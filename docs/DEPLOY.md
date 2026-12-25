# Going live (free plan)

Adewumi LaundryHouse runs on four free services:

| What | Service | Notes |
|---|---|---|
| The app | Render (free web service) | Sleeps after 15 minutes without visitors; the next visit takes about a minute |
| Database | Neon (free Postgres) | 1 GB; pauses when idle; doesn't expire |
| Email | Brevo (free, 300/day) | Small Brevo footer on emails |
| Backups | Backblaze B2 (10 GB free) + GitHub Actions | Nightly, encrypted, kept 30 days. See [BACKUPS.md](BACKUPS.md) |

**Never paste passwords, keys or connection strings into chats, emails or code.** They go only into
Render's and GitHub's settings pages (and your password manager).

---

## 1. Database: Neon

1. Sign up at neon.com.
2. Create a project named `adewumi-laundryhouse`, region **AWS Europe (Frankfurt)** (same region as the app).
   Note the **Postgres version** shown (e.g. 17). The backups need to know it (BACKUPS.md, step 3).
3. On the project dashboard, click **Connect**. You need two connection strings:
   - **Pooled** (the host contains `-pooler`): for the app → Render's `DATABASE_URL`.
   - **Direct** (turn "Connection pooling" off): for backups → GitHub's `BACKUP_DATABASE_URL`.
   Both must end with `?sslmode=require`.
4. **Restrict the app role's database permissions** (run once via the Neon SQL editor or psql).
   By default Neon gives the app role full ownership. Limit it to only the operations the app needs:
   ```sql
   -- Replace 'laundryhouse' with your Neon role name if different.
   -- Revoke the ability to drop tables, create new ones, or alter schema.
   REVOKE CREATE ON SCHEMA public FROM laundryhouse;
   -- The app only needs to read and write rows, not change structure.
   -- (Django migrations run as a superuser during deploy, not as the app role.)
   ```
   On Neon's free plan the role is also the database owner, which limits how far this can be
   restricted without creating a second role. The important protection is already in place:
   the append-only DB triggers block DELETE/UPDATE on financial tables even for the owner role.

## 2. Email: Brevo

1. Sign up at brevo.com. Brevo may take a little while to activate sending.
2. **Senders, Domains & Dedicated IPs → Senders → Add a sender**: the email address customers will see
   (e.g. the shop's Gmail). Confirm it from your inbox.
3. **SMTP & API → SMTP**: note the **SMTP login**, and click **Generate a new SMTP key**. Copy the key.

Without your own domain, some emails may land in spam. Adding a domain later fixes this.

## 3. The app: Render

1. Sign up at render.com with your GitHub account, and allow it to see the `LaundryHouse` repository.
2. **New → Blueprint** → choose the repository. Render reads `render.yaml` and creates
   the `adewumi-laundryhouse` web service.
3. It asks for the values marked "sync: false":

   | Key | Value |
   |---|---|
   | `DATABASE_URL` | Neon **pooled** connection string |
   | `ADMIN_URL` | A private word for the admin pages, ending in `/`, e.g. `shop-office-7381/` |
   | `EMAIL_HOST_USER` | Brevo SMTP login |
   | `EMAIL_HOST_PASSWORD` | Brevo SMTP key |
   | `DEFAULT_FROM_EMAIL` | `Adewumi LaundryHouse <the-sender-you-verified@example.com>` |

4. **Apply**. The first build installs everything, sets up the database tables, and runs Django's
   safety checks. It fails safely (nothing goes live) if anything is wrong. Watch the **Logs** tab.
   - If it says Python 3.14 isn't available, change `.python-version` to `3.13` and push again.
5. Your site is at `https://adewumi-laundryhouse.onrender.com` (the exact address is shown at the top).

Every later `git push` to `main` deploys automatically. The old version keeps running until the new one passes.

## 4. Create the owner account

Render's free plan has no shell, so run this **once on your laptop**, pointed at the Neon database.
Start the line with a **space**, so the connection string isn't saved in your shell history:

```bash
cd ~/projects/LaundryHouse && source .venv/bin/activate
 DATABASE_URL='<Neon DIRECT connection string>' python manage.py createsuperuser
```

Enter your email, name and a strong password. The account can log in straight away (its email counts as
verified). Then on the live site, open the admin (`/<ADMIN_URL>`) → Users → your account → add the **Owner**
group. Add staff the same way (they can also sign up, then you put them in the **Staff** group).

## 5. Check the visitor address setting (important for login lockouts)

1. Log in on the live site as the owner → **Owner ▾ → Diagnostics**.
2. Search "what is my IP" in another tab. Find which header in the table shows **your** address.
   On Render this is usually `HTTP_CF_CONNECTING_IP` or `HTTP_TRUE_CLIENT_IP`.
3. In Render → the service → **Environment**, set `CLIENT_IP_HEADER` to that header name. Save (it redeploys).
4. Reload Diagnostics: "address used" should now be your real address.

Until this is set, every visitor looks like the same address, so one person's failed logins could
briefly lock out others on that same email.

## 6. Check email

On the Diagnostics page, click **Send me a test email**. Check your inbox and spam folder.

## 7. Fill in the shop's details

**Owner ▾ → Website details**: tagline, address, opening hours, phone, WhatsApp, whether to show prices.

## 8. Turn on backups

Follow [BACKUPS.md](BACKUPS.md). Don't skip this: until it's done, there is no copy of the shop's records.

## 9. Protect backups from deletion (Backblaze B2 Object Lock)

By default the backup key can delete files. Enable Object Lock so backups cannot be deleted even
if the key is compromised:
1. In Backblaze B2 → your bucket → **Bucket Settings** → enable **Object Lock**.
2. Set the default retention: **Compliance mode**, **30 days**. This matches the backup rotation period.
3. The nightly workflow uploads new files; Object Lock prevents deletion of files within their
   retention window, so an attacker with the key cannot wipe history.

## 10. Protect the main branch (GitHub)

Prevent a direct push to `main` from deploying broken or untested code:
1. GitHub → the repository → **Settings → Branches → Add branch protection rule**.
2. Branch name pattern: `main`.
3. Enable: **Require status checks to pass before merging** (select the test/build workflow once it exists).
4. Enable: **Do not allow bypassing the above settings**.
This means every change must go through a pull request and pass CI before it reaches production.

---

## Free-plan limits to keep in mind
- **Cold starts:** after 15 quiet minutes the first page takes about a minute. Render's paid plan (about $7/month)
  keeps it awake.
- **Neon compute:** 100 hours a month of active database time. A normal shop day uses a few hours; the
  health check deliberately doesn't touch the database, so it can sleep at night.
- **Bandwidth:** Render free gives 5 GB/month, far more than this app needs.
- **Brevo email:** the free plan sends 300 emails per day. Each customer registration, password reset,
  payment receipt, and notification counts as one email. On a busy day this limit can be reached.
  If emails stop sending, check the Brevo dashboard. Upgrading to Brevo's Starter plan (about $9/month)
  removes the daily cap.
- Free plans can change. Everything here can move to paid plans or another host without code changes.
