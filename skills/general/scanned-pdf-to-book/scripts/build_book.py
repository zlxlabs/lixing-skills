#!/usr/bin/env python3
"""Assemble normalized Markdown and EPUB 3 from MinerU structured_content.json outputs."""

import argparse
import html
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import markdown as md_lib
import pymupdf
from bs4 import BeautifulSoup
from ebooklib import epub
from PIL import Image


SENTENCE_END_CHARS = set("。！？：；…”’）》】.!?")

LATEX_SYMBOLS = {
    "\\%": "%",
    "\\&": "&",
    "\\$": "$",
    "\\_": "_",
    "\\Alpha": "Α",
    "\\Beta": "Β",
    "\\Gamma": "Γ",
    "\\Delta": "Δ",
    "\\Theta": "Θ",
    "\\Lambda": "Λ",
    "\\Sigma": "Σ",
    "\\Phi": "Φ",
    "\\Psi": "Ψ",
    "\\Omega": "Ω",
    "\\alpha": "α",
    "\\beta": "β",
    "\\gamma": "γ",
    "\\delta": "δ",
    "\\epsilon": "ϵ",
    "\\varepsilon": "ε",
    "\\zeta": "ζ",
    "\\eta": "η",
    "\\theta": "θ",
    "\\kappa": "κ",
    "\\lambda": "λ",
    "\\mu": "μ",
    "\\nu": "ν",
    "\\xi": "ξ",
    "\\pi": "π",
    "\\rho": "ρ",
    "\\sigma": "σ",
    "\\tau": "τ",
    "\\phi": "φ",
    "\\varphi": "φ",
    "\\chi": "χ",
    "\\psi": "ψ",
    "\\omega": "ω",
    "\\cdots": "⋯",
    "\\ldots": "…",
    "\\dots": "…",
    "\\cdot": "·",
    "\\times": "×",
    "\\div": "÷",
    "\\pm": "±",
    "\\mp": "∓",
    "\\leq": "≤",
    "\\le": "≤",
    "\\geq": "≥",
    "\\ge": "≥",
    "\\neq": "≠",
    "\\ne": "≠",
    "\\approx": "≈",
    "\\sim": "~",
    "\\infty": "∞",
    "\\partial": "∂",
    "\\nabla": "∇",
    "\\sum": "∑",
    "\\prod": "∏",
    "\\int": "∫",
    "\\rightarrow": "→",
    "\\to": "→",
    "\\leftarrow": "←",
    "\\leftrightarrow": "↔",
    "\\Rightarrow": "⇒",
    "\\in": "∈",
    "\\notin": "∉",
    "\\subset": "⊂",
    "\\forall": "∀",
    "\\exists": "∃",
}

DEFAULT_BACK_MATTER = ("参考文献", "后记", "附录", "致谢", "索引", "References", "Appendix", "Index")
FRONT_LABEL_HINTS = ("封面", "封底", "书名", "版权", "作者简介", "献辞", "目录", "Cover", "Title", "Copyright", "Contents")


@dataclass
class DocItem:
    kind: str  # heading, text, lead, equation, figure, table, footnote, ref
    text: str = ""
    level: int = 0
    anchor: str = ""
    img_name: str = ""
    captions: list[str] = field(default_factory=list)
    footnotes: list[str] = field(default_factory=list)
    pdf_page: int = 0


@dataclass
class DocSection:
    uid: str
    title: str
    kind: str  # front, part, chapter, back
    level: int
    href: str
    pdf_page: int
    items: list[DocItem] = field(default_factory=list)
    sub_links: list[tuple[str, str]] = field(default_factory=list)


def clean_ws(s: str) -> str:
    return " ".join((s or "").split()).strip()


def join_cjk_text(left: str, right: str) -> str:
    if not left:
        return right
    if not right:
        return left
    last_ch = left[-1]
    first_ch = right[0]
    if ord(last_ch) > 127 or ord(first_ch) > 127:
        return left + right
    if last_ch in "(-/" or first_ch in "),.;:!?%":
        return left + right
    return left + " " + right


def is_continuation_candidate(prev_text: str, next_text: str) -> bool:
    if not prev_text or not next_text:
        return False
    p = prev_text.rstrip()
    n = next_text.lstrip()
    if not p or not n:
        return False
    if p[-1] in SENTENCE_END_CHARS:
        return False
    if re.match(r"^([\(（][0-9一二三四五六七八九十]+[\)）]|[①②③④⑤⑥⑦⑧⑨⑩]|[0-9]+[\.．、]|注[:：]|资料来源[:：])", n):
        return False
    return True


def _extract_braced(expr: str, pos: int) -> tuple[str, int]:
    if pos >= len(expr):
        return "", pos
    if expr[pos] != "{":
        return expr[pos], pos + 1
    depth = 0
    start = pos + 1
    i = pos
    while i < len(expr):
        if expr[i] == "{":
            depth += 1
        elif expr[i] == "}":
            depth -= 1
            if depth == 0:
                return expr[start:i], i + 1
        i += 1
    return expr[start:], len(expr)


def latex_inline_to_html(expr: str) -> str:
    """Convert inline LaTeX math to clean EPUB XHTML."""
    s = expr.strip()

    while "\\frac" in s:
        idx = s.find("\\frac")
        num, p1 = _extract_braced(s, idx + 5)
        den, p2 = _extract_braced(s, p1)
        rep = f"({latex_inline_to_html(num)}) / ({latex_inline_to_html(den)})"
        s = s[:idx] + rep + s[p2:]

    for wrapper in ("\\mathrm", "\\text", "\\textbf", "\\mathbf", "\\mathit"):
        while wrapper in s:
            idx = s.find(wrapper)
            arg, p1 = _extract_braced(s, idx + len(wrapper))
            s = s[:idx] + arg + s[p1:]

    for accent_cmd, comb in (("\\dot", "\u0307"), ("\\bar", "\u0304"), ("\\hat", "\u0302"), ("\\tilde", "\u0303")):
        while accent_cmd in s:
            idx = s.find(accent_cmd)
            arg, p1 = _extract_braced(s, idx + len(accent_cmd))
            arg_clean = arg.strip()
            rep = (arg_clean[0] + comb + arg_clean[1:]) if arg_clean else ""
            s = s[:idx] + rep + s[p1:]

    s = s.replace("\\ ", " ")
    for k in sorted(LATEX_SYMBOLS, key=len, reverse=True):
        s = s.replace(k, LATEX_SYMBOLS[k])

    out: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch in ("_", "^") and i + 1 < len(s):
            tag = "sub" if ch == "_" else "sup"
            arg, nxt = _extract_braced(s, i + 1)
            inner = latex_inline_to_html(arg.strip())
            out.append(f"<{tag}>{inner}</{tag}>")
            i = nxt
        elif ch in ("{", "}"):
            i += 1
        else:
            out.append(html.escape(ch))
            i += 1
    res = "".join(out)
    return re.sub(r"\s+", " ", res).strip()


def unescape_md_plain(text: str) -> str:
    return (
        text.replace("\\~", "~")
        .replace("\\_", "_")
        .replace("\\*", "*")
        .replace("\\&", "&")
    )


def text_with_inline_math_to_html(text: str) -> str:
    parts: list[str] = []
    pos = 0
    for m in re.finditer(r"\$([^$]+)\$", text):
        if m.start() > pos:
            parts.append(html.escape(unescape_md_plain(text[pos : m.start()])))
        inner = m.group(1)
        m_fn = re.fullmatch(r"\^\{?([①②③④⑤⑥⑦⑧⑨⑩]+)\}?", inner.strip())
        if m_fn:
            parts.append(f'<sup class="fn-ref">{html.escape(m_fn.group(1))}</sup>')
        else:
            parts.append(f'<span class="math">{latex_inline_to_html(inner)}</span>')
        pos = m.end()
    if pos < len(text):
        parts.append(html.escape(unescape_md_plain(text[pos:])))
    return "".join(parts)


def load_pages(manifest: list[dict[str, Any]], mineru_dir: Path) -> dict[int, dict[str, Any]]:
    pages_by_num: dict[int, dict[str, Any]] = {}
    for m in manifest:
        cid = m["chunk_id"]
        start_p = int(m["start_pdf_page"])
        chunk_dir = mineru_dir / cid
        sc = json.loads((chunk_dir / "structured_content.json").read_text(encoding="utf-8"))
        for p in sc["pages"]:
            pdf_p = start_p + int(p["page_idx"])
            blocks = p["blocks"]
            for b in blocks:
                bt = b.get("type")
                src_rel = b.get("image_source")
                if src_rel and bt in ("chart", "image", "equation"):
                    src_file = chunk_dir / src_rel
                    if src_file.exists():
                        b["_dest_img"] = f"{cid}_{Path(src_rel).name}"
                        b["_src_img_path"] = str(src_file)
            pages_by_num[pdf_p] = {"chunk_id": cid, "blocks": blocks}
    return pages_by_num


def extract_cover_image(src_pdf: Path, cover_page: int, out_path: Path) -> None:
    doc = pymupdf.open(src_pdf)
    pix = doc[cover_page - 1].get_pixmap(dpi=200)
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    target_h = 1200
    target_w = int(img.width * (target_h / img.height))
    img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    img.save(out_path, format="JPEG", quality=88, optimize=True)
    doc.close()


def infer_structure(
    toc_data: dict[str, Any], total_pages: int
) -> tuple[dict[int, str], dict[int, str], dict[int, str], dict[tuple[int, str], str], int, int, set[int]]:
    toc = toc_data["toc"]
    layout = toc_data.get("layout", {})
    back_titles = tuple(layout.get("back_matter_titles", DEFAULT_BACK_MATTER))

    def is_back_matter(title: str) -> bool:
        return any(title.startswith(bt) or title == bt for bt in back_titles)

    def is_front_label(title: str) -> bool:
        return any(title.startswith(ft) for ft in FRONT_LABEL_HINTS)

    # Determine whether TOC uses 3 levels (Part -> Chapter -> Section) or 2 levels (Chapter -> Section)
    has_l3 = any(int(item["level"]) == 3 for item in toc)
    part_by_page: dict[int, str] = {}
    chap_by_page: dict[int, str] = {}
    back_by_page: dict[int, str] = {}
    sec_by_page_key: dict[tuple[int, str], str] = {}

    for item in toc:
        lvl = int(item["level"])
        pp = int(item["pdf_page"])
        title = item["title"]
        bp = item.get("book_page")

        if bp is None and is_front_label(title):
            continue
        if is_back_matter(title) and lvl == 1:
            back_by_page[pp] = title
            continue

        if has_l3:
            if lvl == 1:
                part_by_page[pp] = title
            elif lvl == 2:
                chap_by_page[pp] = title
            elif lvl == 3:
                m = re.match(r"^(第[一二三四五六七八九十百]+节|Section\s+\d+|\d+\.\d+)\s*", title, re.I)
                key = m.group(1) if m else title[:12]
                sec_by_page_key[(pp, key)] = title
        else:
            if lvl == 1:
                chap_by_page[pp] = title
            elif lvl == 2:
                m = re.match(r"^(第[一二三四五六七八九十百]+节|Section\s+\d+|\d+\.\d+)\s*", title, re.I)
                key = m.group(1) if m else title[:12]
                sec_by_page_key[(pp, key)] = title

    body_candidates = sorted([*part_by_page, *chap_by_page, *back_by_page])
    default_body_start = body_candidates[0] if body_candidates else 1
    body_start = int(layout.get("body_start_page", default_body_start))
    body_end = int(layout.get("body_end_page", total_pages))

    if "skip_pages" in layout:
        skip_pages = {int(p) for p in layout["skip_pages"]}
    else:
        skip_pages = set(range(1, body_start))

    return part_by_page, chap_by_page, back_by_page, sec_by_page_key, body_start, body_end, skip_pages


def build_front_section(
    toc_data: dict[str, Any], pages_by_num: dict[int, dict[str, Any]], md_img_dir: Path
) -> DocSection:
    meta = toc_data.get("metadata", {})
    layout = toc_data.get("layout", {})
    front = DocSection(
        uid="front",
        title="版权与作者简介",
        kind="front",
        level=1,
        href="front.xhtml",
        pdf_page=1,
    )
    main_title = meta.get("short_title") or meta.get("title", "电子书")
    front.items.append(DocItem(kind="heading", level=1, text=main_title))
    if meta.get("subtitle"):
        front.items.append(DocItem(kind="lead", text=meta["subtitle"]))
    if meta.get("english_title"):
        front.items.append(DocItem(kind="lead", text=meta["english_title"]))
    if meta.get("author"):
        front.items.append(DocItem(kind="lead", text=f"{meta['author']} 著"))

    blurb_pages = [int(p) for p in layout.get("blurb_pages", [])]
    if blurb_pages:
        front.items.append(DocItem(kind="heading", level=3, text="内容提要", anchor="front-blurb"))
        for bp in blurb_pages:
            if bp in pages_by_num:
                for b in pages_by_num[bp]["blocks"]:
                    if b.get("type") == "text":
                        txt = clean_ws(b.get("content", ""))
                        if txt:
                            front.items.append(DocItem(kind="text", text=txt, pdf_page=bp))

    cip_lines = []
    if meta.get("title"):
        cip_lines.append(f"书名：{meta['title']}")
    if meta.get("series"):
        cip_lines.append(f"丛书名：{meta['series']}")
    if meta.get("author"):
        cip_lines.append(f"作者：{meta['author']}")
    if meta.get("publisher"):
        cip_lines.append(f"出版发行：{meta['publisher']}")
    if meta.get("edition"):
        cip_lines.append(f"版次印次：{meta['edition']}")
    if meta.get("isbn"):
        cip_lines.append(f"标准书号：ISBN {meta['isbn']}")
    if meta.get("word_count"):
        cip_lines.append(f"字数：{meta['word_count']}")
    if cip_lines:
        front.items.append(DocItem(kind="heading", level=3, text="版权信息", anchor="front-cip"))
        for line in cip_lines:
            front.items.append(DocItem(kind="text", text=line, pdf_page=1))

    author_pages = [int(p) for p in layout.get("author_bio_pages", [])]
    if author_pages:
        front.items.append(DocItem(kind="heading", level=3, text="作者简介", anchor="front-author"))
        first_img_added = False
        for ap in author_pages:
            if ap not in pages_by_num:
                continue
            for b in pages_by_num[ap]["blocks"]:
                if b.get("type") == "image" and not first_img_added and b.get("_dest_img") and b.get("_src_img_path"):
                    shutil.copy2(b["_src_img_path"], md_img_dir / b["_dest_img"])
                    cap = f"作者：{meta['author']}" if meta.get("author") else "作者像"
                    front.items.append(DocItem(kind="figure", img_name=b["_dest_img"], captions=[cap], pdf_page=ap))
                    first_img_added = True
                elif b.get("type") == "text":
                    txt = clean_ws(b.get("content", ""))
                    if txt:
                        front.items.append(DocItem(kind="text", text=txt, pdf_page=ap))

    dedication_pages = [int(p) for p in layout.get("dedication_pages", [])]
    if dedication_pages:
        front.items.append(DocItem(kind="heading", level=3, text="献辞", anchor="front-dedication"))
        for dp in dedication_pages:
            if dp in pages_by_num:
                for b in pages_by_num[dp]["blocks"]:
                    if b.get("type") == "text":
                        txt = clean_ws(b.get("content", ""))
                        if txt:
                            front.items.append(DocItem(kind="lead", text=txt, pdf_page=dp))
    return front


def build_sections(
    toc_data: dict[str, Any],
    pages_by_num: dict[int, dict[str, Any]],
    md_img_dir: Path,
    epub_img_dir: Path,
) -> list[DocSection]:
    total_pages = max(pages_by_num)
    part_by_page, chap_by_page, back_by_page, sec_by_page_key, body_start, body_end, skip_pages = infer_structure(
        toc_data, total_pages
    )

    sections: list[DocSection] = []
    front = build_front_section(toc_data, pages_by_num, md_img_dir)
    sections.append(front)

    current_sec: DocSection = front
    part_idx = 0
    chap_idx = 0
    back_idx = 0
    sec_counter = 0

    for pdf_p in range(body_start, body_end + 1):
        if pdf_p in skip_pages or pdf_p not in pages_by_num:
            continue

        blocks = pages_by_num[pdf_p]["blocks"]

        # Part divider page
        if pdf_p in part_by_page:
            part_idx += 1
            ptitle = part_by_page[pdf_p]
            psec = DocSection(
                uid=f"part{part_idx}",
                title=ptitle,
                kind="part",
                level=1,
                href=f"part{part_idx}.xhtml",
                pdf_page=pdf_p,
            )
            psec.items.append(DocItem(kind="heading", level=1, text=ptitle, pdf_page=pdf_p))
            sections.append(psec)
            current_sec = psec
            continue

        is_back_start = pdf_p in back_by_page
        if is_back_start:
            back_idx += 1
            btitle = back_by_page[pdf_p]
            bsec = DocSection(
                uid=f"back{back_idx}",
                title=btitle,
                kind="back",
                level=1,
                href=f"back{back_idx}.xhtml",
                pdf_page=pdf_p,
            )
            bsec.items.append(DocItem(kind="heading", level=1, text=btitle, pdf_page=pdf_p))
            sections.append(bsec)
            current_sec = bsec

        is_chap_start = pdf_p in chap_by_page
        if is_chap_start:
            chap_idx += 1
            ctitle = chap_by_page[pdf_p]
            csec = DocSection(
                uid=f"ch{chap_idx:02d}",
                title=ctitle,
                kind="chapter",
                level=2 if part_by_page else 1,
                href=f"ch{chap_idx:02d}.xhtml",
                pdf_page=pdf_p,
            )
            csec.items.append(DocItem(kind="heading", level=2, text=ctitle, pdf_page=pdf_p))
            sections.append(csec)
            current_sec = csec

        page_footnotes: list[DocItem] = []

        for b in blocks:
            bt = b.get("type")
            if bt in ("header", "page_number", "footer", "index"):
                continue

            if bt == "page_footnote":
                txt = clean_ws(b.get("content", ""))
                if txt:
                    page_footnotes.append(DocItem(kind="footnote", text=txt, pdf_page=pdf_p))
                continue

            txt = clean_ws(b.get("content", ""))

            if is_chap_start and bt in ("doc_title", "paragraph_title", "text"):
                if re.match(r"^(第[一二三四五六七八九十百]+章|Chapter\s+\d+)(\s|$)", txt, re.I):
                    continue
                if bt == "doc_title" and not re.match(r"^(第[一二三四五六七八九十百]+节|Section\s+\d+)", txt, re.I):
                    continue

            if is_back_start and bt == "paragraph_title" and txt.replace(" ", "") == back_by_page[pdf_p]:
                continue

            if bt in ("doc_title", "paragraph_title"):
                m_sec = re.match(r"^(第[一二三四五六七八九十百]+节|Section\s+\d+|\d+\.\d+)\s*(.*)$", txt, re.I)
                if m_sec:
                    sec_counter += 1
                    sec_key = m_sec.group(1)
                    canon_title = sec_by_page_key.get((pdf_p, sec_key), txt)
                    anchor = f"sec-{sec_counter:03d}"
                    current_sec.items.append(
                        DocItem(kind="heading", level=3, text=canon_title, anchor=anchor, pdf_page=pdf_p)
                    )
                    current_sec.sub_links.append((anchor, canon_title))
                elif re.match(r"^[一二三四五六七八九十]+、", txt):
                    current_sec.items.append(DocItem(kind="heading", level=4, text=txt, pdf_page=pdf_p))
                elif re.match(r"^([\(（][一二三四五六七八九十0-9]+[\)）]|[0-9]+[\.．、])", txt):
                    current_sec.items.append(DocItem(kind="heading", level=5, text=txt, pdf_page=pdf_p))
                else:
                    current_sec.items.append(DocItem(kind="lead", text=txt, pdf_page=pdf_p))
                continue

            if bt == "text":
                if not txt:
                    continue
                if (
                    current_sec.items
                    and current_sec.items[-1].kind == "text"
                    and current_sec.items[-1].pdf_page < pdf_p
                    and is_continuation_candidate(current_sec.items[-1].text, txt)
                ):
                    current_sec.items[-1].text = join_cjk_text(current_sec.items[-1].text, txt)
                    current_sec.items[-1].pdf_page = pdf_p
                else:
                    current_sec.items.append(DocItem(kind="text", text=txt, pdf_page=pdf_p))
                continue

            if bt == "equation":
                latex_raw = (b.get("content") or "").strip()
                img_name = b.get("_dest_img", "")
                if img_name and b.get("_src_img_path"):
                    shutil.copy2(b["_src_img_path"], epub_img_dir / img_name)
                if latex_raw or img_name:
                    current_sec.items.append(
                        DocItem(kind="equation", text=latex_raw, img_name=img_name, pdf_page=pdf_p)
                    )
                continue

            if bt in ("chart", "image"):
                img_name = b.get("_dest_img", "")
                caps = [clean_ws(c.get("content", "")) for c in (b.get("captions") or []) if clean_ws(c.get("content", ""))]
                fns = [clean_ws(f.get("content", "")) for f in (b.get("footnotes") or []) if clean_ws(f.get("content", ""))]
                if img_name:
                    if b.get("_src_img_path"):
                        shutil.copy2(b["_src_img_path"], md_img_dir / img_name)
                    current_sec.items.append(
                        DocItem(kind="figure", img_name=img_name, captions=caps, footnotes=fns, pdf_page=pdf_p)
                    )
                continue

            if bt == "table":
                raw_table = (b.get("content") or "").strip()
                caps = [clean_ws(c.get("content", "")) for c in (b.get("captions") or []) if clean_ws(c.get("content", ""))]
                fns = [clean_ws(f.get("content", "")) for f in (b.get("footnotes") or []) if clean_ws(f.get("content", ""))]
                if raw_table:
                    current_sec.items.append(
                        DocItem(kind="table", text=raw_table, captions=caps, footnotes=fns, pdf_page=pdf_p)
                    )
                continue

            if bt == "ref_text":
                if txt:
                    current_sec.items.append(DocItem(kind="ref", text=txt, pdf_page=pdf_p))
                continue

        if page_footnotes:
            current_sec.items.extend(page_footnotes)

    return sections


def render_markdown(sections: list[DocSection], md_out: Path) -> None:
    lines: list[str] = []
    for sec in sections:
        if lines:
            lines.append("")
        for item in sec.items:
            if item.kind == "heading":
                hashes = "#" * item.level
                lines.append(f"{hashes} {item.text}")
                lines.append("")
            elif item.kind == "lead":
                lines.append(f"**{item.text}**")
                lines.append("")
            elif item.kind == "text":
                lines.append(item.text)
                lines.append("")
            elif item.kind == "equation":
                lines.append("$$")
                lines.append(item.text)
                lines.append("$$")
                lines.append("")
            elif item.kind == "figure":
                alt = " ".join(item.captions) if item.captions else "插图"
                lines.append(f"![{alt}](images/{item.img_name})")
                lines.append("")
                if item.captions:
                    lines.append("*" + " ".join(item.captions) + "*")
                    lines.append("")
                for fn in item.footnotes:
                    lines.append(f"> {fn}")
                    lines.append("")
            elif item.kind == "table":
                if item.captions:
                    lines.append("**" + " ".join(item.captions) + "**")
                    lines.append("")
                lines.append(item.text)
                lines.append("")
                for fn in item.footnotes:
                    lines.append(f"> {fn}")
                    lines.append("")
            elif item.kind == "footnote":
                lines.append(f"> {item.text}")
                lines.append("")
            elif item.kind == "ref":
                lines.append(item.text)
                lines.append("")

    md_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def table_to_xhtml(raw_table: str) -> str:
    html_src = raw_table if "<table" in raw_table.lower() else md_lib.markdown(raw_table, extensions=["tables"])
    soup = BeautifulSoup(html_src, "html.parser")
    tbl = soup.find("table")
    if tbl is not None:
        for cell in tbl.find_all(["td", "th"]):
            raw_cell = cell.get_text()
            if "$" in raw_cell or "\\" in raw_cell:
                converted = text_with_inline_math_to_html(raw_cell)
                cell.clear()
                frag = BeautifulSoup(converted, "html.parser")
                for child in list(frag.contents):
                    cell.append(child)
        return str(tbl)
    return f"<pre>{html.escape(raw_table)}</pre>"


def render_section_xhtml(sec: DocSection) -> str:
    body: list[str] = []
    cls_map = {"front": "front-matter", "part": "part-page", "back": "references", "chapter": "chapter"}
    body.append(f'<div class="{cls_map.get(sec.kind, "chapter")}">')

    for item in sec.items:
        if item.kind == "heading":
            tag = f"h{min(max(item.level, 1), 6)}"
            id_attr = f' id="{item.anchor}"' if item.anchor else ""
            body.append(f"<{tag}{id_attr}>{text_with_inline_math_to_html(item.text)}</{tag}>")
        elif item.kind == "lead":
            body.append(f'<p class="lead">{text_with_inline_math_to_html(item.text)}</p>')
        elif item.kind == "text":
            cls = ' class="noindent"' if sec.kind == "front" else ""
            body.append(f"<p{cls}>{text_with_inline_math_to_html(item.text)}</p>")
        elif item.kind == "equation":
            alt = html.escape(item.text or "公式")
            if item.img_name:
                body.append(f'<figure class="equation"><img src="images/{item.img_name}" alt="{alt}"/></figure>')
            else:
                body.append(f'<p class="equation-text">{text_with_inline_math_to_html(item.text)}</p>')
        elif item.kind == "figure":
            cap_text = " ".join(item.captions)
            alt = html.escape(cap_text or "插图")
            body.append('<figure class="fig">')
            body.append(f'  <img src="images/{item.img_name}" alt="{alt}"/>')
            if cap_text:
                body.append(f"  <figcaption>{text_with_inline_math_to_html(cap_text)}</figcaption>")
            for fn in item.footnotes:
                body.append(f'  <p class="fig-note">{text_with_inline_math_to_html(fn)}</p>')
            body.append("</figure>")
        elif item.kind == "table":
            cap_text = " ".join(item.captions)
            body.append('<div class="table-wrap">')
            if cap_text:
                body.append(f'  <p class="table-caption">{text_with_inline_math_to_html(cap_text)}</p>')
            body.append("  " + table_to_xhtml(item.text))
            for fn in item.footnotes:
                body.append(f'  <p class="fig-note">{text_with_inline_math_to_html(fn)}</p>')
            body.append("</div>")
        elif item.kind == "footnote":
            body.append(f'<p class="footnote">{text_with_inline_math_to_html(item.text)}</p>')
        elif item.kind == "ref":
            body.append(f'<p class="ref-item">{text_with_inline_math_to_html(item.text)}</p>')

    body.append("</div>")
    return "\n".join(body)


EPUB_CSS = """\
@charset "utf-8";
body {
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Serif CJK SC", serif;
  line-height: 1.75;
  margin: 1.2em 1.4em;
  color: #1f2328;
  text-align: justify;
}
h1, h2, h3, h4, h5 {
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  line-height: 1.35;
  text-align: left;
  text-indent: 0;
  page-break-after: avoid;
}
h1 { font-size: 1.6em; margin: 1.4em 0 0.8em; text-align: center; }
h2 { font-size: 1.4em; margin: 1.2em 0 0.8em; border-bottom: 1px solid #d0d7de; padding-bottom: 0.3em; }
h3 { font-size: 1.18em; margin: 1.3em 0 0.6em; color: #0969da; }
h4 { font-size: 1.05em; margin: 1.0em 0 0.4em; }
h5 { font-size: 1.0em; margin: 0.8em 0 0.3em; }
p { margin: 0.45em 0; text-indent: 2em; }
p.noindent, p.lead, p.footnote, p.fig-note, p.table-caption, p.ref-item { text-indent: 0; }
p.lead { font-weight: 600; margin: 0.9em 0 0.4em; }
.part-page h1 { margin-top: 30%; font-size: 1.75em; }
.front-matter h1 { margin-top: 0.6em; margin-bottom: 0.3em; }
.front-matter p.lead { text-align: center; margin: 0.3em 0 0.6em; }
figure.fig, figure.equation { margin: 1em auto; text-align: center; page-break-inside: avoid; }
figure.fig img { max-width: 100%; height: auto; display: block; margin: 0 auto; }
figure.equation img { max-width: 92%; max-height: 5.5em; height: auto; display: inline-block; }
figcaption { font-size: 0.9em; font-weight: 600; color: #333; margin-top: 0.4em; text-align: center; }
p.fig-note, p.footnote { font-size: 0.85em; color: #57606a; line-height: 1.55; }
p.footnote { border-left: 2px solid #d0d7de; padding-left: 0.7em; margin: 0.6em 0; }
.table-wrap { margin: 1em 0; overflow-x: auto; }
p.table-caption { font-size: 0.92em; font-weight: 600; text-align: center; margin-bottom: 0.4em; }
table { width: 100%; border-collapse: collapse; font-size: 0.85em; line-height: 1.45; margin: 0.3em 0; }
th, td { border: 1px solid #bbb; padding: 0.35em 0.45em; text-align: left; vertical-align: top; }
th { background-color: #f6f8fa; font-weight: 600; }
p.ref-item { font-size: 0.9em; line-height: 1.55; padding-left: 1.8em; text-indent: -1.8em; margin: 0.35em 0; }
sup.fn-ref { font-size: 0.75em; color: #0969da; }
span.math { font-style: italic; }
"""


def build_epub(
    src_pdf: Path,
    sections: list[DocSection],
    toc_data: dict[str, Any],
    pages_by_num: dict[int, dict[str, Any]],
    md_img_dir: Path,
    epub_img_dir: Path,
    work_dir: Path,
    epub_out: Path,
) -> None:
    meta = toc_data.get("metadata", {})
    layout = toc_data.get("layout", {})
    book = epub.EpubBook()
    isbn = meta.get("isbn")
    book.set_identifier(f"urn:isbn:{isbn}" if isbn else f"urn:book:{meta.get('title', 'book')}")
    book.set_title(meta.get("title", "Scanned Book"))
    book.set_language("zh-CN")
    if meta.get("author"):
        book.add_author(meta["author"])
    if meta.get("publisher"):
        book.add_metadata("DC", "publisher", meta["publisher"])
    if meta.get("publish_date"):
        book.add_metadata("DC", "date", str(meta["publish_date"]))

    blurb_parts = []
    for bp in layout.get("blurb_pages", []):
        if int(bp) in pages_by_num:
            blurb_parts.extend(
                clean_ws(b.get("content", ""))
                for b in pages_by_num[int(bp)]["blocks"]
                if b.get("type") == "text"
            )
    if blurb_parts:
        book.add_metadata("DC", "description", " ".join(p for p in blurb_parts if p))

    cover_path = work_dir / "cover.jpg"
    extract_cover_image(src_pdf, int(layout.get("cover_page", 1)), cover_path)
    book.set_cover("cover.jpg", cover_path.read_bytes(), create_page=True)

    css_item = epub.EpubItem(
        uid="style_default",
        file_name="style/default.css",
        media_type="text/css",
        content=EPUB_CSS.encode("utf-8"),
    )
    book.add_item(css_item)

    needed_imgs: dict[str, Path] = {}
    for sec in sections:
        for item in sec.items:
            if item.img_name:
                src_dir = epub_img_dir if item.kind == "equation" else md_img_dir
                needed_imgs[item.img_name] = src_dir / item.img_name

    for img_name, img_path in sorted(needed_imgs.items()):
        ext = Path(img_name).suffix.lower().lstrip(".")
        media_type = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
        book.add_item(
            epub.EpubItem(
                uid=f"img_{img_name}",
                file_name=f"images/{img_name}",
                media_type=media_type,
                content=img_path.read_bytes(),
            )
        )

    epub_chapters: list[epub.EpubHtml] = []
    for sec in sections:
        ch = epub.EpubHtml(title=sec.title, file_name=sec.href, lang="zh-CN")
        ch.add_item(css_item)
        ch.content = render_section_xhtml(sec)
        book.add_item(ch)
        epub_chapters.append(ch)

    has_parts = any(sec.kind == "part" for sec in sections)
    epub_toc: list[Any] = []
    cur_part_link: epub.Link | None = None
    cur_part_children: list[Any] = []

    def flush_part() -> None:
        nonlocal cur_part_link, cur_part_children
        if cur_part_link is not None:
            epub_toc.append((cur_part_link, cur_part_children))
            cur_part_link = None
            cur_part_children = []

    for sec in sections:
        if sec.kind == "front":
            epub_toc.append(epub.Link(sec.href, sec.title, "toc_front"))
        elif sec.kind == "part":
            flush_part()
            cur_part_link = epub.Link(sec.href, sec.title, f"toc_{sec.uid}")
            cur_part_children = []
        elif sec.kind == "chapter":
            ch_link = epub.Link(sec.href, sec.title, f"toc_{sec.uid}")
            sec_links = [
                epub.Link(f"{sec.href}#{anchor}", stitle, f"toc_{sec.uid}_{anchor}")
                for anchor, stitle in sec.sub_links
            ]
            node: Any = (ch_link, sec_links) if sec_links else ch_link
            if has_parts and cur_part_link is not None:
                cur_part_children.append(node)
            else:
                epub_toc.append(node)
        elif sec.kind == "back":
            flush_part()
            epub_toc.append(epub.Link(sec.href, sec.title, f"toc_{sec.uid}"))
    flush_part()

    book.toc = epub_toc
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["cover", "nav"] + epub_chapters

    epub_out.parent.mkdir(parents=True, exist_ok=True)
    epub.write_epub(str(epub_out), book, {})


def main() -> None:
    parser = argparse.ArgumentParser(description="Build clean Markdown and EPUB 3 from MinerU JSON.")
    parser.add_argument("--pdf", required=True, type=Path, help="Original scanned PDF (for cover extraction)")
    parser.add_argument("--toc", required=True, type=Path, help="Canonical toc.json path")
    parser.add_argument("--manifest", required=True, type=Path, help="Chunk manifest.json path")
    parser.add_argument("--mineru-dir", required=True, type=Path, help="Directory with unpacked cXX MinerU folders")
    parser.add_argument("--md-out", required=True, type=Path, help="Output Markdown file path")
    parser.add_argument("--epub-out", required=True, type=Path, help="Output EPUB file path")
    parser.add_argument("--work-dir", type=Path, default=None, help="Temporary build directory for EPUB equation crops")
    args = parser.parse_args()

    work_dir = args.work_dir or (args.epub_out.parent / ".build_work")
    md_img_dir = args.md_out.parent / "images"
    epub_img_dir = work_dir / "epub_images"

    for d in (md_img_dir, epub_img_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    toc_data = json.loads(args.toc.read_text(encoding="utf-8"))
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    pages_by_num = load_pages(manifest, args.mineru_dir)
    print(f"Loaded {len(pages_by_num)} pages from {len(manifest)} chunks")

    sections = build_sections(toc_data, pages_by_num, md_img_dir, epub_img_dir)
    print(f"Built {len(sections)} document sections")

    render_markdown(sections, args.md_out)
    print(f"Wrote Markdown: {args.md_out} ({args.md_out.stat().st_size:,} bytes)")

    build_epub(args.pdf, sections, toc_data, pages_by_num, md_img_dir, epub_img_dir, work_dir, args.epub_out)
    print(f"Wrote EPUB: {args.epub_out} ({args.epub_out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
