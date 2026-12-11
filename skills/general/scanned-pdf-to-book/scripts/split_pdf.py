#!/usr/bin/env python3
"""Losslessly split a large PDF into page-bounded chunks and write manifest.json."""

import argparse
import json
from pathlib import Path

import pymupdf


def compute_ranges(
    total_pages: int, chunk_size: int, boundaries: list[int] | None = None
) -> list[tuple[int, int]]:
    if boundaries:
        starts = sorted({1, *(p for p in boundaries if 1 <= p <= total_pages)})
        ranges: list[tuple[int, int]] = []
        idx = 0
        while idx < len(starts):
            s = starts[idx]
            # Extend across subsequent boundaries while staying <= chunk_size
            e = s - 1
            j = idx
            while j < len(starts):
                next_end = (starts[j + 1] - 1) if (j + 1 < len(starts)) else total_pages
                if next_end - s + 1 <= chunk_size:
                    e = next_end
                    j += 1
                else:
                    break
            if e < s:
                # Single section exceeds chunk_size; slice greedily by chunk_size
                next_stop = (starts[idx + 1] - 1) if (idx + 1 < len(starts)) else total_pages
                cur = s
                while cur <= next_stop:
                    end_p = min(cur + chunk_size - 1, next_stop)
                    ranges.append((cur, end_p))
                    cur = end_p + 1
                idx += 1
            else:
                ranges.append((s, e))
                idx = j
        return ranges

    ranges = []
    cur = 1
    while cur <= total_pages:
        end_p = min(cur + chunk_size - 1, total_pages)
        ranges.append((cur, end_p))
        cur = end_p + 1
    return ranges


def main() -> None:
    parser = argparse.ArgumentParser(description="Split a PDF losslessly into chunks.")
    parser.add_argument("--input", required=True, type=Path, help="Source PDF file")
    parser.add_argument("--output-dir", required=True, type=Path, help="Directory for chunk PDFs")
    parser.add_argument("--chunk-size", type=int, default=60, help="Max pages per chunk (default: 60)")
    parser.add_argument(
        "--boundaries",
        type=Path,
        default=None,
        help="Optional JSON file containing a list of 1-based preferred split start pages",
    )
    args = parser.parse_args()

    boundaries = None
    if args.boundaries:
        raw = json.loads(args.boundaries.read_text(encoding="utf-8"))
        boundaries = [int(x) for x in raw]

    args.output_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(args.input)
    total = len(doc)
    ranges = compute_ranges(total, args.chunk_size, boundaries)

    manifest = []
    for idx, (s, e) in enumerate(ranges, start=1):
        cid = f"c{idx:02d}"
        fname = f"{cid}_p{s:03d}-{e:03d}.pdf"
        out_path = args.output_dir / fname
        sub = pymupdf.open()
        sub.insert_pdf(doc, from_page=s - 1, to_page=e - 1)
        sub.save(out_path)
        sub.close()
        manifest.append(
            {
                "chunk_id": cid,
                "filename": fname,
                "start_pdf_page": s,
                "end_pdf_page": e,
                "pages": e - s + 1,
            }
        )
        print(f"{fname}: {e - s + 1} pages ({out_path.stat().st_size:,} bytes)")

    doc.close()
    manifest_path = args.output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {manifest_path} ({len(manifest)} chunks, {total} total pages)")


if __name__ == "__main__":
    main()
