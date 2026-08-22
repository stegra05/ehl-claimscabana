"""Decrypt a case zip and load its files into a Case."""

import subprocess
from pathlib import Path

import pymupdf

from c2f.models import Case

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def decrypt(zip_path: Path, password: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["7z", "x", "-y", f"-p{password}", f"-o{out_dir}", str(zip_path)],
        check=True,
        capture_output=True,
    )
    return out_dir


def load(case_dir: Path, case_id: str | None = None) -> Case:
    """Read policy, description, invoice text, and render invoice pages plus photos to PNGs."""
    files = {p.name.lower(): p for p in case_dir.rglob("*") if p.is_file()}
    pdf = next(p for n, p in files.items() if n.endswith(".pdf"))
    doc = pymupdf.open(pdf)
    text = "\n\n".join(page.get_text() for page in doc)
    renders = case_dir / "_pages"
    renders.mkdir(exist_ok=True)
    images = []
    for i, page in enumerate(doc):
        out = renders / f"page{i + 1}.png"
        page.get_pixmap(dpi=110).save(out)
        images.append(str(out))
    images += [str(p) for n, p in sorted(files.items()) if Path(n).suffix in IMAGE_SUFFIXES]
    return Case(
        case_id=case_id or case_dir.name,
        policy=_read(files, "policy"),
        description=_read(files, "description"),
        invoice_text=text,
        invoice_pdf=str(pdf),
        image_paths=images,
    )


def _read(files: dict[str, Path], stem: str) -> str:
    path = next(p for n, p in files.items() if n.startswith(stem) and n.endswith(".txt"))
    return path.read_text(errors="replace")
