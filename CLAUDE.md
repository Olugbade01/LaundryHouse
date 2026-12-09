# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

**Adewumi LaundryHouse** is a laundry business web app: a public website, a customer portal, and a staff/owner dashboard sharing one PostgreSQL database. Python 3.14, Django 6.1, server-rendered templates, mobile-first.

- Spell the name exactly "Adewumi LaundryHouse" (LaundryHouse is one word). In templates, receipts, and emails use `settings.BUSINESS_NAME`; never hard-code it.
- `docs/PLAN.md` is the approved plan: data model, business rules, phases, open decisions. Read it before starting a phase. Don't invent policy for open decisions (delivery, per-kg pricing, deposits, discounts, branches, SMS, online payment). Ask the owner.
- Work phase by phase and wait for the owner's approval between phases.

## Commands

```bash
source .venv/bin/activate                 # always use the venv
python manage.py runserver
python manage.py makemigrations && python manage.py migrate
python manage.py createcachetable         # once per database (rate limits use the DB cache)
python manage.py createsuperuser          # the owner's account (email counts as verified)
python manage.py test                     # all tests
python manage.py test apps.finance        # one app
python manage.py test apps.finance.tests.test_balance.BalanceTests.test_partial_payment  # one test
python manage.py check
pip install <pkg> && pip freeze > requirements.txt   # only after telling the owner what and why
```

First-time database setup (needs sudo): `bash scripts/setup_local_db.sh` creates the PostgreSQL role and database from the values in `.env`. The role has CREATEDB so tests can create their own database.

## Configuration

- Secrets live in `.env` (git-ignored) and are read by django-environ in `laundryhouse/settings.py`. Add new keys to `.env.example` with no values.
- `ATOMIC_REQUESTS = True`: each request is one DB transaction.
- Time zone is Africa/Lagos. Currency is naira, displayed `₦12,500.00`. Money is always `Decimal`/`DecimalField(decimal_places=2)`, never float.

## Architecture rules (cross-cutting, easy to break)

- **Apps live in `apps/`** and are referenced as `apps.<name>` (core, accounts, catalog, orders, finance, audit, notifications, website, portal, dashboard, importer).
- **Custom user** `accounts.User`: email is the login (stored lower-case). `VerifiedEmailBackend` refuses accounts without `email_verified_at`. `is_staff` means Django admin access only (owner). Shop roles are the groups in `apps/accounts/roles.py`.
- **Roles and permissions**: owner-only permissions are declared on `User.Meta.permissions`, and `ROLE_PERMISSIONS` in `roles.py` maps them to the Owner/Staff groups (synced after every `migrate`). Check actions with `user.has_perm("accounts.<codename>")`. Guard views with `@staff_required` / `@owner_required`.
- **Shared helpers in `apps/core`**: `numbers.next_number()` (gap-free counters; must run inside `transaction.atomic()`), `money.money_field()` / `format_naira()` plus the `|naira` template filter (`{% load core_tags %}`), `phones.normalize_phone()` (E.164, default region NG), and `ratelimit.is_rate_limited()`.
- **Audit**: `apps.audit.services.record(action, obj=..., request=...)`. Logins, failed logins, lockouts and password resets are recorded automatically via signals.
- **Balances are never stored.** Total = Σ(quantity × unit_price), net paid = Σ(Transaction.amount), balance = total − net paid. For lists use `Order.objects.with_balance()` (adds `total`, `net_paid`, `balance` via subqueries, so sums never double count). For one order use `apps.finance.queries.order_money(order)`. Don't add balance/total columns. (`Receipt.order_total_at_issue`/`balance_after` are historical snapshots printed on the receipt, not live balances.)
- **Money** (`apps/finance/services.py`): `record_payment` (staff; refuses overpayment), `issue_refund` (owner; at most net paid; numbered refund slip), `reverse_transaction` (owner; equal and opposite entry, no receipt, at most once, can't leave net paid < 0 or > total). Each locks the order row first. `Transaction` amounts are signed (payment > 0, refund < 0), and a DB check constraint enforces the shape. Receipts and refund slips share the `receipt` counter.
- **Orders** (`apps/orders/services.py`): `create_order`, `add_item`/`update_item`/`remove_item`, `change_status`, `cancel_order`. Manual status moves are in `MANUAL_TRANSITIONS` (forward, or one step back). "Delivered/Collected" is only set by `close_order` (owner, `close_order` permission, only when `close_problems()` is empty: everything handed over and balance 0), and "Cancelled" only by `cancel_order`. A closed order is locked: `CLOSED` statuses block item, status, collection and approval changes in `orders/services.py`, and `finance.services._check_open` blocks payments, refunds and reversals. Collection: `collect_items` (refused while money is owed unless `usable_approval()` finds an unused owner `CollectionApproval` given at a balance no lower than today's; never closes the order) and `approve_collection` (owner). Collected/remaining per item come from `OrderItem.objects.with_collected()`, and per order from `Order.objects.with_item_counts()` (`items_in`, `items_collected`, `items_undelivered`). Item quantities can't go below what was handed over, and orders with hand-overs can't be cancelled. Once any payment exists (even if reversed), only the owner can edit items. Item changes may not drop the total below net paid, and cancelling needs net paid = 0. Phones are stored once, normalised (`+234…`); show them with `|phone_display`.
- **Prices** (`apps/catalog/services.py`): `create_service`, `change_price` (owner only, reason required, writes PriceChange + audit). The Django admin is read-only for services and orders, so changes always go through the services.
- **Staff screens** live in `apps/dashboard` under `/staff/` (`/staff/` is the overview; the order list is `/staff/orders/`). Views only parse forms and call services. They catch `ValidationError` and show it, and let `PermissionDenied` become a 403. Read-only dashboard questions (money owed, items still in the shop, per-customer grouping, order search) are in `apps/dashboard/queries.py`. Cancelled orders are excluded from "owed" and "undelivered". Guests are grouped by phone, account holders by account.
- **Guest-order linking** (`apps/accounts/linking.py`): `find_guest_orders` (verified-email matches only; phone matches are never listed because profile phones are unverified) or `claim_by_number` (the customer types a ticket number; one general message for missing, wrong or taken orders) → `confirm_link` (the customer confirms; a verified-email match links immediately, a phone-only match creates a `GuestLinkRequest` waiting for staff) → `approve_link` / `reject_link` (staff, `approve_guest_link` permission; reject needs a reason). One request per customer per order, ever. Every step is audit-logged. Nothing links automatically.
- **Notifications** (`apps/notifications/services.py`): `notify(kind, order, receipt=None)` is called inside the order/money services for the five events: received (`create_order`), ready (`change_status` to Ready), payment (`record_payment`), cancelled (`cancel_order`), refund (`issue_refund`). The in-app row is saved in the same transaction; the email is sent with `transaction.on_commit`, so a failed change sends nothing, and an email failure is stored in `email_error` without undoing the change. Recipients: the account's verified email (plus in-app). Guests are never emailed (owner's decision). Their messages go out on WhatsApp, sent by staff: `Notification.whatsapp_link` opens wa.me with the text ready, then `mark_whatsapp_sent` records it. `Order.customer_whatsapp` defaults to the phone, and the dashboard lists unsent guest messages (`queries.whatsapp_to_send`). Customer messages never include staff reasons or notes. Tests need `captureOnCommitCallbacks(execute=True)` to see emails. `SITE_URL` (in `.env`) builds the links in emails.
- **Public website** (`apps/website`, `/`, `/prices/`, `/contact/`): content comes only from the single `SiteProfile` row (`SiteProfile.load()`, available in templates as `{{ site }}`) and the live active services. The owner edits it at `/staff/website/` via `website.services.update_profile` (owner only, audit-logged). Blank fields are hidden; `/prices/` is 404 until `show_prices` is on. Don't hard-code shop details in templates.
- **Old record import** (`apps/importer`, owner only, `/staff/import/`): `pdf.read_text` (pypdf; size, magic-byte, encryption and page limits) and `pdf.guess_fields` (generic regex guesses, not tied to any invoice layout) → `services.import_record`, which calls `orders.services.create_imported_order` (old prices, backdated `created_at`, channel `imported`, earlier hand-overs, no notification) and `finance.services.record_imported_payment` (method `imported`, no receipt). Staff can never use the `imported` method: `Transaction.LIVE_METHODS` is what `record_payment`/`issue_refund` accept. Uploaded PDFs are stored in the database (`ImportDocument.content`, a BinaryField; there is no `MEDIA_ROOT`) and served only through owner-only views.
- **Design** (`static/css/site.css`, `templates/base.html`): Bootstrap 5.3 themed through CSS variables (brand blue `#0b5d8f`, teal `#0f7f78`, sun `#f5b53d`; text meets WCAG AA). Use `{% icon "name" %}` (inline SVG icons drawn for this project, in `core_tags.ICONS`), `{{ order.status|status_class }}` for status pills, `.page-head` for page titles with actions, `.stat`/`.stat-icon` for dashboard tiles and `.owes` for amounts owed. Phones get a bottom tab bar (`.tabbar`), so body has `has-tabbar` padding. No web fonts or CDNs: everything is served locally.
- **Customer portal** (`apps/portal`, `/my/…` and public `/track/`): every order read goes through `Order.objects.for_customer(user)`, and receipts are filtered through it too, so other people's records return 404. Never show `Order.notes` or status-history notes to customers. Guest tracking takes order number + phone by POST (nothing in the URL) and is rate-limited per IP and per order number. After login, `portal:start` sends staff to the dashboard and customers to their orders.
- **Financial and history tables are append-only**: Transaction, Receipt, PriceChange, OrderStatusHistory, Collection, CollectionLine, CollectionApproval, AuditLog. Subclass `core.append_only.AppendOnlyModel` *and* add `block_changes_sql("<table>")` in a migration (the DB trigger). Corrections are new rows (reversal/refund entries referencing the original). Users are never deleted (FKs use PROTECT); deactivate them instead.
- **State changes go through service functions** (e.g. changing status, recording a payment, collecting items). They check permissions, lock the order row (`select_for_update`), write history/audit rows, and fire notifications. Views must not modify these models directly.
- **Prices come from the server**: `OrderItem.unit_price` is copied from `catalog.Service`, never from form input.
- **Owner-only actions** are enforced on the server with permissions: cancel, refund, reverse, change price, edit items after any payment, approve collection with a balance owed.
- **Customer isolation**: portal code fetches data only through `for_customer(user)`. Another customer's record returns 404.
- **Numbers** (`ALH-000123` orders, `ALH-R-000123` receipts and refund slips) come from the locked `core.Counter`. They're gap-free and never reset.
- Login is by verified email only. Phone is stored on every order for guest tracking and staff search, but isn't a login method until SMS exists.

## Deployment and backups

- Production is Render (free web) + Neon (Postgres) + Brevo (SMTP), defined in `render.yaml`; the build is `scripts/render_build.sh` (collectstatic, migrate, createcachetable, `check --deploy --fail-level WARNING`, so a new deploy warning fails the build). Owner-facing steps: `docs/DEPLOY.md`, `docs/BACKUPS.md`.
- Settings read `DATABASE_URL` when set (else `DB_*`). Without `DEBUG`, cookies are secure, HTTPS is forced and HSTS is on; static files use WhiteNoise's manifest storage (not in tests). `EMAIL_HOST` switches email from console to SMTP (Django 6.1 `MAILERS`). The admin lives at `ADMIN_URL`.
- `/healthz` is answered by `core.middleware.HealthCheckMiddleware` before anything else: no DB query (so Neon can sleep) and no host check. Keep it that way.
- Visitor IP: always use `core.ratelimit.client_ip(request)` (also used by django-axes). It trusts only the header named in `CLIENT_IP_HEADER`; check what the host sends on the owner Diagnostics page (`/staff/diagnostics/`).
- CSP (Django's built-in `SECURE_CSP`) allows only same-origin scripts: no inline `<script>` or `onclick=`. Put behaviour in `static/js/site.js` (e.g. `data-print`). Inline styles are allowed.
- Backups are GitHub Actions: `.github/workflows/backup.yml` (nightly encrypted `pg_dump` to Backblaze B2, 30 days) and `restore-test.yml` (monthly restore + row counts from `scripts/backup_counts.sql` + `migrate --check`). Add any important new table to `backup_counts.sql`.

## Testing priorities

- Tests need PostgreSQL running (the append-only triggers are PostgreSQL-specific). Use `TestCase`. The exception is real-concurrency tests (`apps/finance/tests/test_concurrency.py`), which use `TransactionTestCase` and must recreate the counters in `setUp` because flushing wipes them.
- Shared test helpers live in `apps/core/testing/factories.py` (`make_owner`, `make_staff`, `make_user`, `make_service`, `make_order`). Tests use a fast password hasher automatically.
- django-axes requires a request, so `self.client.login()` fails. Use `self.client.force_login(user)` or POST to the login URL.

Automated tests are required for balance/payment logic, customer data isolation, and guest-to-account linking. Also test the permission and rule checks (overpayment, collection while money is owed, cancel with payments).

## Style

Simple, readable code with short comments. Mobile-friendly pages.
