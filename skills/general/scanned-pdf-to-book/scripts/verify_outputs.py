#!/usr/bin/env python3
"""Verify bookmarked PDF, Markdown, and EPUB 3 deliverables end-to-end."""

import argparse
import hashlib
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pymupdf


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify scanned-pdf-to-book outputs.")
    parser.add_argument("--orig-pdf", required=True, type=Path)
    parser.add_argument("--toc-pdf", required=True, type=Path)
    parser.add_argument("--toc", required=True, type=Path)
    parser.add_argument("--md", required=True, type=Path)
    parser.add_argument("--epub", required=True, type=Path)
    parser.add_argument("--orig-sha256", type=Path, default=None, help="Optional sha256sum file for original PDF")
    args = parser.parse_args()

    # 1. PDF checks
    if args.orig_sha256:
        expected_hash = args.orig_sha256.read_text(encoding="utf-8").split()[0]
        actual_hash = sha256_file(args.orig_pdf)
        assert actual_hash == expected_hash, f"Original PDF modified! {actual_hash} != {expected_hash}"

    orig_doc = pymupdf.open(args.orig_pdf)
    toc_doc = pymupdf.open(args.toc_pdf)
    toc_data = json.loads(args.toc.read_text(encoding="utf-8"))
    expected_toc = [[int(x["level"]), str(x["title"]), int(x["pdf_page"])] for x in toc_data["toc"]]
    actual_toc = toc_doc.get_toc()

    assert len(orig_doc) == len(toc_doc), f"Page count mismatch: {len(toc_doc)} != {len(orig_doc)}"
    assert actual_toc == expected_toc, f"PDF TOC mismatch ({len(actual_toc)} vs {len(expected_toc)})"
    print(f"[PDF OK] pages={len(toc_doc)}, size={args.toc_pdf.stat().st_size:,} bytes, toc_entries={len(actual_toc)}")
    orig_doc.close()
    toc_doc.close()

    # 2. Markdown checks
    md_text = args.md.read_text(encoding="utf-8")
    md_lines = md_text.splitlines()
    cjk_chars = len(re.findall(r"[\u4e00-\u9fff]", md_text))
    img_refs = re.findall(r"!\[[^\]]*\]\((images/[^)]+)\)", md_text)
    missing_md_imgs = [r for r in img_refs if not (args.md.parent / r).exists()]
    disk_imgs = list((args.md.parent / "images").iterdir()) if (args.md.parent / "images").exists() else []
    md_heading_texts = {re.sub(r"^#+\s*", "", line.strip()) for line in md_lines if line.startswith("#")}
    expected_headings = [item["title"] for item in toc_data["toc"] if item.get("book_page") is not None]
    missing_headings = [t for t in expected_headings if t not in md_heading_texts]

    assert not missing_md_imgs, f"Missing MD images: {missing_md_imgs[:5]}"
    assert not missing_headings, f"Missing TOC headings in MD: {missing_headings[:10]}"
    assert len(set(img_refs)) == len(disk_imgs), (
        f"Unused or mismatched images in MD images/: refs={len(set(img_refs))} vs disk={len(disk_imgs)}"
    )
    print(
        f"[MD OK] lines={len(md_lines)}, bytes={args.md.stat().st_size:,}, "
        f"cjk_chars={cjk_chars:,}, imgs={len(img_refs)}, headings_matched={len(expected_headings)}/{len(expected_headings)}"
    )

    # 3. EPUB checks
    with zipfile.ZipFile(args.epub) as zf:
        names = set(zf.namelist())
        xml_files = [n for n in sorted(names) if n.endswith((".xhtml", ".opf", ".ncx", ".html"))]
        xml_errors = []
        missing_imgs = []
        dollar_leaks = []
        backslash_leaks = []

        for fn in xml_files:
            raw = zf.read(fn)
            try:
                root = ET.fromstring(raw)
            except Exception as exc:
                xml_errors.append((fn, str(exc)))
                continue
            if fn.endswith(".xhtml"):
                base_dir = Path(fn).parent
                for elem in root.iter():
                    tag = elem.tag.split("}")[-1]
                    if tag == "img":
                        src = elem.attrib.get("src", "")
                        parts = []
                        for part in (base_dir / src).as_posix().split("/"):
                            if part in ("", "."):
                                continue
                            if part == "..":
                                parts.pop()
                            else:
                                parts.append(part)
                        norm_src = "/".join(parts)
                        if norm_src not in names:
                            missing_imgs.append((fn, src))
                    if tag not in ("script", "style"):
                        for txt in (elem.text, elem.tail):
                            if txt:
                                if "$" in txt and not re.search(r"\$\d|\d\$|US\$", txt):
                                    dollar_leaks.append((fn, txt.strip()[:80]))
                                if "\\" in txt:
                                    backslash_leaks.append((fn, txt.strip()[:80]))

        assert not xml_errors, f"EPUB XML errors: {xml_errors}"
        assert not missing_imgs, f"Missing EPUB images: {missing_imgs[:5]}"
        assert not dollar_leaks, f"Unconverted $ math in EPUB: {dollar_leaks[:5]}"
        assert not backslash_leaks, f"Escaped backslash leaks in EPUB: {backslash_leaks[:5]}"
        print(
            f"[EPUB OK] bytes={args.epub.stat().st_size:,}, zip_entries={len(names)}, "
            f"xml_files={len(xml_files)}, xml_errors=0, missing_imgs=0, math_leaks=0"
        )


if __name__ == "__main__":
    main()
