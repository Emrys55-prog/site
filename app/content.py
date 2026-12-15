"""Text for the SEO pages and articles.

Every page here starts as a DRAFT ("draft": True): it is visible to visitors with a
"draft" notice, hidden from search engines (noindex) and left out of the sitemap.
When you have written the real content, change "draft" to False.

Anything in [square brackets] is a placeholder for you to replace with real details.
Only write facts that are true, and numbers you can prove.
"""

CTA = "Start a project"

# Links that appear in the side rail and the footer. Links with an empty "url" are hidden.
SOCIAL_LINKS = [
     {"name": "GitHub", "icon": "github", "url": "https://github.com/Emrys55-prog"},
    {"name": "LinkedIn", "icon": "linkedin", "url": "https://www.linkedin.com/authwall?trk=gf&trkInfo=AQE8c33Oh6b-jwAAAaCVyZggmsUM6MBF8rQAINpVdIZWYeN75TW_KzpAgdd5R-jifKtBlkV71cj9MBTiBmZl9jjvs2x_I6I9CQnbvoae3CGicGmYDObS6GE_bakf-uRvf7VcU1Y%3D&original_referer=https%3A%2F%2Fl.instagram.com%2F&sessionRedirect=https%3A%2F%2Fwww.linkedin.com%2Fin%2Fyamacraw-ardent-a966b6414%3Futm_source%3Dshare_via%26utm_content%3Dprofile%26utm_medium%3Dmember_android%26fbclid%3DPAcGRvZgJleHRuA2FlbQIxMQBzcnRjBmFwcF9pZA81NjcwNjczNDMzNTI0MjcAAafQmqmxNftv9kuNPpLyb5MZFpYtoqiHmpRGUUXxNSXPJEstymRKY68sa57Zpw_aem_Wn6vFVgYNTNhFEaEIvZYow&utm_source=share_via&utm_medium=member_android&utm_content=profile&fbclid=PAdGRzdgUSMaVwZG9mAmV4dG4DYWVtAjExAHNydGMGYXBwX2lkDzU2NzA2NzM0MzM1MjQyNwABp9CaqbE1-2_2S40-kvJvkxkWli2iqIealEZRRfE1Jc8kSy3KZEpjryxrntmn_aem_Wn6vFVgYNTNhFEaEIvZYow"},    # TODO: paste your LinkedIn profile URL
    {"name": "Instagram", "icon": "instagram", "url": "https://www.instagram.com/yama_c_raw?stkn=MXY2Yjh5NWNpbDg4cw=="},  # TODO: paste your Instagram URL
    {"name": "WhatsApp", "icon": "whatsapp", "url": "{whatsapp}"},  # filled in by main.py
    {"name": "YouTube", "icon": "youtube", "url": "https://youtube.com/@yamacrawardent?si=oHPX_m3FtCOyaEWP"},      # TODO: paste your YouTube channel URL
    {"name": "Email", "icon": "mail", "url": "mailto:hello@techyamacraw.co.ke"},
]

CONTENT_PAGES = {
    "/services": {
        "draft": True,
        "label": "SERVICES / 001",
        "title": "Services: M-Pesa integration, backend development and hosting | Techyamacraw",
        "description": "M-Pesa and Daraja integration, backend and API development, and hosting for small businesses in Kenya.",
        "h1": "Services",
        "lead": "Three ways I help Kenyan businesses take payments and run reliable systems.",
        "crumbs": [("Home", "/"), ("Services", "/services")],
        "cards": [
            {"title": "M-Pesa & Daraja integration", "text": "STK Push, callbacks, verification and reconciliation.", "url": "/services/mpesa-integration"},
            {"title": "Backend & API development", "text": "Databases, authentication, APIs and transaction processing.", "url": "/services/backend-development"},
            {"title": "Hosting", "text": "Deployment and hosting for smaller websites and APIs.", "url": "/services/hosting"},
        ],
        "sections": [],
    },
    "/services/mpesa-integration": {
        "draft": True,
        "label": "SERVICE / M-PESA",
        "title": "M-Pesa & Daraja API Integration in Kenya | Techyamacraw",
        "description": "STK Push, callbacks, transaction verification and reconciliation for Kenyan businesses, tested in the Safaricom sandbox before real money moves.",
        "h1": "M-Pesa & Daraja API integration for Kenyan businesses",
        "lead": "Accept M-Pesa payments in your website or app, with every result recorded once and checked against your own records.",
        "crumbs": [("Home", "/"), ("Services", "/services"), ("M-Pesa integration", "/services/mpesa-integration")],
        "cta": CTA,
        "sections": [
            {"h": "What you get", "items": [
                "STK Push (M-Pesa Express) requests sent from your site or app",
                "Callback handling that records each payment result once",
                "Transaction status checks and verification",
                "Reconciliation against your own records",
                "Testing in the Safaricom sandbox before going live",
            ]},
            {"h": "How it works", "paras": ["[Placeholder: describe your steps, for example requirements, Daraja credentials, build, sandbox tests, go-live and support. Keep it to 4 or 5 short steps.]"]},
            {"h": "Who it is for", "paras": ["[Placeholder: the kinds of clients you work with, for example shops, schools, service businesses and software products.]"]},
            {"h": "Pricing", "paras": ["Free initial consultation. Small projects from KES 500.", "[Placeholder: explain how larger projects are quoted, and what affects the price.]"]},
        ],
        "faq": [
            ("How long does an M-Pesa integration take?", "[Placeholder: give your honest typical timeline.]"),
            ("Do I need a Safaricom developer account?", "Yes. Integrations run on credentials from Safaricom's Daraja platform. [Placeholder: say how you help clients get them.]"),
            ("Can you fix an integration that already exists?", "Yes. Problems like STK Push timeouts or callbacks that never arrive are things I work on. [Placeholder: add what you usually check first.]"),
        ],
    },
    "/services/backend-development": {
        "draft": True,
        "label": "SERVICE / BACKEND",
        "title": "Backend & API Development for Small Businesses in Kenya | Techyamacraw",
        "description": "Database design, authentication, API endpoints and transaction processing built to be clear and maintainable.",
        "h1": "Backend & API development",
        "lead": "The systems behind your website or app: data, logins, APIs and payment processing, built to be clear and maintainable.",
        "crumbs": [("Home", "/"), ("Services", "/services"), ("Backend development", "/services/backend-development")],
        "cta": CTA,
        "sections": [
            {"h": "What you get", "items": [
                "Database design for your data and your business rules",
                "Authentication and access control",
                "API endpoints for your website, app or partners",
                "Transaction processing you can audit",
            ]},
            {"h": "Tools", "paras": ["PHP, MySQL, REST APIs, JavaScript, Git, and Python with FastAPI. [Placeholder: add anything else you work with.]"]},
            {"h": "How I work", "paras": ["[Placeholder: describe how you plan, build in small testable steps, show progress and hand over.]"]},
        ],
        "faq": [
            ("Can you add to a system someone else built?", "[Placeholder: explain how you approach existing code.]"),
            ("Who owns the code?", "[Placeholder: state your ownership and handover terms clearly.]"),
        ],
    },
    "/services/hosting": {
        "draft": True,
        "label": "SERVICE / HOSTING",
        "title": "Website & API Hosting for Small Businesses in Kenya | Techyamacraw",
        "description": "Deployment and hosting for smaller websites and APIs, set up to stay online and load quickly.",
        "h1": "Hosting for smaller websites and APIs",
        "lead": "Deployment and hosting, set up so your site stays online and loads quickly.",
        "crumbs": [("Home", "/"), ("Services", "/services"), ("Hosting", "/services/hosting")],
        "cta": CTA,
        "sections": [
            {"h": "What is included", "items": [
                "Deployment of your website or API",
                "HTTPS and a secure configuration",
                "Performance basics: compressed images, caching and fast pages",
                "[Placeholder: backups, monitoring or support you offer]",
            ]},
            {"h": "Who it is for", "paras": ["[Placeholder: describe the sites and APIs you host and the size you suit.]"]},
            {"h": "Pricing", "paras": ["[Placeholder: add your hosting prices or how they are quoted.]"]},
        ],
        "faq": [
            ("Where is my site hosted?", "[Placeholder: say where and on what, honestly.]"),
            ("What happens if the site goes down?", "[Placeholder: describe your monitoring and response.]"),
        ],
    },
    "/case-studies/daraja-platform": {
        "draft": True,
        "label": "CASE STUDY / DARAJA",
        "title": "Case study: Multi-tenant M-Pesa Daraja payments system | Techyamacraw",
        "description": "How a multi-tenant M-Pesa Daraja payments platform with a client dashboard was built: STK Push, callbacks, reconciliation and separated business data.",
        "h1": "Multi-tenant Daraja payments system",
        "lead": "An M-Pesa platform where several businesses take STK Push payments and each sees only its own records.",
        "crumbs": [("Home", "/"), ("Projects", "/projects"), ("Daraja platform", "/case-studies/daraja-platform")],
        "cta": CTA,
        "sections": [
            {"h": "Overview", "items": [
                "Multi-tenant: each business has its own organisation-scoped data",
                "STK Push, callbacks, transaction verification and reconciliation",
                "A client dashboard for payments and transactions",
            ]},
            {"h": "The problem", "paras": ["[Placeholder: describe the problem the platform solved, in plain language.]"]},
            {"h": "The approach", "paras": ["[Placeholder: explain 3 or 4 key decisions, for example separating each business's data, handling callbacks once, and reconciling against records.]"]},
            {"h": "Results", "paras": ["[Placeholder: add only real, provable results. Leave this out if you do not have numbers yet.]"]},
            {"h": "Stack", "items": ["PHP", "MySQL", "Safaricom Daraja API", "REST APIs"]},
        ],
        "faq": [],
    },
    "/about": {
        "draft": True,
        "label": "ABOUT / 001",
        "title": "About Emmanuel Juma Odero | Techyamacraw",
        "description": "Emmanuel Juma Odero is a software engineer in Nairobi building M-Pesa integrations and backend systems for small businesses.",
        "h1": "About Emmanuel Juma Odero",
        "lead": "I'm a software engineer in Nairobi, Kenya. I build M-Pesa and Daraja integrations and the backend systems behind them.",
        "crumbs": [("Home", "/"), ("About", "/about")],
        "cta": CTA,
        "sections": [
            {"h": "Who I am", "paras": [
                "Techyamacraw is a software engineering and fintech venture run by Emmanuel Juma Odero, a BSc Computer Science student at Tharaka University.",
                "[Placeholder: your story in 3 or 4 sentences: why payments, what you have built, and what you care about.]",
            ]},
            {"h": "What I focus on", "items": [
                "M-Pesa & Daraja integration",
                "Backend & API development",
                "Hosting for smaller websites and APIs",
                "Research into AI architecture and quantitative research",
            ]},
            {"h": "How to work with me", "paras": ["Free initial consultation. Small projects from KES 500. [Placeholder: say how you like to start and communicate.]"]},
        ],
        "faq": [],
    },
}

ARTICLES = [
    {
        "slug": "stk-push-callback-not-arriving",
        "draft": True,
        "date": "2026-11-21",
        "read_min": 6,
        "title": "Why your STK Push callback never arrives (and how to fix it)",
        "description": "The most common reasons an M-Pesa STK Push callback never reaches your server, and how to check each one.",
        "sections": [
            {"h": "The symptom", "paras": ["[Placeholder: describe what the developer sees, for example the prompt works on the phone but your server never records the result.]"]},
            {"h": "Causes to check", "items": [
                "[Placeholder: callback URL is not public or not using HTTPS]",
                "[Placeholder: a firewall or security rule blocks Safaricom's requests]",
                "[Placeholder: the server returns an error instead of a quick success reply]",
                "[Placeholder: sandbox and production use different settings]",
            ]},
            {"h": "How to debug it", "paras": ["[Placeholder: step by step, with logs and a safe way to test.]"]},
        ],
    },
    {
        "slug": "mpesa-callback-idempotency",
        "draft": True,
        "date": "2026-11-21",
        "read_min": 5,
        "title": "Idempotency in M-Pesa callbacks: why one payment must count once",
        "description": "Why a payment callback can arrive more than once, and how to make sure each payment is recorded exactly once.",
        "sections": [
            {"h": "Why duplicates happen", "paras": ["[Placeholder: explain retries and repeated notifications in plain language.]"]},
            {"h": "The rule", "paras": ["[Placeholder: explain recording a result once, by a unique reference.]"]},
            {"h": "A simple pattern", "items": ["[Placeholder: unique key per payment]", "[Placeholder: check before updating]", "[Placeholder: never move a completed payment back]"]},
        ],
    },
    {
        "slug": "daraja-sandbox-vs-production",
        "draft": True,
        "date": "2026-11-21",
        "read_min": 5,
        "title": "Daraja sandbox vs production: what changes before you go live",
        "description": "A checklist of what is different between the Safaricom Daraja sandbox and production, so go-live has no surprises.",
        "sections": [
            {"h": "Why the sandbox is not enough", "paras": ["[Placeholder: explain what the sandbox does and does not prove.]"]},
            {"h": "Go-live checklist", "items": ["[Placeholder: credentials and shortcode]", "[Placeholder: callback URLs]", "[Placeholder: testing with a small real payment]"]},
        ],
    },
]
