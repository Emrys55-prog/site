# site.md — techyamacraw.co.ke (personal / company site)

Working document for the site rebuild. Update it as decisions change.
Last updated: 19 Dec 2026.

---

## 1. Goal

Rebuild the personal site in **Python (FastAPI)** while the current **PHP site keeps running**, then switch over only when the new one is tested. Long-term reason: Python is the main language for the AI-architect path; PHP becomes the side language.

Scope for the first rebuild: **the site only**. The MPESA APP (CrawPay core) is a separate project and comes after.

Time budget: about **2 weeks**, including learning FastAPI basics.

## Database migrations

Run migrations from the repository root before starting the app:

```powershell
python -m pip install -r requirements.txt
alembic upgrade head
```

Set `DATABASE_URL` to the intended database before running the command. For Neon,
the runtime uses its pooled PostgreSQL URL; Azure deployments use a separate
`MIGRATION_DATABASE_URL` direct URL for Alembic. The
initial migration creates a new database or adopts the app's legacy schema,
adding missing tables and the `reason` and `source` payment columns while
preserving existing rows. It stops if other expected columns are missing instead
of claiming that an incomplete schema was migrated. Back up the database before
the first production migration. Future schema changes must be made in a new
migration; application startup no longer creates or alters tables. The initial
adoption migration is intentionally not reversible because downgrading it could
delete existing data.

## Azure + Neon staging deployment

The repository includes a **manual, staging-only** GitHub Actions workflow at
`.github/workflows/deploy-azure-staging.yml`. It runs the tests, applies Alembic
migrations to the staging Neon database using a direct connection, deploys to an
Azure Linux App Service, then checks `/api/health` (including a database query).
It does not deploy on every push, change Cloudflare routing, copy old database
records, or make the payment gateway integration live.

### One-time setup

1. Create a Neon staging project/database first and choose its region carefully;
   Neon regions cannot be changed after project creation. Create a separate
   Azure **Linux** Web App for staging using Python 3.14, in the closest suitable
   Azure region to Neon and your users. Keep the existing PHP site and its Azure
   app untouched. Staging can use a free plan while payments are disabled; use
   a paid plan before handling real payments because the free plan has no
   production SLA.
2. Add Neon's **pooled** connection URL to the Azure app setting `DATABASE_URL`
   (include `sslmode=require`). Use the **direct, non-pooled** URL for the GitHub
   secret in step 4. Keep staging and production databases separate.
3. In Azure app settings, configure:
   - `SITE_URL` to the exact staging default domain Azure shows under the app
     name, including `https://`.
   - `SITE_NOINDEX=1` so the staging site sends `X-Robots-Tag: noindex, nofollow`.
   - `PAYMENTS_ENABLED=0` so public staging cannot initiate real payments.
   - A strong `ADMIN_PASSWORD` and an `ADMIN_USER`.
   - `SCM_DO_BUILD_DURING_DEPLOYMENT=true` (the workflow also sets this).
   - SMTP settings only if staging needs to send email.
   Do not add live payment credentials to staging.
4. In GitHub, create a `staging` environment with these **variables**:
   `AZURE_RESOURCE_GROUP`, `AZURE_WEBAPP_NAME`, and `AZURE_WEBAPP_URL`. Set
   `AZURE_WEBAPP_URL` to the exact default domain Azure displays, including
   `https://` but with no path or trailing slash. Azure may generate a hostname
   that differs from the app name; the workflow uses this URL for its health
   check.
   Add these **secrets**: `MIGRATION_DATABASE_URL`,
   `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, and `AZURE_SUBSCRIPTION_ID`.
   Configure Azure federated credentials for this repository's `staging`
   environment and grant the identity `Website Contributor` access to the
   staging Web App. Do not use a publish profile or put credentials in the
   repository.
5. From GitHub Actions, manually run **Deploy Azure staging** from the `master`
   branch. Check that the workflow's tests, migration, deployment, and health
   check all pass before testing the site at its Azure staging URL.

`DATABASE_URL` accepts the standard PostgreSQL URL formats and selects psycopg 3.
The deployed app checks database connectivity at `/api/health`. Keep the Neon
runtime URL pooled and the migration URL direct; do not expose either URL to
browser code.

### Before any production cutover

- Alembic creates/adopts schema; it does **not** copy existing PHP, SQLite, or
  M-Pesa transaction data. Back up the current data and plan any required import
  separately. Never point this site at the M-Pesa app's core database.
- The payment adapter in `app/payments_client.py` still needs the actual
  gateway request/status formats implemented and verified. Do not switch live
  payments to this replacement until that work and callback testing are done.
  Set `PAYMENTS_ENABLED=1` in production only after that verification; payment
  initiation is disabled unless this setting is explicitly `1`.
- Production app settings must include the production `DATABASE_URL`, canonical
  `SITE_URL`, `SITE_NOINDEX=0`, admin credentials, and (only after the adapter
  is verified) `PAYMENTS_ENABLED=1`, `PAYMENTS_API_URL`, `PAYMENTS_STATUS_URL`,
  `PAYMENTS_API_KEY`, and the matching `WEBHOOK_SECRET`. Keep all credentials
  in Azure app settings or a secret store, never in the repository.
- Use paid hosting and a database plan with backups for real transactions.
  Configure production secrets separately, protect the production GitHub
  environment with approval, and only then deliberately update Cloudflare.
- In Cloudflare, bypass caching for all `/api/*` and admin paths. The Worker
  must forward payment/webhook POST bodies, query strings, status codes, and
  relevant headers unchanged. Cache static assets only.

---

## 2. Recommended architecture

**Server-rendered FastAPI + Jinja2 templates**, not a single-page JavaScript app.

Why: the site is mostly content (one page, a CrawPay page, a projects hub). Server-rendered HTML is fast, crawlable by Google without running JavaScript, and simple to host. A React/Vue front end would add weight and SEO risk for no benefit here.

### Building blocks

| Layer | Choice | Notes |
| --- | --- | --- |
| Web framework | FastAPI | Routers per feature |
| Templates | Jinja2 | One `base.html` with the head, nav, footer, SEO tags; pages extend it |
| Validation | Pydantic | Contact form, review form, webhook payloads |
| Database access | SQLAlchemy 2 + Alembic | Migrations from day one |
| Database | Neon PostgreSQL when deployed; SQLite locally | Never shared with the M-Pesa app |
| Static files | Served with long cache headers, fingerprinted names | Cloudflare caches them at the edge |
| Config | `.env` + a settings module | No secrets in code or in git |
| Tests | pytest + FastAPI TestClient | Pages return 200, redirects, form validation, webhook verification |

### Suggested folder layout

```
site/
  app/
    main.py              app creation, middleware, router registration
    config.py            settings loaded from environment
    db.py                engine and session
    routers/
      pages.py           home, crawpay, projects hub
      reviews.py         submit + list approved reviews
      contact.py         contact form
      webhooks.py        receives payment results from the M-Pesa app
      seo.py             sitemap.xml, robots.txt
    services/
      payments_client.py ALL calls to the M-Pesa gateway live here
      reviews_service.py moderation rules
      mail.py            outgoing email
    models/              SQLAlchemy models
    schemas/             Pydantic schemas
    templates/
      base.html
      partials/          nav, footer, project tile, review card
      pages/             home.html, crawpay.html, projects.html, 404.html
    static/
      css/  js/  images/  icons/
  migrations/            Alembic
  tests/
  .env.example
  requirements.txt
  README.md
```

### Key design rules

1. **Own database.** The site stores only its own data: reviews/ratings (with an `approved` flag), contact messages, and a small record of payment attempts (reference, amount, status). No Daraja secrets, ever.
2. **The site is an M-Pesa client.** It registers as a merchant of the M-Pesa app, gets its own API credentials, starts payments through the API, and learns results through the merchant webhook. It never connects to the M-Pesa database, not even read-only.
3. **One payments module.** All gateway calls go through `payments_client.py` (base URL, credentials, request format). Today it points at the old PHP gateway; when the new MPESA APP is ready, only this module changes.
4. **Webhook endpoint hardening.** Verify the sender (signature or shared secret), process each event once (idempotency), and respond fast.
5. **Moderation from day one.** Reviews are hidden until approved. No test entries go live.
6. **Keep URLs stable.** Same paths as the current site, so Google's index is not disturbed. Anything that must move gets a 301.
7. **Staging is not indexed.** Any test address (for example the `azurewebsites.net` host) sends `X-Robots-Tag: noindex` and a canonical tag pointing to the real domain.

### Hosting and routing (current setup)

- The FastAPI replacement is staged separately on Azure App Service for Linux and uses its own Neon PostgreSQL database.
- Cloudflare Worker continues to route `techyamacraw.co.ke`; keep the current PHP site available until the replacement and payment flow are verified.
- The Worker must forward **every path**, the query string, status codes, and payment/webhook request bodies. Bypass caching for `/api/*` and admin paths; cache static assets only.
- Switch-over: run the FastAPI site on a separate address, test, then change the Worker route. Keep the PHP site deployed until the new one is stable, so rolling back is a route change.

---

## 3. Changes and decisions so far

### Brand

- Product name: **CrawPay** (replaces PayNexa). YamaPay was dropped because a payments company already uses that name.
- Name checks still to do: Google (in quotes), `.co.ke` / `.com` / `.ke` domains, social handles, GitHub, Kenya Industrial Property Institute trademark records. Near-name noted: CrowPay (agent payments), similar spelling.
- Logo: Egyptian Djed-pillar emblem, champagne gold on slate, gold **Y** with a red crescent. Palette: slate + champagne gold + one red accent. No neon green (avoids looking like Safaricom/M-Pesa).
- "M-Pesa" appears in text descriptions, not inside the logo.
- Files made: `crawpay-logo.svg`, `crawpay-emblem.svg`, `crawpay-card.svg`, `favicon.svg`.
- To do: outline the text in the SVGs (Inkscape: Path → Object to Path) so the font is the same everywhere; compare to the original screenshot and adjust.

### Favicon

- Flat gold Y on a rounded slate square, generated with RealFaviconGenerator (SVG, ICO, 96 px PNG, Apple touch icon, web manifest), version tag `?v=v1`.
- Live and verified in the browser. Google's live test sees the new tags; waiting for Google to update the search-result icon (days to weeks).
- To do: set `name` / `short_name` in `site.webmanifest` to Yamacraw if not done.

### Homepage "Latest work"

- Cut from four cards to **two**: the Daraja card and the CrawPay card.
- Removed: STRIDE and callback cards (images no longer loaded on the homepage).
- Each image has a round action button beside it:
  - Daraja: magnifier button + image tap open a **lightbox** with a larger screenshot (`daraja-large.webp`, loaded only on tap).
  - CrawPay: gold **Y** button with an arrow badge. The image itself is not a link.
- Grid: `repeat(auto-fit, minmax(280px, 1fr))`, stacking to one column under 900 px.
- To do: finish the lightbox script and `<dialog>`, crop credentials out of the Daraja screenshot (cover with a solid block, not a blur), and point the CrawPay button at the projects hub once it exists.

### Image speed (original problem)

- Measured: `paynexa.png` 1,504 kB (1.9 min), `stride.jpeg` 550 kB, `callback.jpeg` 273 kB, `me.jpeg` 182 kB (12.8 s), `daraja.jpeg` 110 kB. Page about 2.7 MB; "Finish" about 1.9 min, which points to slow delivery as well as heavy files.
- Fixes: WebP (Daraja card 109 kB → 28 kB), SVG for the CrawPay card, `width`/`height` on every image, `loading="lazy"` below the fold (not on the top image), delete unused files.
- Still to test: the same image on the `azurewebsites.net` address vs the real domain. If the domain is slower, the Worker is the cause; cache static files at Cloudflare.

### Pages

- `paynexa.php` → `crawpay.php` (opens locally; Apache rules block root files, so new pages must be allowed through). Add a **301 redirect** from the old URL.
- CrawPay page top section needs a layout rework (columns misaligned, wrapped label, low-contrast grey text, duplicate ⌘ icons in the architecture diagram).
- New: **projects hub** (`projects.php` in PHP, `/projects` in FastAPI) — a grid of small SVG tiles, one per project, each linking to its page. Projects live in a single list so adding one is one entry.
- Daraja card: needs a real target or an honest label ("Tap to enlarge").
- Remove the unused "View all" link and old `.work-thumb` / `.view-all` CSS.

### Language and architecture

- Python (FastAPI) becomes the main language; PHP stays as the side language and keeps running during the rebuild.
- Site first, MPESA APP later (its schema is already in MySQL and carries over to Python).
- Site gets its **own database**, and is registered as a client of the M-Pesa app.

### Data migration

- Identify which tables in the old shared database belong to the site (reviews/ratings, contact). Clients, STK requests and transactions stay with the M-Pesa side.
- Migrate only site tables. **Drop test reviews** ("fffff", "?", "quick system check"). Check that no masked phone numbers appear in public reviews.

---

## 4. Open questions

- Where does the live site's database sit today (laptop through the Cloudflare Tunnel, or elsewhere)?
- Site database: Neon PostgreSQL for the deployed FastAPI app; decide whether historic site-only records need a controlled import before cutover.
- Canonical host: `techyamacraw.co.ke` with or without `www`? Pick one and redirect the other.
- Which pages exist at launch: home, CrawPay, projects hub, plus service pages?

---

## 5. Two-week plan (site only)

| Days | Work |
| --- | --- |
| 1–4 | Learn FastAPI, Jinja2, Pydantic, SQLAlchemy basics in a small throwaway project |
| 5–9 | Rebuild pages with the same URLs; sitemap, robots, favicon files, 404 page |
| 10–12 | Site database, reviews with moderation, contact form, `payments_client.py` |
| 13–14 | Tests, run beside the PHP site on a separate address (noindex), switch the Worker route |

Do not push half-finished work. Test on localhost first, then deploy.

---

## 6. SEO — best practice for this site

Google's own advice is that helpful, people-first content matters more than any single trick, and that the Starter Guide's basics are about helping search engines crawl, index and understand the site. Check Search Central for the current wording of any specific rule before relying on it.

### 6.1 Crawling and indexing

- One canonical URL per page; add `<link rel="canonical">` to every page (absolute URL, https, chosen host).
- `sitemap.xml` listing all public pages; submit it in Search Console; update it when pages are added.
- `robots.txt`: do not block pages, CSS, JS, or the favicon files. Link the sitemap.
- Real 404 status for missing pages (not a 200 "not found" page); 301 for permanent moves.
- Make sure the Cloudflare Worker passes status codes and headers through unchanged.
- Stop Google indexing the `azurewebsites.net` host: `X-Robots-Tag: noindex` on that host and canonical tags pointing to the real domain.
- Check "Page indexing" and "Sitemaps" in Search Console after launch.

### 6.2 On-page basics (every page)

- Unique, descriptive `<title>` (keep it short enough to avoid truncation, roughly 50–60 characters) with the name and main topic, e.g. "M-Pesa Daraja Integration in Kenya — Techyamacraw".
- Unique meta description (roughly 150–160 characters) that summarises the value; Google may still choose its own snippet.
- One `<h1>` per page, then a logical `<h2>`/`<h3>` outline.
- Descriptive `alt` text on meaningful images; empty `alt` on decorative ones.
- Descriptive link text ("M-Pesa integration services", not "click here").
- Internal links between home, services, CrawPay and the projects hub.
- Keep the homepage title and description stable while migrating, so rankings do not wobble.
- Keep the owner's name in the homepage title if it should appear in the blue link.

### 6.3 Snippets and clean search results

- Search results showed widget text ("Confirm KES 1,200 … Success …"). Add `data-nosnippet` to the payment demo widget and to navigation blocks you do not want in snippets.
- Do not rely on keywords stuffed into the description; write for people.

### 6.4 Site structure and content (the biggest gain)

- Move from one page to **separate pages**, each aiming at one topic:
  - M-Pesa / Daraja integration (STK Push, callbacks, reconciliation)
  - Backend and API development
  - Hosting for small sites and APIs
  - Case studies: Multi-tenant Daraja platform, CrawPay (be honest about "under development")
- Each page: a clear explanation, who it is for, a short process, an FAQ with real client questions, and a clear contact action.
- Target phrases people actually search, for example: M-Pesa integration Kenya, Daraja API developer, STK Push integration, M-Pesa payment gateway for business, M-Pesa callback not working.
- Write in plain language with concrete facts (what was built, with what stack, what it does). No fake testimonials or inflated claims.

### 6.5 Structured data (JSON-LD)

- Add JSON-LD to the head, validated with Google's Rich Results Test / Schema Markup Validator:
  - `Organization` (or `ProfessionalService`) with name, URL, logo, contact, area served (Kenya), `sameAs` links (GitHub, LinkedIn, etc.)
  - `WebSite`
  - `BreadcrumbList` on inner pages
  - `Person` for the founder if the site presents him
- Only mark up what is visible on the page and true. Do not add review/rating markup for reviews that are not real, independent, and displayed.

### 6.6 Site name and favicon in results

- Favicon: square, at least 48×48 px and a multiple of 48, stable URL, crawlable, referenced with `<link rel="icon">` on the homepage. Already in place; waiting on recrawl.
- Add `WebSite` structured data with the site name so Google knows the preferred name ("Techyamacraw").

### 6.7 Speed and experience

- Core Web Vitals targets (at the 75th percentile): LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1.
- Images: WebP/AVIF or SVG, correct dimensions, `width`/`height` set, lazy-load only below the fold, never lazy-load the main top image.
- Cache static files at Cloudflare; compress text (gzip/brotli); avoid heavy fonts (use one family, `font-display: swap`).
- Mobile-first layout and large tap targets; test in 360–400 px emulation.
- Measure with Lighthouse, PageSpeed Insights, and Search Console's Core Web Vitals report (real-user data appears once there is enough traffic).

### 6.8 Local and trust signals (Kenya)

- Google Business Profile as a **service-area business** (no home address published); real categories and services; consistent name, phone and email everywhere.
- Real reviews from real clients only, with permission. Never write or buy reviews.
- Visible contact details, about section, and clear description of who runs the business.
- Keep the `.co.ke` domain, `lang="en"` on `<html>`, and mention Nairobi / Kenya naturally where true.

### 6.9 Off-page

- Complete GitHub and LinkedIn profiles linking to the site; consistent bio.
- Publish a few genuine technical write-ups (for example: how an STK Push callback is handled safely, idempotency in payment callbacks) on the site and share them.
- List in legitimate directories relevant to Kenyan developers and businesses.
- Earn links by being useful; do not buy links or join link schemes.

### 6.10 Visibility in AI-powered search

- State facts clearly and early on each page (who, what, where, for whom, price range if public).
- Use FAQ sections with direct answers, and keep structured data accurate.
- Keep pages crawlable and fast; the same fundamentals help here.

### 6.11 Things to avoid

- Keyword stuffing, hidden text, doorway pages, copied content, mass-generated thin pages.
- Test or junk user content on public pages (clean the review feed).
- Changing URLs without redirects.
- Blocking CSS/JS/images in `robots.txt`.

### 6.12 Migration checklist (PHP → FastAPI)

1. List every current public URL and its title/description.
2. Rebuild with identical URLs, titles, descriptions and canonical tags.
3. Write redirects for anything that changes (for example `paynexa.php` → `/crawpay`).
4. Test on a noindex staging address; compare with the old pages.
5. Switch the Worker route; confirm status codes, `robots.txt`, `sitemap.xml`, favicon files, and the homepage in Search Console URL Inspection (live test).
6. Re-submit the sitemap and request indexing for the key pages.
7. Watch Page indexing and Performance for 2–4 weeks; roll back the route if something breaks.

### 6.13 Routine

- Monthly: Search Console check (indexing errors, queries, pages, Core Web Vitals), Lighthouse run on the key pages, review moderation queue, check for broken links.
- After each new page: add to sitemap, request indexing, add internal links from existing pages.

---

## 7. Next actions (in order)

1. Decide the open questions in section 4.
2. Finish the current PHP homepage clean-up and push (lightbox, `daraja-large.webp`, `me.webp`, clean reviews, `data-nosnippet`).
3. Start FastAPI learning (days 1–4), then rebuild pages.
4. Build the projects hub and service pages as part of the rebuild (same design as the PHP version).
5. Register the site as a client of the M-Pesa app when its API exists; until then use the old gateway through `payments_client.py`.
