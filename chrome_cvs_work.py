from pathlib import Path

import pymupdf


SOURCE_DIR = Path(r"C:\Users\LENOVO\Downloads")
WORK_DIR = Path(r"C:\Users\LENOVO\AppData\Local\Temp\chrome-cv-personalized")
WORK_DIR.mkdir(parents=True, exist_ok=True)

LEFT = 45.3543
RIGHT = 549.9213
WIDTH = RIGHT - LEFT
NAVY = (15 / 255, 23 / 255, 42 / 255)
ORANGE = (180 / 255, 83 / 255, 9 / 255)
BODY = (30 / 255, 41 / 255, 59 / 255)
MUTED = (100 / 255, 116 / 255, 139 / 255)
HEADER = (71 / 255, 85 / 255, 105 / 255)
URLS = {
    "email": "mailto:yamacrawardent@gmail.com",
    "phone": "tel:+254725951925",
    "domain": "https://techyamacraw.co.ke",
    "linkedin": "https://www.linkedin.com/in/yamacraw-ardent-a966b6414",
    "github": "https://github.com/Emrys55-prog",
    "hostel": "https://hostel.techyamacraw.co.ke/rooms.html",
    "payments": "https://payments.techyamacraw.co.ke/",
    "water": "https://page.techyamacraw.co.ke/",
    "crawpay": "https://github.com/Emrys55-prog/crawpay",
    "webhook": "https://github.com/Emrys55-prog/WEBHOOK-LAB",
    "cs50x": "https://cs50.harvard.edu/certificates/db5690cb-0637-4fba-aefc-01e9bc30cf87",
    "cs50p": "https://cs50.harvard.edu/certificates/35956dde-9db8-4760-a076-5c9c623849f3",
}


def get_lines(page):
    result = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            if line.get("spans"):
                result.append(
                    {
                        "spans": line["spans"],
                        "text": "".join(span["text"] for span in line["spans"]),
                        "bbox": pymupdf.Rect(line["bbox"]),
                    }
                )
    return sorted(result, key=lambda item: (item["bbox"].y0, item["bbox"].x0))


def find_line(lines, text):
    for line in lines:
        if text in line["text"]:
            return line
    raise ValueError(f"Missing source text: {text}")


def baseline(line):
    return line["spans"][0]["origin"][1]


def extract_fonts(doc, page, variant):
    return {
        "regular": Path(r"C:\Windows\Fonts\ArialNova.ttf"),
        "bold": Path(r"C:\Windows\Fonts\ArialNova-Bold.ttf"),
        "italic": Path(r"C:\Windows\Fonts\ArialNova-Italic.ttf"),
    }


def text_width(text, size, fonts, style="regular"):
    return pymupdf.Font(fontfile=str(fonts[style])).text_length(
        text, fontsize=size
    )


def put(page, x, y, text, size, fonts, style="regular", color=BODY):
    aliases = {"regular": "CVRegular", "bold": "CVBold", "italic": "CVItalic"}
    page.insert_text(
        (x, y),
        text,
        fontname=aliases[style],
        fontfile=str(fonts[style]),
        fontsize=size,
        color=color,
        overlay=True,
    )
    return text_width(text, size, fonts, style)


def wrap_text(text, size, max_width, fonts, style="regular"):
    lines = []
    current = ""
    for word in text.split():
        candidate = word if not current else f"{current} {word}"
        if text_width(candidate, size, fonts, style) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            if text_width(word, size, fonts, style) > max_width:
                raise ValueError(f"Unwrappable word: {word}")
            current = word
    if current:
        lines.append(current)
    return lines


def paragraph(page, text, x, y, size, leading, max_width, fonts, color=BODY):
    for line in wrap_text(text, size, max_width, fonts):
        put(page, x, y, line, size, fonts, color=color)
        y += leading
    return y


def linked_segments(page, x, y, items, size, fonts, color=HEADER, separator=" | "):
    separator_width = text_width(separator, size, fonts)
    for index, (text, uri) in enumerate(items):
        width = put(page, x, y, text, size, fonts, color=color)
        if uri:
            page.insert_link(
                {
                    "kind": pymupdf.LINK_URI,
                    "from": pymupdf.Rect(
                        x - 0.5, y - size - 2, x + width + 0.5, y + 2
                    ),
                    "uri": uri,
                }
            )
        x += width
        if index < len(items) - 1:
            put(page, x, y, separator, size, fonts, color=color)
            x += separator_width
    if x > RIGHT + 1:
        raise ValueError(f"Text exceeds the right margin: {x:.1f}")


def live_link_row(page, y, items, fonts, size=7.6, x=LEFT + 7):
    label = "Live: "
    put(page, x, y, label, size, fonts, "bold", BODY)
    x += text_width(label, size, fonts, "bold")
    linked_segments(page, x, y, items, size, fonts, ORANGE, "  |  ")


def project_block(page, y, title, stack, description, items, fonts, size=8.2):
    put(page, LEFT, y, title, size + 0.7, fonts, "bold", NAVY)
    y += 11
    put(page, LEFT, y, stack, size - 0.1, fonts, "italic", MUTED)
    y += 10.5
    y = paragraph(
        page, description, LEFT + 7, y, size, 10.6, RIGHT - LEFT - 7, fonts
    )
    live_link_row(page, y + 1, items, fonts)
    return y + 13


def minimal_project(page, y, title, description, items, fonts):
    put(page, LEFT, y, title, 8.7, fonts, "bold", NAVY)
    y += 11
    y = paragraph(page, description, LEFT + 7, y, 8.3, 10, WIDTH - 7, fonts)
    live_link_row(page, y, items, fonts, 7.4)
    return y + 12


def general_content(page, fonts, origins):
    paragraph(
        page,
        "Computer Science student at Tharaka University (expected 2030), focused on Python backend development. Built student accommodation, M-Pesa checkout, community water-service, and multi-tenant payment projects.",
        LEFT,
        origins["summary"],
        9.1,
        12,
        WIDTH,
        fonts,
    )

    y = origins["education"]
    put(
        page,
        LEFT,
        y,
        "B.Sc. Computer Science - Tharaka University | Expected graduation: 2030",
        9.2,
        fonts,
        "bold",
        BODY,
    )
    y += 13
    put(
        page,
        LEFT,
        y,
        "Kapenguria School - KCSE, Grade B (Plain) | 2022-2025",
        8.5,
        fonts,
        "italic",
        MUTED,
    )
    y += 13
    put(
        page,
        LEFT,
        y,
        "Independent study: linear algebra for machine learning, text embeddings, applied deep learning",
        8.2,
        fonts,
    )

    y = origins["skills"]
    skills = [
        ("Languages", "Python, SQL, JavaScript, HTML, CSS"),
        (
            "Backend & APIs",
            "FastAPI, Flask, Jinja2, SQLAlchemy, Pydantic, REST, HTTPX",
        ),
        ("Data", "PostgreSQL, MySQL, SQLite, Alembic"),
        ("Payments", "Safaricom Daraja, M-Pesa STK Push, callbacks, webhooks"),
        (
            "Testing & tools",
            "pytest, tenant isolation, credential encryption/key rotation, Git, GitHub, uv",
        ),
    ]
    for label, value in skills:
        lead = f"{label}: "
        put(page, LEFT, y, lead, 8.7, fonts, "bold", BODY)
        x = LEFT + text_width(lead, 8.7, fonts, "bold")
        for line in wrap_text(value, 8.7, RIGHT - x, fonts):
            put(page, x, y, line, 8.7, fonts)
            y += 11.5

    y = origins["projects"]
    y = project_block(
        page,
        y,
        "Tharaka Hostels + M-Pesa Checkout",
        "FastAPI | PostgreSQL | Jinja2 | HTTPX",
        "Built a hostel room catalog and booking flow with server-calculated totals and PostgreSQL reservations; checkout validates phone/amount and polls M-Pesa status.",
        [("Hostel site", URLS["hostel"]), ("M-Pesa checkout", URLS["payments"])],
        fonts,
    )
    y = project_block(
        page,
        y,
        "Water Matters - Water Request Marketplace",
        "FastAPI | PostgreSQL | JavaScript",
        "Developed client/provider flows for water requests, per-litre pricing, provider acceptance, and delivery/payment status updates.",
        [("Water Matters", URLS["water"])],
        fonts,
    )
    project_block(
        page,
        y,
        "CrawPay - Multi-tenant M-Pesa Gateway (in development)",
        "FastAPI | SQLAlchemy | MySQL",
        "Tenant-scoped payment constraints and encrypted Daraja credentials with masking and key rotation.",
        [("GitHub source", URLS["crawpay"])],
        fonts,
    )

    y = origins["extra"]
    y = project_block(
        page,
        y,
        "Daraja Webhook Lab - Local developer tool",
        "FastAPI | SQLite | pytest",
        "Captures and inspects synthetic callbacks; replay is restricted to configured loopback targets with payload/header safeguards.",
        [("GitHub source", URLS["webhook"])],
        fonts,
        8.1,
    )
    y += 2
    put(
        page,
        LEFT,
        y,
        "Certifications: CS50x - Introduction to Computer Science; CS50P - Introduction to Programming with Python (Harvard / edX, 2026)",
        8.0,
        fonts,
    )
    y += 12
    linked_segments(
        page,
        LEFT + 12,
        y,
        [("CS50x verification", URLS["cs50x"]), ("CS50P verification", URLS["cs50p"])],
        7.7,
        fonts,
        ORANGE,
        "  |  ",
    )
    y += 12
    put(
        page,
        LEFT,
        y,
        "Rugby: regional-level player; county-level trophy at Kapenguria School.",
        8.0,
        fonts,
        color=MUTED,
    )


def technical_content(page, fonts, origins):
    paragraph(
        page,
        "Computer Science undergraduate at Tharaka University (expected 2030), building Python backend and payment systems. Practical work with FastAPI, PostgreSQL, Daraja flows, tenant-scoped data, credential encryption, callbacks, and automated tests.",
        LEFT,
        origins["profile"],
        9.1,
        12,
        WIDTH,
        fonts,
    )

    y = origins["stack"]
    skills = [
        ("Backend", "Python, FastAPI, Flask, SQLAlchemy, Pydantic, Jinja2"),
        ("Databases", "PostgreSQL, MySQL, SQLite, Alembic"),
        (
            "Payments & APIs",
            "Daraja, STK Push, status queries, callbacks, webhooks, REST, HTTPX",
        ),
        (
            "Security & tests",
            "Tenant isolation, credential encryption/masking/key rotation, pytest, API testing",
        ),
        ("Tools", "Git, GitHub, uv, JavaScript, HTML, CSS"),
    ]
    for label, value in skills:
        lead = f"{label}: "
        put(page, LEFT, y, lead, 8.7, fonts, "bold", BODY)
        x = LEFT + text_width(lead, 8.7, fonts, "bold")
        for line in wrap_text(value, 8.7, RIGHT - x, fonts):
            put(page, x, y, line, 8.7, fonts)
            y += 11.5

    y = origins["projects"]
    y = project_block(
        page,
        y,
        "Tharaka Hostels + M-Pesa Checkout",
        "FastAPI | PostgreSQL | Jinja2 | HTTPX",
        "Room catalog and booking with server-calculated totals and reservations; separate checkout validates inputs, forwards a request to the M-Pesa proxy, and polls payment status.",
        [("Hostel site", URLS["hostel"]), ("Checkout", URLS["payments"])],
        fonts,
        8.0,
    )
    y = project_block(
        page,
        y,
        "Water Matters - Water Request Marketplace",
        "FastAPI | PostgreSQL | JavaScript",
        "Client/provider water requests, per-litre pricing, provider acceptance, and delivery/payment status updates.",
        [("Live project", URLS["water"])],
        fonts,
        8.0,
    )
    project_block(
        page,
        y,
        "CrawPay - Multi-tenant M-Pesa Gateway (in development)",
        "FastAPI | SQLAlchemy | MySQL",
        "Tenant-scoped payment constraints; encrypted organization-specific Daraja credentials, masking, key rotation, and isolation tests.",
        [("GitHub source", URLS["crawpay"])],
        fonts,
        8.0,
    )

    y = origins["extra"]
    put(page, LEFT, y, "Daraja Webhook Lab - Local tool", 8.5, fonts, "bold", NAVY)
    y += 11
    put(
        page,
        LEFT + 7,
        y,
        "FastAPI/SQLite callback capture and inspection; replay is restricted to configured loopback targets.",
        8.0,
        fonts,
    )
    y += 11
    live_link_row(page, y, [("GitHub source", URLS["webhook"])], fonts)
    y += 11
    put(
        page,
        LEFT,
        y,
        "CS50x: Introduction to Computer Science | CS50P: Introduction to Programming with Python (Harvard / edX, 2026)",
        7.9,
        fonts,
    )
    y += 11
    linked_segments(
        page,
        LEFT + 12,
        y,
        [("CS50x verification", URLS["cs50x"]), ("CS50P verification", URLS["cs50p"])],
        7.6,
        fonts,
        ORANGE,
        "  |  ",
    )

    y = origins["education"]
    put(
        page,
        LEFT,
        y,
        "Tharaka University - B.Sc. Computer Science | Expected graduation: 2030",
        8.6,
        fonts,
        "bold",
        BODY,
    )
    y += 12
    put(
        page,
        LEFT,
        y,
        "Kapenguria School - KCSE, Grade B (Plain) | 2022-2025",
        8.0,
        fonts,
        "italic",
        MUTED,
    )
    y += 11
    put(
        page,
        LEFT,
        y,
        "Independent study: linear algebra for machine learning, text embeddings, applied deep learning.",
        7.8,
        fonts,
    )


def minimal_content(page, fonts, origins):
    paragraph(
        page,
        "Computer Science student at Tharaka University (expected 2030), focused on Python backend development, M-Pesa integrations, and practical web systems.",
        LEFT,
        origins["about"],
        9.2,
        12,
        WIDTH,
        fonts,
    )
    put(
        page,
        LEFT,
        origins["skills"],
        "Python | FastAPI | SQL | PostgreSQL | MySQL | JavaScript | REST | Daraja | pytest | Git/GitHub",
        8.8,
        fonts,
    )

    y = origins["projects"]
    y = minimal_project(
        page,
        y,
        "Tharaka Hostels + M-Pesa Checkout",
        "Hostel booking with server-calculated totals; separate M-Pesa checkout validates inputs and tracks status.",
        [("Hostel", URLS["hostel"]), ("Checkout", URLS["payments"])],
        fonts,
    )
    minimal_project(
        page,
        y,
        "Water Matters - Water Request Marketplace",
        "Water requests, per-litre pricing, provider acceptance, and delivery/payment updates.",
        [("Live project", URLS["water"])],
        fonts,
    )

    y = origins["extra"]
    y = project_block(
        page,
        y,
        "CrawPay - Multi-tenant M-Pesa Gateway (in development)",
        "FastAPI | SQLAlchemy | MySQL",
        "Tenant-scoped payment constraints and encrypted Daraja credentials with masking and key rotation.",
        [("GitHub source", URLS["crawpay"])],
        fonts,
        8.1,
    )
    y = project_block(
        page,
        y,
        "Daraja Webhook Lab - Local tool",
        "FastAPI | SQLite | pytest",
        "Synthetic callback capture and inspection with guarded loopback replay.",
        [("GitHub source", URLS["webhook"])],
        fonts,
        8.1,
    )
    put(
        page,
        LEFT,
        y,
        "Tharaka University - B.Sc. Computer Science, expected 2030 | Kapenguria School - KCSE, Grade B (Plain), 2022-2025",
        8.0,
        fonts,
    )
    y += 11
    put(page, LEFT, y, "CS50x and CS50P - Harvard University / edX, 2026", 8.0, fonts)
    y += 11
    linked_segments(
        page,
        LEFT + 12,
        y,
        [("CS50x verification", URLS["cs50x"]), ("CS50P verification", URLS["cs50p"])],
        7.5,
        fonts,
        ORANGE,
        "  |  ",
    )
    y += 11
    put(
        page,
        LEFT,
        y,
        "Rugby: regional-level player; county-level trophy at Kapenguria School.",
        7.8,
        fonts,
        color=MUTED,
    )


def build(source, variant, target, header_title, regions, old_heading, new_heading, content):
    doc = pymupdf.open(SOURCE_DIR / source)
    if len(doc) != 1:
        raise ValueError(f"{source}: expected a one-page source")
    page = doc[0]
    lines = get_lines(page)
    fonts = extract_fonts(doc, page, variant)
    name = find_line(lines, "[YOUR FULL NAME]")
    title = next(line for line in lines if 65 <= line["bbox"].y0 <= 76)
    contact = next(line for line in lines if 80 <= line["bbox"].y0 <= 94)
    header_baselines = (baseline(name), baseline(title), baseline(contact))
    origins = {
        key: baseline(find_line(lines, needle))
        for key, needle in regions.items()
        if isinstance(needle, str)
    }
    if old_heading:
        origins["heading"] = baseline(find_line(lines, old_heading))

    for line in lines:
        if any(low <= line["bbox"].y0 <= high for low, high in regions["_ranges"]):
            page.add_redact_annot(
                line["bbox"] + (-0.65, -0.8, 0.65, 0.8),
                fill=(1, 1, 1),
                cross_out=False,
            )
    if old_heading:
        page.add_redact_annot(
            find_line(lines, old_heading)["bbox"] + (-0.65, -0.8, 0.65, 0.8),
            fill=(1, 1, 1),
            cross_out=False,
        )
    page.apply_redactions(images=0, graphics=0)

    put(page, LEFT, header_baselines[0], "EMMANUEL JUMA ODERO", 18, fonts, "bold", NAVY)
    put(page, LEFT, header_baselines[1], header_title, 10, fonts, "bold", ORANGE)
    linked_segments(
        page,
        LEFT,
        header_baselines[2],
        [
            ("Nairobi, Kenya", None),
            ("+254 725 951 925", URLS["phone"]),
            ("yamacrawardent@gmail.com", URLS["email"]),
        ],
        8.3,
        fonts,
    )
    row_two_y = {
        "general": min(104, header_baselines[2] + 12.2),
        "technical": 99,
        "minimal": 103,
    }[variant]
    row_two_size = 7.3 if variant == "technical" else 7.6 if variant == "minimal" else 8.0
    linked_segments(
        page,
        LEFT,
        row_two_y,
        [
            ("techyamacraw.co.ke", URLS["domain"]),
            ("linkedin.com/in/yamacraw-ardent-a966b6414", URLS["linkedin"]),
            ("github.com/Emrys55-prog", URLS["github"]),
        ],
        row_two_size,
        fonts,
    )
    content(page, fonts, origins)
    if old_heading:
        put(page, LEFT, origins["heading"], new_heading, 10, fonts, "bold", NAVY)

    doc.set_metadata(
        {
            "author": "Emmanuel Juma Odero",
            "title": f"Emmanuel Juma Odero - {variant.title()} CV",
            "subject": "Computer Science student - Python backend development",
            "keywords": "FastAPI, Python, M-Pesa, Daraja, Tharaka University",
        }
    )
    output = WORK_DIR / target
    doc.subset_fonts()
    doc.save(output, garbage=4, deflate=True)
    doc.close()

    check = pymupdf.open(output)
    if len(check) != 1:
        raise ValueError(f"{variant}: output is not one page")
    page = check[0]
    text = page.get_text().replace("\xa0", " ").replace("\xad", "-")
    stale = (
        "[YOUR",
        "your.email@example.com",
        "yourusername",
        "yourdomain.co.ke",
        "WorldQuant",
        "Safaricom Developer Academy",
        "Kenyatta University",
        "Cloudflare",
        "Cloudfare",
    )
    leftovers = [value for value in stale if value.casefold() in text.casefold()]
    if leftovers:
        raise ValueError(f"{variant}: stale template content remains: {leftovers}")
    for required in (
        "EMMANUEL JUMA ODERO",
        "+254 725 951 925",
        "techyamacraw.co.ke",
        "linkedin.com/in/yamacraw-ardent-a966b6414",
        "Tharaka Hostels",
        "M-Pesa Checkout",
        "Water Matters",
        "Tharaka University",
        "2030",
    ):
        if required.casefold() not in text.casefold():
            raise ValueError(f"{variant}: missing {required}")
    actual_links = {link.get("uri") for link in page.get_links() if link.get("uri")}
    missing = set(URLS.values()) - actual_links
    if missing:
        raise ValueError(f"{variant}: missing hyperlinks {sorted(missing)}")
    preview = WORK_DIR / f"{variant}-preview.png"
    page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False).save(preview)
    print(
        f"{target}: {output.stat().st_size} bytes, "
        f"{len(actual_links)} clickable links, validated, preview {preview}"
    )
    check.close()


CONFIGS = [
    (
        "Student-Developer-CV-General-Clean.pdf",
        "general",
        "emmanuel-cv-general.pdf",
        "Computer Science Student | Python Backend & M-Pesa Integrations",
        {
            "_ranges": [(0, 110), (140, 200), (228, 300), (328, 410), (430, 610), (636, 790)],
            "summary": "Computer Science student focused",
            "education": "Bachelor of Science in Computer Science",
            "skills": "Languages:",
            "projects": "CrawPay",
            "extra": "Freelance Software & Payment Solutions Developer",
        },
        "EXPERIENCE & RESEARCH",
        "ADDITIONAL PROJECTS & CREDENTIALS",
        general_content,
    ),
    (
        "Student-Developer-CV-Technical.pdf",
        "technical",
        "emmanuel-cv-technical.pdf",
        "Computer Science Student | Python Backend & Payments",
        {
            "_ranges": [(0, 110), (130, 170), (200, 292), (320, 525), (550, 612), (638, 670)],
            "profile": "Backend-focused Computer Science student",
            "stack": "Backend & Scripting:",
            "projects": "Multi-Tenant M-Pesa Daraja Payment Platform",
            "extra": "Quantitative Research (WorldQuant BRAIN)",
            "education": "B.Sc. in Computer Science",
        },
        "RESEARCH & EXPLORATION",
        "ADDITIONAL PROJECTS & CERTIFICATIONS",
        technical_content,
    ),
    (
        "Student-Developer-CV-Minimal.pdf",
        "minimal",
        "emmanuel-cv-minimal.pdf",
        "Computer Science Student | Python Backend",
        {
            "_ranges": [(0, 110), (135, 170), (195, 212), (240, 305), (333, 410)],
            "about": "Computer Science student building production",
            "skills": "Daraja API",
            "projects": "CrawPay (M-Pesa Gateway)",
            "extra": "Independent Backend Developer",
        },
        "EXPERIENCE & EDUCATION",
        "ADDITIONAL PROJECTS & EDUCATION",
        minimal_content,
    ),
]

for config in CONFIGS:
    build(*config)
