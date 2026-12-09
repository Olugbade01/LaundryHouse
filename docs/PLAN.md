# Adewumi LaundryHouse: Approved Plan

Approved by the owner on 2026-12-07. This is the source of truth for business rules.
If code and this document disagree, ask before changing either.

## Product
One Django + PostgreSQL app with three parts sharing one database:
a public website, a customer portal, and a staff/owner dashboard.

## Apps (inside `apps/`)
| App | Holds |
|---|---|
| core | Counters (gap-free numbers), ₦ money formatting, optional Branch, rate-limit helper, base templates |
| accounts | Custom User (email login), Owner/Staff roles, email verification, password reset, guest-order linking |
| catalog | Services and prices, PriceChange history |
| orders | Order, OrderItem, OrderStatusHistory, Collection, CollectionLine, CollectionApproval |
| finance | Transaction (ledger), Receipt, balance queries |
| audit | AuditLog |
| notifications | In-app Notification + email |
| website | Public pages |
| portal | Customer area, guest order tracking |
| dashboard | Staff and owner screens |
| importer | Historical record import (only if needed) |

## Data model
- **Counter**: name, next_value. Locked with `select_for_update` when issuing. Gap-free, never resets.
  Orders `ALH-000123`; receipts and refund slips share `ALH-R-000123`.
- **Branch**: one row for now; `Order.branch` is optional.
- **User**: email (unique, login), phone (normalised, stored but NOT used for login), full_name,
  email_verified_at, phone_verified_at. Roles via Groups: Owner, Staff.
- **VerificationCode**: user, channel, code_hash, expires_at, used_at, attempts.
- **GuestLinkRequest**: user, order, match_type (email/phone), status
  (awaiting_staff → linked / rejected), customer_confirmed_at, reviewed_by, reviewed_at, review_note.
  A row is created only when the customer confirms; found-but-unconfirmed orders are just a search result.
  One request per customer per order (a rejected one can't be repeated online; the customer asks at the shop).
- **Service**: name, category, pricing_unit (per item in v1), current_price, is_active.
- **PriceChange** (append-only): service, old_price, new_price, changed_by, changed_at, reason.
- **Order**: order_number, customer (nullable FK User), customer_name, customer_phone (stored once, normalised to +234…), customer_whatsapp (defaults to the phone), customer_email, status, created_by, channel, branch (nullable), created_at, notes.
- **OrderItem**: order, service, description, quantity, unit_price (copied from catalog server-side).
- **OrderStatusHistory** (append-only): order, from_status, to_status, changed_by, changed_at, note.
- **Collection** (append-only): order, handed_over_by, collected_by_name, collected_at, note, approval (one-to-one, nullable).
- **CollectionLine** (append-only): collection, order_item, quantity.
- **CollectionApproval** (append-only): order, approved_by (owner), balance_at_approval, reason, approved_at. Covers one hand-over.
- **Transaction** (append-only ledger): order, type (payment/refund/reversal), signed amount,
  method (cash/bank_transfer/pos; online later), reference, recorded_by, recorded_at, reason, reverses (FK).
- **Receipt**: receipt_number, transaction (one-to-one), kind (payment/refund), order_total_at_issue, balance_after
  (snapshots printed on the document), issued_at, issued_by.
- **Notification**: user (empty for guests), order, kind, message, created_at, read_at, email_to, emailed_at, email_error, whatsapp_sent_at, whatsapp_sent_by.
- **SiteProfile** (one row): tagline, about, address, opening_hours, phone, whatsapp, email, map_url, show_prices. Owner-edited, audit-logged.
- **ImportDocument**: an uploaded old invoice PDF (private file, sha256, extracted text, uploaded_by/at).
- **ImportRecord**: order (one-to-one), old_reference (unique, case-insensitive check), source (pdf/paper),
  document, original_date, imported_by/at.
- **AuditLog** (append-only): actor, action, object_type, object_id, details (JSON), ip_address, created_at.

## Business rules
- Order statuses: Received, Processing, Ready for collection, Delivered/Collected, Cancelled.
  Every change goes through one service function that writes OrderStatusHistory.
- Manual status moves: Received → Processing → Ready for collection, or one step back to fix a mistake
  (confirmed by the owner 2026-12-08).
  Delivered/Collected is set only by the owner closing the order; Cancelled only by the owner's cancel action.
- **Closing (owner, 2026-12-08):** an order is completed only when the owner closes it, and only once every item is
  handed over and the balance is ₦0.00. After closing, nothing on the order can change: no items, payments, refunds,
  reversals, hand-overs or status moves. Mistakes must be caught before the owner closes.
- Items can't be changed on collected or cancelled orders. An order always keeps at least one item.
- Every order stores customer name + phone, guest or not.
- Totals and balances are **always calculated, never stored or typed**:
  total = Σ(quantity × unit_price); net paid = Σ(transaction.amount); balance = total − net paid.
- Financial records are never edited or deleted (enforced in model, admin, and a DB trigger).
  Mistakes are fixed by a reversal entry plus a new correct entry.
- Overpayment is refused (order row locked during the check). Item changes may not drop the total below net paid
  (refund first). Reversals can't leave net paid below ₦0 or above the total. No money is recorded on cancelled orders.
- Refunds, reversals, cancellations, price changes: **Owner only**, reason required.
- Item edits: Staff may edit until any payment transaction exists; after that Owner only,
  even if the payment was later reversed. Edits after payment are audit-logged.
- Collection: refused unless balance is ₦0.00 or an owner CollectionApproval exists (recorded).
  Cannot collect more than outstanding. Hand-overs are permanent (no corrections, owner 2026-12-08).
  Collecting the last item does not close the order; the owner does that (see Closing).
- Cancellation: Owner only, and only when net paid = ₦0.00 (refund/reverse first) and nothing has been handed over.
- Collection can happen at any open status (Received, Processing, Ready). An owner approval lapses if the balance
  rises after it was given. Item quantities can't drop below what was handed over; collected items can't be removed.
- Documents: drop-off ticket (uses order number), payment receipt, refund slip clearly labelled
  "Refund". Reversals get no slip. Printable and on screen.
- Sign-up: name, email, optional phone, password. A 6-digit email code (15 min, 5 tries, hashed, a new code replaces the old)
  verifies the email and logs in. Completing a password reset also verifies the email.
- Login: **verified email only**. Phone login is off until SMS verification exists.
- Guest tracking: order number + phone, rate-limited, shows that one order only.
- Guest-order linking is never automatic. After email verification, the customer confirms orders found by their
  verified email. Phone matches are never listed (profile phones are unverified, and order number + phone opens
  tracking); the customer types the order number from their drop-off ticket instead.
  Email matches link on customer confirmation; phone-only matches also need staff approval.
  Every link decision is audit-logged.
- Customers only ever see their own records (portal querysets go through `for_customer(user)`;
  other customers' records return 404).
- Password reset by email: single-use, expiring, rate-limited, same response whether or not the email exists.
- Login rate-limiting via django-axes (proposed: 5 failures → 15-minute lockout), lockouts audit-logged.
- Notifications (in-app + email): order received, ready for collection, payment recorded,
  order cancelled, refund issued. Account holders: in-app + their verified email. Guests: no email (owner, 2026-12-08).
  Guests get WhatsApp instead: each order has a WhatsApp number (defaults to the phone). Staff tap
  "Send on WhatsApp" (opens WhatsApp with the message ready) and mark it sent. Automatic sending needs a
  WhatsApp Business provider (later). Emails are sent only after the change is saved; failures are recorded.
  Messages never include staff reasons or notes.
- Currency: Nigerian naira, shown as ₦12,500.00.

## Phases
0. Setup (venv, PostgreSQL, settings, .env, CLAUDE.md, first commit)
1. Foundations: custom User, email login, roles, password reset, rate-limiting, audit, counters, branch, ₦ formatting, base layout
2. Catalog and orders (staff side)
3. Money: payments, receipts, refund slips, refunds/reversals, cancellation rules + tests
4. Collection: partial hand-overs, owner approval, automatic status + tests
5. Staff dashboard: balances, undelivered, awaiting action, search, guest-link approval queue
6. Customer portal: tracking, guest-order linking, "my orders", isolation + tests
   (sign-up and email verification were brought forward on the owner's request after Phase 2)
7. Notifications
8. Public website
9. Historical import: an owner-only option to import records from PDF invoices, if the owner has them;
   otherwise records start fresh. Sources: a paper book and printed/digital invoices (owner, 2026-12-08).
   Built without a sample: the PDF's text is shown next to the form and a few fields are guessed (reference,
   phone, email, date, total, paid). The owner checks everything. Imported orders get a new ALH- number, keep the
   old prices and date, record "paid before" as a payment with method "Paid before (old record)" and no receipt,
   record items already collected as one hand-over, and send no message. All normal rules apply afterwards.
   Uploaded PDFs are stored in the database (private, owner-only download), so database backups include them.
10. Hardening, hosting, email provider, nightly backups with off-site copy and a tested restore.
   Free plan first (owner, 2026-12-08): Render free web service + Neon free Postgres (Frankfurt) + Brevo free
   email (300/day) + encrypted nightly backups to Backblaze B2 via GitHub Actions (kept 30 days) with a monthly
   automatic restore test. Added gunicorn and whitenoise. Security headers, CSP (no inline scripts), HTTPS-only
   cookies, private admin URL, /healthz without DB access, owner Diagnostics page. Setup steps: docs/DEPLOY.md,
   docs/BACKUPS.md. After the first deploy: set CLIENT_IP_HEADER from the Diagnostics page.
11. Later: online payment and open decisions

## Open decisions (do not invent; v1 assumption in brackets)
Pickup/delivery (none) · weighing vs per-item (per item) · deposits (not required) ·
discounts (none) · branches (one shop, optional field) · notification channels (in-app + email) ·
online payment provider (later) · hosting and email (free plans for now; own domain later) · automatic WhatsApp provider (later).
