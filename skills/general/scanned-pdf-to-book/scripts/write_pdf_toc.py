#!/usr/bin/env python3
"""Write verified multi-level bookmarks and metadata losslessly into a copy of a PDF."""

import argparse
import json
import shutil
from pathlib import Path

import pymupdf


def main() -> None:
    parser = argparse.ArgumentParser(description="Write multi-level TOC bookmarks losslessly to PDF.")
    parser.add_argument("--input", required=True, type=Path, help="Original source PDF")
    parser.add_argument("--toc", required=True, type=Path, help="Canonical toc.json path")
    parser.add_argument("--output", required=True, type=Path, help="Output bookmarked PDF path")
    args = parser.parse_args()

    if args.input.resolve() == args.output.resolve():
        raise ValueError("Output path must not overwrite the original source PDF.")

    data = json.loads(args.toc.read_text(encoding="utf-8"))
    meta = data.get("metadata", {})
    toc_items = data["toc"]
    toc_list = [[int(item["level"]), str(item["title"]), int(item["pdf_page"])] for item in toc_items]

    prev_level = 0
    prev_page = 0
    for lvl, title, page in toc_list:
        assert 1 <= lvl <= prev_level + 1, f"Invalid level jump: {[lvl, title, page]}"
        assert prev_page <= page, f"Non-monotonic page: {[lvl, title, page]}"
        prev_level = lvl
        prev_page = page

    args.output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(args.input, args.output)

    doc = pymupdf.open(args.output)
    page_count = len(doc)
    for lvl, title, page in toc_list:
        assert 1 <= page <= page_count, f"Page out of range (1..{page_count}): {[lvl, title, page]}"

    doc.set_toc(toc_list)
    existing_meta = dict(doc.metadata or {})
    if meta.get("title"):
        existing_meta["title"] = meta["title"]
    if meta.get("author"):
        existing_meta["author"] = meta["author"]
    subject_parts = [p for p in (meta.get("publisher"), meta.get("edition")) if p]
    if meta.get("isbn"):
        subject_parts.append(f"ISBN {meta['isbn']}")
    if subject_parts:
        existing_meta["subject"] = " | ".join(subject_parts)
    doc.set_metadata(existing_meta)

    try:
        doc.saveIncr()
        save_mode = "incremental (lossless)"
    except Exception as exc:
        print(f"saveIncr fallback ({exc}); saving without recompression...")
        tmp_out = args.output.with_suffix(".tmp.pdf")
        doc.save(tmp_out, garbage=0, deflate=False)
        doc.close()
        tmp_out.replace(args.output)
        save_mode = "full save (garbage=0, deflate=False)"
    else:
        doc.close()

    check = pymupdf.open(args.output)
    written_toc = check.get_toc()
    assert len(check) == page_count, f"Page count mismatch: {len(check)} vs {page_count}"
    assert written_toc == toc_list, "Written TOC does not match input toc.json"
    level_counts = {
        lvl: sum(1 for item in written_toc if item[0] == lvl)
        for lvl in sorted({item[0] for item in written_toc})
    }
    print(f"Saved {args.output} via {save_mode}")
    print(f"Pages: {len(check)}, Output size: {args.output.stat().st_size:,} bytes (Original: {args.input.stat().st_size:,} bytes)")
    print(f"TOC entries: {len(written_toc)}, Level distribution: {level_counts}")
    check.close()


if __name__ == "__main__":
    main()
