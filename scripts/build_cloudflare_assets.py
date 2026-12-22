from pathlib import Path
from shutil import copy2, copytree, rmtree


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ROOT / "app" / "templates"
STATIC_DIR = ROOT / "app" / "static"
PUBLIC_DIR = ROOT / "cloudflare_public"
TEMPLATE_MODULE = ROOT / "app" / "cloudflare_templates.py"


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

    if PUBLIC_DIR.exists():
        rmtree(PUBLIC_DIR)
    (PUBLIC_DIR / "static").mkdir(parents=True)
    copytree(STATIC_DIR, PUBLIC_DIR / "static", dirs_exist_ok=True)
    for icon in (STATIC_DIR / "icons").iterdir():
        if icon.is_file():
            copy2(icon, PUBLIC_DIR / icon.name)


if __name__ == "__main__":
    main()
