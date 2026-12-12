"""Bake-off: OCRia-nano (local, CPU) against the LLM that reads scans today.

Only the *reading* step is compared. Both backends receive the same JPEGs
from the production renderer (`openlaw.documents.page_images`), the way
`openlaw.documents.vision_ocr.VisionOcr` splits render from read, so the
result answers the one question that matters: could OCRia-nano replace
`VisionOcr.read`?

Ground truth is exact rather than hand-typed:

- English: real High Court judgments with a text layer. The page is rendered
  to an image (as if scanned) and the reading is scored against the text
  layer, extracted with the same pypdf call production uses.
- Hindi: the corpus has no Hindi pages, so Devanagari text is laid out into
  a PDF with a shaping font, and scored against the text that was set.

Each page is read twice: as rendered ("clean") and degraded to look like a
phone photo ("phone": slight tilt, blur, lower resolution, heavy JPEG).

Scores: word F1 is the one that predicts OpenLaw's behaviour, because
`openlaw.documents.context.select_excerpts` ranks excerpts by word overlap,
so reading order does not matter but missed or garbled words do. Character
error rate is reported too, and does penalise order.

The LLM backend costs money (one call per page, on the operator's key), so
it runs only with --with-llm. OCRia-nano needs `pip install liteparse` and
`lit models pull ocria-nano`; neither is a project dependency.

    .venv/bin/python scripts/ocr_bakeoff.py              # OCRia-nano only
    .venv/bin/python scripts/ocr_bakeoff.py --with-llm   # both
"""

from __future__ import annotations

import argparse
import io
import json
import re
import statistics
import sys
import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

#: Real judgments, one per court, from the public dataset the corpus was
#: built from. Text layers, so ground truth comes free.
ENGLISH_PDFS: tuple[str, ...] = (
    "https://indian-high-court-judgments.s3.ap-south-1.amazonaws.com/data/pdf/year=2024/court=3_22/bench=phhc/PHHC010613252004_1_2024-01-20.pdf",
    "https://indian-high-court-judgments.s3.ap-south-1.amazonaws.com/data/pdf/year=2022/court=33_10/bench=hc_cis_mas/HCMA010527412020_1_2022-06-15.pdf",
    "https://indian-high-court-judgments.s3.ap-south-1.amazonaws.com/data/pdf/year=2025/court=9_13/bench=cisdb_16012018/UPHC011828282025_1_2025-05-26.pdf",
    "https://indian-high-court-judgments.s3.ap-south-1.amazonaws.com/data/pdf/year=2023/court=9_13/bench=cishclko/UPHC020751612023_1_2023-10-19.pdf",
    "https://indian-high-court-judgments.s3.ap-south-1.amazonaws.com/data/pdf/year=2007/court=32_4/bench=highcourtofkerala/KLHC010233582002_1_2007-11-15.pdf",
    "https://indian-high-court-judgments.s3.ap-south-1.amazonaws.com/data/pdf/year=2015/court=10_8/bench=patnahcucisdb94/BRHC010534222015_1_2015-06-29.pdf",
)
PAGES_PER_PDF = 2

#: Plain legal Hindi of the kind a citizen's paperwork carries: a tenancy
#: notice, and Articles 21 and 22(1) of the Constitution (public domain).
HINDI_PAGES: tuple[str, ...] = (
    "कानूनी नोटिस। सेवा में, श्री रमेश कुमार, दुकान संख्या 14, मुख्य बाज़ार, करनाल, हरियाणा। "
    "मेरे मुवक्किल श्री सुरेश अग्रवाल के निर्देश पर आपको यह नोटिस दिया जाता है कि आपने "
    "दिनांक 1 अप्रैल 2024 के किरायानामे के अनुसार उक्त दुकान किराये पर ली थी। आपने मार्च 2025 "
    "से अब तक का किराया, कुल रुपये 84,000, अदा नहीं किया है। आपको निर्देश दिया जाता है कि इस "
    "नोटिस की प्राप्ति के पंद्रह दिनों के भीतर बकाया राशि का भुगतान करें और दुकान का खाली कब्ज़ा "
    "सौंप दें, अन्यथा मेरे मुवक्किल आपके विरुद्ध उचित न्यायालय में दीवानी एवं फ़ौजदारी कार्यवाही "
    "करने के लिए बाध्य होंगे, जिसके समस्त खर्च के लिए आप उत्तरदायी होंगे।",
    "अनुच्छेद 21. प्राण और दैहिक स्वतंत्रता का संरक्षण। किसी व्यक्ति को उसके प्राण या दैहिक "
    "स्वतंत्रता से विधि द्वारा स्थापित प्रक्रिया के अनुसार ही वंचित किया जाएगा, अन्यथा नहीं। "
    "अनुच्छेद 22. कुछ दशाओं में गिरफ़्तारी और निरोध से संरक्षण। (1) किसी व्यक्ति को जो गिरफ़्तार "
    "किया गया है, ऐसी गिरफ़्तारी के कारणों से यथाशीघ्र अवगत कराए बिना अभिरक्षा में निरुद्ध नहीं रखा "
    "जाएगा या अपनी रुचि के विधि व्यवसायी से परामर्श करने और प्रतिरक्षा कराने के अधिकार से वंचित "
    "नहीं रखा जाएगा।",
)
DEVANAGARI_FONT = Path("/System/Library/Fonts/Kohinoor.ttc")

DOWNLOAD_TIMEOUT_SECONDS = 60.0
PHONE_TILT_DEGREES = 1.2
PHONE_SCALE = 0.6
PHONE_BLUR_RADIUS = 0.8
PHONE_JPEG_QUALITY = 50

Reader = Callable[[bytes], str]


# --- scoring ---------------------------------------------------------------


def normalise(text: str) -> str:
    """One canonical form: NFC, and all layout whitespace collapsed to one space."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, start=1):
        current = [i]
        for j, char_b in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b)))
        previous = current
    return previous[-1]


def character_error_rate(reference: str, hypothesis: str) -> float:
    """Edits needed to turn the reading into the truth, per character of truth (capped at 1)."""
    ref, hyp = normalise(reference), normalise(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return min(1.0, _levenshtein(ref, hyp) / len(ref))


def word_scores(reference: str, hypothesis: str) -> dict[str, float]:
    """Multiset word overlap: how much of the truth was read, and how much read was true."""
    ref, hyp = Counter(normalise(reference).split()), Counter(normalise(hypothesis).split())
    overlap = sum((ref & hyp).values())
    if not overlap:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0}
    precision, recall = overlap / sum(hyp.values()), overlap / sum(ref.values())
    return {"precision": precision, "recall": recall, "f1": 2 * precision * recall / (precision + recall)}


#: A text layer made of unmapped glyph ids ("/12 /7 /4") or replacement
#: boxes is not text. Scoring a reader against it would punish the reader
#: for being right, so such pages are left out of the ground truth.
GARBLED_TOKEN = re.compile(r"^/\d+$|[\ufffd\u25a1]")
GARBLED_SHARE = 0.3


def is_garbled_text_layer(text: str) -> bool:
    tokens = normalise(text).split()
    if not tokens:
        return True
    return sum(1 for token in tokens if GARBLED_TOKEN.search(token)) / len(tokens) > GARBLED_SHARE


def summarise(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, float]]:
    """Mean scores per (backend, condition)."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault((row["backend"], row["condition"]), []).append(row)
    return {
        key: {
            "pages": len(group),
            "failed": sum(1 for row in group if row["failed"]),
            "cer": statistics.fmean(row["cer"] for row in group),
            "f1": statistics.fmean(row["f1"] for row in group),
            "seconds": statistics.fmean(row["seconds"] for row in group),
        }
        for key, group in groups.items()
    }


# --- samples ---------------------------------------------------------------


def english_samples(cache: Path) -> list[dict[str, Any]]:
    from pypdf import PdfReader

    from openlaw.documents.page_images import render_pdf_pages

    samples: list[dict[str, Any]] = []
    cache.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=DOWNLOAD_TIMEOUT_SECONDS) as client:
        for url in ENGLISH_PDFS:
            path = cache / url.rsplit("/", 1)[-1]
            if not path.exists():
                response = client.get(url)
                response.raise_for_status()
                path.write_bytes(response.content)
            data = path.read_bytes()
            reader = PdfReader(io.BytesIO(data))
            images = render_pdf_pages(data, PAGES_PER_PDF)
            for index, image in enumerate(images):
                truth = reader.pages[index].extract_text() or ""
                if is_garbled_text_layer(truth):
                    print(f"[Tool] skip {path.stem}-p{index + 1}: text layer is garbled, no ground truth")
                    continue
                if truth.strip():
                    samples.append({"id": f"{path.stem}-p{index + 1}", "lang": "en", "image": image, "truth": truth})
    return samples


def hindi_samples() -> list[dict[str, Any]]:
    import pymupdf

    from openlaw.documents.page_images import render_pdf_pages

    document = pymupdf.open()
    css = f"@font-face {{font-family: deva; src: url({DEVANAGARI_FONT.name});}} * {{font-family: deva; font-size: 13pt; line-height: 1.6;}}"
    archive = pymupdf.Archive(str(DEVANAGARI_FONT.parent))
    for text in HINDI_PAGES:
        page = document.new_page()
        page.insert_htmlbox(page.rect + (60, 70, -60, -70), f"<p>{text}</p>", css=css, archive=archive)
    images = render_pdf_pages(document.tobytes(), len(HINDI_PAGES))
    return [
        {"id": f"hindi-p{index + 1}", "lang": "hi", "image": image, "truth": text}
        for index, (image, text) in enumerate(zip(images, HINDI_PAGES, strict=True))
    ]


def as_phone_photo(jpeg: bytes) -> bytes:
    """The same page, the way a phone camera on a kitchen table sees it."""
    from PIL import Image, ImageEnhance, ImageFilter

    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    image = image.rotate(PHONE_TILT_DEGREES, expand=True, fillcolor=(235, 232, 225))
    image = image.resize((int(image.width * PHONE_SCALE), int(image.height * PHONE_SCALE)))
    image = image.filter(ImageFilter.GaussianBlur(PHONE_BLUR_RADIUS))
    image = ImageEnhance.Contrast(image).enhance(0.85)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=PHONE_JPEG_QUALITY)
    return out.getvalue()


# --- readers ---------------------------------------------------------------


def ocria_reader() -> Reader:
    try:
        from liteparse import LiteParse
    except ImportError:
        sys.exit("OCRia-nano needs LiteParse: pip install liteparse && lit models pull ocria-nano")
    parser = LiteParse(ocr_backend="ocria-nano", output_format="text", quiet=True)
    return lambda jpeg: parser.parse(jpeg).text


def llm_reader() -> Reader:
    """Production's own `VisionOcr.read`, one page at a time so each is timed."""
    from openlaw.answers.models import ModelRegistry
    from openlaw.api.deps import build_llm_adapter
    from openlaw.config import get_settings
    from openlaw.documents.vision_ocr import build_ocr_fn

    settings = get_settings()
    registry = ModelRegistry.from_settings(settings)
    ocr = build_ocr_fn(build_llm_adapter(settings, registry), registry, settings)
    if ocr is None:
        sys.exit("OCR is switched off (OPENLAW_DOCUMENT_OCR_ENABLED=false).")
    return lambda jpeg: "\n".join(page.text for page in ocr.read((jpeg,)))


# --- run -------------------------------------------------------------------


def score_one(backend: str, read: Reader, sample: dict[str, Any], condition: str, image: bytes) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        text, failed = read(image), False
    except Exception as error:  # noqa: BLE001 -- one page, not the run
        print(f"[warn] {backend} failed on {sample['id']}: {type(error).__name__}", file=sys.stderr)
        text, failed = "", True
    seconds = time.perf_counter() - started
    words = word_scores(sample["truth"], text)
    return {
        "backend": backend, "condition": condition, "sample": sample["id"], "lang": sample["lang"],
        "seconds": seconds, "failed": failed, "cer": character_error_rate(sample["truth"], text),
        "f1": words["f1"], "precision": words["precision"], "recall": words["recall"],
        "chars_truth": len(normalise(sample["truth"])), "chars_read": len(normalise(text)),
        "head_read": normalise(text)[:160],
    }


def render_report(summary: dict[tuple[str, str], dict[str, float]], by_lang: dict[tuple[str, str], dict[str, float]]) -> str:
    lines = ["| backend | condition | pages | failed | word F1 | CER | s/page |", "|---|---|---|---|---|---|---|"]
    for (backend, condition), s in sorted(summary.items()):
        lines.append(f"| {backend} | {condition} | {s['pages']} | {s['failed']} | {s['f1']:.3f} | {s['cer']:.3f} | {s['seconds']:.2f} |")
    lines += ["", "| backend | language/condition | word F1 | CER |", "|---|---|---|---|"]
    for (backend, key), s in sorted(by_lang.items()):
        lines.append(f"| {backend} | {key} | {s['f1']:.3f} | {s['cer']:.3f} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--with-llm", action="store_true", help="also run the paid LLM reader")
    parser.add_argument("--out", type=Path, default=Path("output/ocr_bakeoff"))
    args = parser.parse_args()

    samples = english_samples(args.out / "pdfs") + hindi_samples()
    readers: dict[str, Reader] = {"ocria-nano": ocria_reader()}
    if args.with_llm:
        readers["llm"] = llm_reader()
    print(f"[Tool] {len(samples)} pages x 2 conditions x {len(readers)} backends")

    ocria = readers["ocria-nano"]
    ocria(samples[0]["image"])  # load the models once, so page one is not billed for start-up

    rows: list[dict[str, Any]] = []
    for sample in samples:
        for condition, image in (("clean", sample["image"]), ("phone", as_phone_photo(sample["image"]))):
            for backend, read in readers.items():
                row = score_one(backend, read, sample, condition, image)
                rows.append(row)
                print(f"[Tool] {backend:10} {condition:5} {sample['id']:40} F1={row['f1']:.3f} CER={row['cer']:.3f} {row['seconds']:.1f}s")

    by_lang = summarise([{**row, "condition": f"{row['lang']}/{row['condition']}"} for row in rows])
    report = render_report(summarise(rows), by_lang)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"results-{stamp}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2))
    (args.out / f"report-{stamp}.md").write_text(report + "\n")
    print("\n" + report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
