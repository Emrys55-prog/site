from pathlib import Path
from shutil import copy2, copytree, ignore_patterns, rmtree


ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
TEMPLATE_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"
PUBLIC_DIR = ROOT / "cloudflare_public"
TEMPLATE_MODULE = APP_DIR / "cloudflare_templates.py"
WORKER_SOURCE_DIR = ROOT / "cloudflare_src"


def main() -> None:
    sources = {
        path.relative_to(TEMPLATE_DIR).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(TEMPLATE_DIR.rglob("*.html"))
    }
    entries = ",\n".join(f"    {name!r}: {source!r}" for name, source in sources.items())
    TEMPLATE_MODULE.write_text(
        "TEMPLATE_SOURCES = {\n" + entries + "\n}\n",
        encoding="utf-8",
    )

    if WORKER_SOURCE_DIR.exists():
        rmtree(WORKER_SOURCE_DIR)
    WORKER_SOURCE_DIR.mkdir()
    copy2(ROOT / "cloudflare_worker.py", WORKER_SOURCE_DIR / "cloudflare_worker.py")
    copytree(
        APP_DIR,
        WORKER_SOURCE_DIR / "app",
        ignore=ignore_patterns("__pycache__", "*.pyc"),
    )

    if PUBLIC_DIR.exists():
        rmtree(PUBLIC_DIR)
    (PUBLIC_DIR / "static").mkdir(parents=True)
    copytree(STATIC_DIR, PUBLIC_DIR / "static", dirs_exist_ok=True)
    for icon in (STATIC_DIR / "icons").iterdir():
        if icon.is_file():
            copy2(icon, PUBLIC_DIR / icon.name)


if __name__ == "__main__":
    main()
