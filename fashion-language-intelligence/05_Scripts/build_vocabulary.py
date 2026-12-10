from __future__ import annotations

import csv
import html
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq


ROOT = Path(r"D:\Aaryatech AI products\Shared Datasets\FashionVocabulary Research")
SHARED = ROOT.parent
RAW = ROOT / "Raw Downloads"
OUT_AUDIT = ROOT / "01_Dataset_Audit"
OUT_EXTRACTION = ROOT / "02_Extraction"
OUT_DB = ROOT / "03_Vocabulary_Database"
OUT_REPORTS = ROOT / "04_Reports"
OUT_SCRIPTS = ROOT / "05_Scripts"

SOURCES = [
    RAW / "all_slangs.csv",
    RAW / "train-00000-of-00001.parquet",
    RAW / "data_amazon.xlsx - Sheet1.csv",
    SHARED / "Womens Clothing E-Commerce Reviews.csv",
    SHARED / "Aritzia_New_SS_2020_Reviews_Topic_Model.csv",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def file_size(path: Path) -> int:
    return path.stat().st_size if path.exists() else 0


def read_csv(path: Path, nrows: int | None = None) -> pd.DataFrame:
    try:
        return pd.read_csv(path, low_memory=False, nrows=nrows)
    except (UnicodeDecodeError, pd.errors.ParserError):
        try:
            return pd.read_csv(
                path,
                nrows=nrows,
                encoding="latin1",
                engine="python",
                on_bad_lines="skip",
            )
        except Exception:
            return pd.read_csv(
                path,
                nrows=nrows,
                sep=None,
                engine="python",
                on_bad_lines="skip",
            )


def csv_row_count(path: Path) -> int:
    count = 0
    with path.open("rb") as f:
        for _ in f:
            count += 1
    return max(count - 1, 0)


def column_summary(df: pd.DataFrame) -> dict:
    return {
        "columns": list(df.columns),
        "dtypes": {str(k): str(v) for k, v in df.dtypes.items()},
        "missing": {str(k): int(v) for k, v in df.isna().sum().items()},
        "duplicates": int(df.duplicated().sum()),
    }


def clean_text(value) -> str:
    if value is None or pd.isna(value):
        return ""
    text = html.unescape(str(value))
    text = text.replace("<br />", " ").replace("<br/>", " ").replace("<br>", " ")
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalized_phrase(value: str) -> str:
    text = clean_text(value).lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def phrase_regex(phrases: list[str]) -> re.Pattern:
    ordered = sorted(set(phrases), key=len, reverse=True)
    escaped = [re.escape(p) for p in ordered]
    return re.compile(r"(?<![A-Za-z0-9])(" + "|".join(escaped) + r")(?![A-Za-z0-9])", re.I)


# Curated reviewable candidates. Matches are based only on observed text.
LEXICON: dict[str, tuple[str, str]] = {
    # Garments
    "dress": ("A_formal", "garment_type"),
    "dresses": ("A_formal", "garment_type"),
    "shirt": ("A_formal", "garment_type"),
    "shirts": ("A_formal", "garment_type"),
    "blouse": ("A_formal", "garment_type"),
    "blouses": ("A_formal", "garment_type"),
    "top": ("A_formal", "garment_type"),
    "tops": ("A_formal", "garment_type"),
    "jumpsuit": ("A_formal", "garment_type"),
    "jumpsuits": ("A_formal", "garment_type"),
    "pants": ("A_formal", "garment_type"),
    "jeans": ("A_formal", "garment_type"),
    "trousers": ("A_formal", "garment_type"),
    "skirt": ("A_formal", "garment_type"),
    "skirts": ("A_formal", "garment_type"),
    "shorts": ("A_formal", "garment_type"),
    "jacket": ("A_formal", "garment_type"),
    "coat": ("A_formal", "garment_type"),
    "cardigan": ("A_formal", "garment_type"),
    "sweater": ("A_formal", "garment_type"),
    "sweatshirt": ("A_formal", "garment_type"),
    "hoodie": ("A_formal", "garment_type"),
    "leggings": ("A_formal", "garment_type"),
    "bra": ("A_formal", "garment_type"),
    "bikini": ("A_formal", "garment_type"),
    "t-shirt": ("A_formal", "garment_type"),
    "tank top": ("A_formal", "garment_type"),
    "crop top": ("A_formal", "garment_type"),
    "bodycon dress": ("A_formal", "garment_type"),
    "maxi dress": ("A_formal", "garment_type"),
    "midi dress": ("A_formal", "garment_type"),
    "mini dress": ("A_formal", "garment_type"),
    "wrap dress": ("A_formal", "garment_type"),
    "slip dress": ("A_formal", "garment_type"),
    "high-waisted": ("A_formal", "fit_sizing"),
    "low-rise": ("A_formal", "fit_sizing"),
    "mid-rise": ("A_formal", "fit_sizing"),
    "cropped": ("A_formal", "length_proportion"),
    "cropped length": ("A_formal", "length_proportion"),
    "ankle length": ("A_formal", "length_proportion"),
    "knee length": ("A_formal", "length_proportion"),
    "full length": ("A_formal", "length_proportion"),
    "floor length": ("A_formal", "length_proportion"),
    "petite": ("A_formal", "fit_sizing"),
    "tall": ("A_formal", "fit_sizing"),
    "plus size": ("A_formal", "fit_sizing"),
    "size up": ("B_consumer", "fit_sizing"),
    "size down": ("B_consumer", "fit_sizing"),
    "runs small": ("B_consumer", "fit_sizing"),
    "runs large": ("B_consumer", "fit_sizing"),
    "true to size": ("B_consumer", "fit_sizing"),
    "fits true to size": ("B_consumer", "fit_sizing"),
    "oversized": ("B_consumer", "fit_sizing"),
    "boxy fit": ("B_consumer", "fit_sizing"),
    "slim fit": ("A_formal", "fit_sizing"),
    "relaxed fit": ("B_consumer", "fit_sizing"),
    "loose fit": ("B_consumer", "fit_sizing"),
    "tight fit": ("B_consumer", "fit_sizing"),
    "too tight": ("B_consumer", "fit_sizing"),
    "too loose": ("B_consumer", "fit_sizing"),
    "flattering": ("B_consumer", "style_appearance"),
    "hugs the waist": ("B_consumer", "fit_sizing"),
    "clingy": ("B_consumer", "fabric_material"),
    "clingy fabric": ("B_consumer", "fabric_material"),
    "see-through": ("B_consumer", "construction_quality"),
    "too sheer": ("B_consumer", "fabric_material"),
    "sheer": ("B_consumer", "fabric_material"),
    "opaque": ("A_formal", "fabric_material"),
    "buttery soft": ("B_consumer", "comfort_wearability"),
    "soft": ("B_consumer", "comfort_wearability"),
    "comfortable": ("B_consumer", "comfort_wearability"),
    "uncomfortable": ("B_consumer", "comfort_wearability"),
    "breathable": ("B_consumer", "comfort_wearability"),
    "scratchy": ("B_consumer", "comfort_wearability"),
    "itchy": ("B_consumer", "comfort_wearability"),
    "stretchy": ("B_consumer", "fabric_material"),
    "stretchy material": ("B_consumer", "fabric_material"),
    "falls beautifully": ("B_consumer", "style_appearance"),
    "silky": ("B_consumer", "fabric_material"),
    "cotton": ("A_formal", "fabric_material"),
    "linen": ("A_formal", "fabric_material"),
    "silk": ("A_formal", "fabric_material"),
    "wool": ("A_formal", "fabric_material"),
    "cashmere": ("A_formal", "fabric_material"),
    "polyester": ("A_formal", "fabric_material"),
    "rayon": ("A_formal", "fabric_material"),
    "viscose": ("A_formal", "fabric_material"),
    "denim": ("A_formal", "fabric_material"),
    "jersey": ("A_formal", "fabric_material"),
    "chiffon": ("A_formal", "fabric_material"),
    "lace": ("A_formal", "fabric_material"),
    "velvet": ("A_formal", "fabric_material"),
    "leather": ("A_formal", "fabric_material"),
    "spandex": ("A_formal", "fabric_material"),
    "nylon": ("A_formal", "fabric_material"),
    "gore-tex": ("A_formal", "fabric_material"),
    "goretex": ("A_formal", "fabric_material"),
    "zipper": ("A_formal", "construction_quality"),
    "seam": ("A_formal", "construction_quality"),
    "seams": ("A_formal", "construction_quality"),
    "lined": ("A_formal", "construction_quality"),
    "lining": ("A_formal", "construction_quality"),
    "unlined": ("A_formal", "construction_quality"),
    "button": ("A_formal", "construction_quality"),
    "pocket": ("A_formal", "construction_quality"),
    "pockets": ("A_formal", "construction_quality"),
    "waistband": ("A_formal", "construction_quality"),
    "hem": ("A_formal", "construction_quality"),
    "stitched": ("A_formal", "construction_quality"),
    "quality": ("B_consumer", "construction_quality"),
    "cheap": ("B_consumer", "construction_quality"),
    "well made": ("B_consumer", "construction_quality"),
    "poorly made": ("B_consumer", "construction_quality"),
    "fabric": ("A_formal", "fabric_material"),
    "material": ("B_consumer", "fabric_material"),
    "color": ("A_formal", "style_appearance"),
    "colour": ("A_formal", "style_appearance"),
    "pattern": ("A_formal", "style_appearance"),
    "print": ("A_formal", "style_appearance"),
    "sleek": ("B_consumer", "style_appearance"),
    "vintage": ("B_consumer", "style_appearance"),
    "boho": ("B_consumer", "style_appearance"),
    "preppy": ("B_consumer", "style_appearance"),
    "minimalist": ("B_consumer", "style_appearance"),
    "gorgeous": ("B_consumer", "style_appearance"),
    "cute": ("B_consumer", "style_appearance"),
    "adorable": ("B_consumer", "style_appearance"),
    "baggy": ("B_consumer", "fit_sizing"),
    "bulky": ("B_consumer", "fit_sizing"),
    "snug": ("B_consumer", "fit_sizing"),
    "hip": ("A_formal", "body_area"),
    "waist": ("A_formal", "body_area"),
    "bust": ("A_formal", "body_area"),
    "chest": ("A_formal", "body_area"),
    "shoulders": ("A_formal", "body_area"),
    "sleeve": ("A_formal", "garment_component"),
    "sleeves": ("A_formal", "garment_component"),
    "collar": ("A_formal", "garment_component"),
    "neckline": ("A_formal", "garment_component"),
    "cuff": ("A_formal", "garment_component"),
}


LEXICON_RE = phrase_regex(list(LEXICON))


def context_window(text: str, start: int, end: int, chars: int = 180) -> str:
    left = max(0, start - chars)
    right = min(len(text), end + chars)
    return clean_text(text[left:right])


def init_database(path: Path) -> sqlite3.Connection:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE vocabulary_terms (
            term_id INTEGER PRIMARY KEY,
            original_phrase TEXT NOT NULL,
            normalized_phrase TEXT NOT NULL,
            phrase_type TEXT,
            proposed_knowledge_layer TEXT,
            candidate_category TEXT,
            first_seen_date TEXT,
            last_seen_date TEXT,
            total_occurrences INTEGER NOT NULL DEFAULT 0,
            unique_source_count INTEGER NOT NULL DEFAULT 0,
            review_status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(normalized_phrase)
        );
        CREATE TABLE phrase_evidence (
            evidence_id INTEGER PRIMARY KEY,
            term_id INTEGER NOT NULL,
            source_dataset TEXT NOT NULL,
            source_record_id TEXT,
            original_text TEXT NOT NULL,
            surrounding_context TEXT,
            product_category TEXT,
            product_title TEXT,
            source_rating_if_available TEXT,
            occurrence_date_if_available TEXT,
            extraction_method TEXT NOT NULL,
            FOREIGN KEY (term_id) REFERENCES vocabulary_terms(term_id) ON DELETE CASCADE
        );
        CREATE TABLE vocabulary_variants (
            variant_id INTEGER PRIMARY KEY,
            term_id INTEGER NOT NULL,
            variant_phrase TEXT NOT NULL,
            variant_type TEXT,
            source_dataset TEXT,
            FOREIGN KEY (term_id) REFERENCES vocabulary_terms(term_id) ON DELETE CASCADE,
            UNIQUE(term_id, variant_phrase, variant_type, source_dataset)
        );
        CREATE TABLE vocabulary_review (
            review_id INTEGER PRIMARY KEY,
            term_id INTEGER NOT NULL,
            reviewer_decision TEXT,
            approved_category TEXT,
            approved_meaning TEXT,
            review_notes TEXT,
            reviewed_at TEXT,
            FOREIGN KEY (term_id) REFERENCES vocabulary_terms(term_id) ON DELETE CASCADE
        );
        CREATE INDEX idx_terms_normalized ON vocabulary_terms(normalized_phrase);
        CREATE INDEX idx_terms_category ON vocabulary_terms(candidate_category);
        CREATE INDEX idx_terms_status ON vocabulary_terms(review_status);
        CREATE INDEX idx_evidence_term ON phrase_evidence(term_id);
        CREATE INDEX idx_evidence_source ON phrase_evidence(source_dataset);
        CREATE INDEX idx_evidence_record ON phrase_evidence(source_record_id);
        CREATE INDEX idx_variants_term ON vocabulary_variants(term_id);
        """
    )
    return conn


def audit() -> tuple[list[dict], dict]:
    rows = []
    for path in SOURCES:
        audit_row = {
            "filename": path.name,
            "format": path.suffix.lower().lstrip("."),
            "size_bytes": file_size(path),
            "status": "processed" if path.exists() else "missing",
            "rows": 0,
            "columns": 0,
            "column_names": "",
            "data_types": "",
            "missing_values": "",
            "duplicate_rows": 0,
            "language_coverage": "Not systematically identified; source text appears mixed English and other-language fragments",
            "potential_fields": "",
            "limitations": "",
            "provenance": "Source filename and local shared-dataset location; no license metadata found in the files",
            "example_record": "",
        }
        if not path.exists():
            rows.append(audit_row)
            continue

        if path.suffix.lower() == ".parquet":
            pf = pq.ParquetFile(path)
            df = pf.read_row_group(0).to_pandas()
            audit_row["rows"] = pf.metadata.num_rows
            audit_row["columns"] = pf.metadata.num_columns
            audit_row["column_names"] = " | ".join(df.columns.astype(str))
            audit_row["data_types"] = " | ".join(f"{k}:{v}" for k, v in df.dtypes.astype(str).items())
            audit_row["potential_fields"] = "title, text, asin"
            audit_row["limitations"] = "874,297 rows; 875 row groups; review text may contain HTML, mixed English/Spanish, multiple reviews separated by |||, and no explicit rating or date"
            for rg in range(pf.metadata.num_row_groups):
                batch = pf.read_row_group(rg).to_pandas()
                audit_row["missing_values"] = " | ".join(
                    f"{k}:{int(v)}" for k, v in batch.isna().sum().items()
                )
                audit_row["duplicate_rows"] = int(
                    audit_row["duplicate_rows"] + batch.duplicated().sum()
                )
                if not audit_row["example_record"]:
                    audit_row["example_record"] = batch.iloc[0].to_json(force_ascii=False)
        else:
            df = read_csv(path)
            summary = column_summary(df)
            audit_row["rows"] = csv_row_count(path)
            audit_row["columns"] = len(summary["columns"])
            audit_row["column_names"] = " | ".join(summary["columns"])
            audit_row["data_types"] = " | ".join(f"{k}:{v}" for k, v in summary["dtypes"].items())
            audit_row["missing_values"] = " | ".join(f"{k}:{v}" for k, v in summary["missing"].items())
            audit_row["duplicate_rows"] = summary["duplicates"]
            audit_row["example_record"] = df.iloc[0].to_json(force_ascii=False)
            if path.name == "all_slangs.csv":
                audit_row["potential_fields"] = "Slang, Description, Example, Context"
                audit_row["limitations"] = "Supplementary general-language source; not every term is fashion-related or Gen Z-specific"
            elif "Womens Clothing" in path.name:
                audit_row["potential_fields"] = "Title, Review Text, Rating, Clothing ID, Division Name, Department Name, Class Name"
                audit_row["limitations"] = "Text may contain typos, abbreviations, missing title text, and no explicit occurrence date; known Kaggle-style export but local file has no license metadata"
            elif "Aritzia" in path.name:
                audit_row["potential_fields"] = "Brand, Clothing, Name, Rating, Review"
                audit_row["limitations"] = "No documented source date or license; rating is product-review sentiment but must not determine phrase meaning"
            else:
                audit_row["potential_fields"] = "Title, Review, Cons_rating, Cloth_class, Materials, Construction, Color, Finishing, Durability"
                audit_row["limitations"] = "CSV appears to be an export of a larger fashion review workbook; file name is ambiguous, metadata may be derived labels, and no provenance/license metadata is embedded"

        rows.append(audit_row)

    quality = []
    for item in rows:
        quality.append({
            "dataset": item["filename"],
            "status": item["status"],
            "row_count": item["rows"],
            "duplicate_row_count": item["duplicate_rows"],
            "missing_fields": item["missing_values"],
            "major_quality_concerns": item["limitations"],
        })
    return rows, {"datasets": quality}


def build_phrase_database() -> dict:
    conn = init_database(OUT_DB / "fashion_vocabulary.db")
    created = now_iso()

    # key: normalized -> {originals, meta, evidence, occurrence count, sources}
    grouped: dict[str, dict] = defaultdict(lambda: {
        "originals": Counter(),
        "occurrences": 0,
        "sources": set(),
        "records": set(),
        "dates": set(),
        "meta": None,
        "evidence": [],
        "variants": set(),
    })

    def add_match(text: str, source: str, record_id: str, start: int, end: int,
                  method: str, product_category: str = "", product_title: str = "",
                  rating: str = "", date: str = "", original: str | None = None):
        matched = clean_text(original if original is not None else text[start:end])
        norm = normalized_phrase(matched)
        if not norm:
            return
        layer_category = LEXICON.get(matched.lower())
        if layer_category is None:
            layer_category = LEXICON.get(norm)
        if layer_category is None:
            return
        if len(matched.split()) == 1:
            phrase_type = "single_word"
        else:
            phrase_type = "multi_word"
        entry = grouped[norm]
        entry["originals"][matched] += 1
        entry["occurrences"] += 1
        entry["sources"].add(source)
        entry["records"].add((source, record_id))
        if date:
            entry["dates"].add(date)
        if entry["meta"] is None:
            entry["meta"] = (phrase_type, layer_category[0], layer_category[1])
        evidence_key = (source, record_id, matched)
        if not hasattr(add_match, "_seen"):
            add_match._seen = set()
        if evidence_key not in add_match._seen:
            add_match._seen.add(evidence_key)
            entry["evidence"].append({
                "source_dataset": source,
                "source_record_id": record_id,
                "original_text": clean_text(text),
                "surrounding_context": context_window(text, start, end),
                "product_category": product_category,
                "product_title": product_title,
                "source_rating_if_available": rating,
                "occurrence_date_if_available": date,
                "extraction_method": method,
            })
        original_norm_variant = matched
        if original_norm_variant != norm:
            entry["variants"].add((original_norm_variant, "original_spelling", source))

    # 1. General slang dataset: record the actual slang entry and its example/context.
    slang_path = RAW / "all_slangs.csv"
    slang_df = read_csv(slang_path)
    for idx, row in slang_df.iterrows():
        term = clean_text(row.get("Slang"))
        if term:
            description = clean_text(row.get("Description"))
            example = clean_text(row.get("Example"))
            context = clean_text(row.get("Context"))
            combined = " ".join(x for x in [term, description, example, context] if x)
            norm = normalized_phrase(term)
            if norm:
                entry = grouped[norm]
                entry["originals"][term] += 1
                entry["occurrences"] += 1
                entry["sources"].add(slang_path.name)
                entry["records"].add((slang_path.name, str(idx)))
                entry["meta"] = ("multi_word" if len(term.split()) > 1 else "single_word",
                                 "B_consumer", "informal_slang")
                entry["evidence"].append({
                    "source_dataset": slang_path.name,
                    "source_record_id": str(idx),
                    "original_text": combined,
                    "surrounding_context": example or context or description,
                    "product_category": "",
                    "product_title": "",
                    "source_rating_if_available": "",
                    "occurrence_date_if_available": "",
                    "extraction_method": "slang_dataset_field",
                })
                entry["variants"].add((term, "slang_term", slang_path.name))

        # Process examples and contexts for fashion-related matches, but only where lexicon occurs.
        for field_name in ("Description", "Example", "Context"):
            text = clean_text(row.get(field_name))
            if text:
                for match in LEXICON_RE.finditer(text):
                    add_match(text, slang_path.name, str(idx), match.start(), match.end(),
                              "lexicon_match_in_slang_text")

    # 2. Local Amazon Fashion CSV export.
    amazon_path = RAW / "data_amazon.xlsx - Sheet1.csv"
    amazon_df = read_csv(amazon_path)
    for idx, row in amazon_df.iterrows():
        text = clean_text(row.get("Review"))
        title = clean_text(row.get("Title"))
        category = clean_text(row.get("Cloth_class"))
        rating = clean_text(row.get("Cons_rating"))
        if text:
            for match in LEXICON_RE.finditer(text):
                add_match(text, amazon_path.name, str(idx), match.start(), match.end(),
                          "lexicon_phrase_match", category, title, rating)
        if title:
            for match in LEXICON_RE.finditer(title):
                add_match(title, amazon_path.name, str(idx), match.start(), match.end(),
                          "lexicon_match_in_product_title", category, title, rating)

    # 3. Womens clothing CSV.
    womens_path = SHARED / "Womens Clothing E-Commerce Reviews.csv"
    womens_df = read_csv(womens_path)
    for idx, row in womens_df.iterrows():
        text = clean_text(row.get("Review Text"))
        title = clean_text(row.get("Title"))
        category = " / ".join(x for x in [
            clean_text(row.get("Division Name")),
            clean_text(row.get("Department Name")),
            clean_text(row.get("Class Name")),
        ] if x)
        rating = clean_text(row.get("Rating"))
        record_id = clean_text(row.get("Clothing ID")) or str(idx)
        if text:
            for match in LEXICON_RE.finditer(text):
                add_match(text, womens_path.name, record_id, match.start(), match.end(),
                          "lexicon_phrase_match", category, title, rating)
        if title:
            for match in LEXICON_RE.finditer(title):
                add_match(title, womens_path.name, record_id, match.start(), match.end(),
                          "lexicon_match_in_product_title", category, title, rating)

    # 4. Aritzia CSV.
    aritzia_path = SHARED / "Aritzia_New_SS_2020_Reviews_Topic_Model.csv"
    aritzia_df = read_csv(aritzia_path)
    for idx, row in aritzia_df.iterrows():
        text = clean_text(row.get("Review"))
        title = clean_text(row.get("Name"))
        category = " / ".join(x for x in [clean_text(row.get("Brand")), clean_text(row.get("Clothing"))] if x)
        rating = clean_text(row.get("Rating"))
        record_id = str(idx)
        if text:
            for match in LEXICON_RE.finditer(text):
                add_match(text, aritzia_path.name, record_id, match.start(), match.end(),
                          "lexicon_phrase_match", category, title, rating)

    # 5. Amazon Fashion Parquet, streamed in row groups.
    parquet_path = RAW / "train-00000-of-00001.parquet"
    pf = pq.ParquetFile(parquet_path)
    for rg in range(pf.metadata.num_row_groups):
        batch = pf.read_row_group(rg).to_pandas()
        for idx, row in batch.iterrows():
            text = clean_text(row.get("text"))
            title = clean_text(row.get("title"))
            asin = clean_text(row.get("asin"))
            if text:
                for match in LEXICON_RE.finditer(text):
                    add_match(text, parquet_path.name, asin or str(idx),
                              match.start(), match.end(),
                              "lexicon_phrase_match", "", title)
            if title:
                for match in LEXICON_RE.finditer(title):
                    add_match(title, parquet_path.name, asin or str(idx),
                              match.start(), match.end(),
                              "lexicon_match_in_product_title", "", title)

    term_ids = {}
    evidence_count = 0
    for norm, entry in sorted(grouped.items()):
        meta = entry["meta"]
        if meta is None:
            continue
        original = entry["originals"].most_common(1)[0][0]
        cur = conn.execute(
            """
            INSERT INTO vocabulary_terms (
                original_phrase, normalized_phrase, phrase_type, proposed_knowledge_layer,
                candidate_category, first_seen_date, last_seen_date, total_occurrences,
                unique_source_count, review_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (original, norm, meta[0], meta[1], meta[2], None, None,
             entry["occurrences"], len(entry["sources"]), created, created),
        )
        term_id = cur.lastrowid
        term_ids[norm] = term_id

        for evidence in entry["evidence"]:
            conn.execute(
                """
                INSERT INTO phrase_evidence (
                    term_id, source_dataset, source_record_id, original_text,
                    surrounding_context, product_category, product_title,
                    source_rating_if_available, occurrence_date_if_available,
                    extraction_method
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    term_id,
                    evidence["source_dataset"],
                    evidence["source_record_id"],
                    evidence["original_text"],
                    evidence["surrounding_context"],
                    evidence["product_category"],
                    evidence["product_title"],
                    evidence["source_rating_if_available"],
                    evidence["occurrence_date_if_available"],
                    evidence["extraction_method"],
                ),
            )
            evidence_count += 1

        for variant, variant_type, source in entry["variants"]:
            conn.execute(
                """
                INSERT OR IGNORE INTO vocabulary_variants
                (term_id, variant_phrase, variant_type, source_dataset)
                VALUES (?, ?, ?, ?)
                """,
                (term_id, variant, variant_type, source),
            )

    conn.commit()
    conn.execute("PRAGMA optimize")
    conn.close()

    return {
        "candidate_phrases": sum(e["occurrences"] for e in grouped.values()),
        "unique_normalized": len([e for e in grouped.values() if e["meta"] is not None]),
        "multi_word": sum(1 for e in grouped.values() if e["meta"] and e["meta"][0] == "multi_word"),
        "evidence_rows": evidence_count,
        "grouped": grouped,
    }


def export_csv(conn: sqlite3.Connection) -> None:
    exports = {
        "vocabulary_terms.csv": "SELECT * FROM vocabulary_terms ORDER BY term_id",
        "phrase_evidence.csv": "SELECT * FROM phrase_evidence ORDER BY evidence_id",
        "vocabulary_variants.csv": "SELECT * FROM vocabulary_variants ORDER BY variant_id",
        "vocabulary_review.csv": "SELECT * FROM vocabulary_review ORDER BY review_id",
    }
    for filename, query in exports.items():
        df = pd.read_sql_query(query, conn)
        df.to_csv(OUT_DB / filename, index=False, encoding="utf-8")


def main() -> None:
    for directory in (OUT_AUDIT, OUT_EXTRACTION, OUT_DB, OUT_REPORTS, OUT_SCRIPTS):
        directory.mkdir(parents=True, exist_ok=True)

    audit_rows, _ = audit()
    pd.DataFrame(audit_rows).to_csv(OUT_AUDIT / "dataset_inventory.csv", index=False, encoding="utf-8")
    pd.DataFrame([{
        "dataset": r["filename"],
        "status": r["status"],
        "row_count": r["rows"],
        "duplicate_row_count": r["duplicate_rows"],
        "missing_fields": r["missing_values"],
        "major_quality_concerns": r["limitations"],
    } for r in audit_rows]).to_csv(OUT_AUDIT / "dataset_quality_report.csv", index=False, encoding="utf-8")

    audit_md = ["# Dataset Audit", ""]
    for r in audit_rows:
        audit_md.extend([
            f"## {r['filename']}",
            "",
            f"- Format: `{r['format']}`",
            f"- Size: {r['size_bytes']} bytes",
            f"- Status: {r['status']}",
            f"- Rows: {r['rows']}",
            f"- Columns: {r['columns']}",
            f"- Column names: {r['column_names']}",
            f"- Data types: {r['data_types']}",
            f"- Missing values: {r['missing_values'] or 'Not applicable / unavailable'}",
            f"- Duplicate rows: {r['duplicate_rows']}",
            f"- Language coverage: {r['language_coverage']}",
            f"- Potentially useful fields: {r['potential_fields']}",
            f"- Limitations: {r['limitations']}",
            f"- Provenance/licensing: {r['provenance']}",
            f"- Example record: `{r['example_record'][:1000]}`",
            "",
        ])
    (OUT_AUDIT / "dataset_audit.md").write_text("\n".join(audit_md), encoding="utf-8")

    stats = build_phrase_database()
    db_path = OUT_DB / "fashion_vocabulary.db"
    conn = sqlite3.connect(db_path)
    export_csv(conn)

    terms = pd.read_sql_query("SELECT * FROM vocabulary_terms", conn)
    evidence = pd.read_sql_query("SELECT * FROM phrase_evidence", conn)
    variants = pd.read_sql_query("SELECT * FROM vocabulary_variants", conn)
    conn.close()

    layer_counts = terms.groupby("proposed_knowledge_layer").size().reset_index(name="count")
    category_counts = terms.groupby("candidate_category").size().reset_index(name="count")
    layer_category = terms.groupby(["proposed_knowledge_layer", "candidate_category"]).size().reset_index(name="count")
    pd.concat([
        layer_category.assign(distribution_type="knowledge_layer_category"),
        pd.DataFrame([{ "proposed_knowledge_layer": r["proposed_knowledge_layer"],
                        "candidate_category": "", "count": r["count"],
                        "distribution_type": "knowledge_layer"}
                      for r in layer_counts.to_dict("records")]),
        pd.DataFrame([{ "proposed_knowledge_layer": "", "candidate_category": r["candidate_category"],
                        "count": r["count"], "distribution_type": "category"}
                      for r in category_counts.to_dict("records")]),
    ], ignore_index=True).to_csv(OUT_REPORTS / "category_distribution.csv", index=False, encoding="utf-8")

    source_coverage = evidence.groupby("source_dataset").agg(
        evidence_rows=("evidence_id", "count"),
        unique_terms=("term_id", "nunique"),
        contextual_records=("source_record_id", "nunique"),
    ).reset_index()
    source_coverage.to_csv(OUT_EXTRACTION / "source_coverage.csv", index=False, encoding="utf-8")

    multi_context = evidence.groupby("term_id").size()
    stats["phrases_multiple_contexts"] = int((multi_context > 1).sum())
    stats["variant_rows"] = len(variants)

    summary_lines = [
        "# Fashion Vocabulary Extraction Summary",
        "",
        f"- Candidate phrase occurrences: {stats['candidate_phrases']}",
        f"- Unique normalized expressions: {stats['unique_normalized']}",
        f"- Multi-word expressions: {stats['multi_word']}",
        f"- Evidence rows: {stats['evidence_rows']}",
        f"- Terms with multiple contextual evidence rows: {stats['phrases_multiple_contexts']}",
        f"- Vocabulary variant rows: {stats['variant_rows']}",
        "",
        "## Proposed knowledge-layer distribution",
        "",
    ]
    for r in layer_counts.itertuples(index=False):
        summary_lines.append(f"- {r.proposed_knowledge_layer}: {r.count}")
    summary_lines.extend(["", "## Candidate category distribution", ""])
    for r in category_counts.itertuples(index=False):
        summary_lines.append(f"- {r.candidate_category}: {r.count}")
    summary_lines.extend([
        "",
        "## Validation status",
        "",
        "- All database terms have `review_status = pending`; no meaning or approved classification has been assigned.",
        "- A phrase is not approved vocabulary until a human review decision is recorded.",
        "",
        "## Recommended next step",
        "",
        "Review high-frequency and ambiguous candidates, approve or reject categories, then add only evidence-backed validated meanings in a future enrichment phase.",
        "",
    ])
    (OUT_REPORTS / "extraction_summary.md").write_text("\n".join(summary_lines), encoding="utf-8")

    coverage_lines = ["# Source Coverage Report", ""]
    for r in source_coverage.itertuples(index=False):
        coverage_lines.append(
            f"- {r.source_dataset}: {r.evidence_rows} evidence rows, "
            f"{r.unique_terms} unique terms, {r.contextual_records} distinct source records"
        )
    (OUT_REPORTS / "source_coverage_report.md").write_text("\n".join(coverage_lines), encoding="utf-8")

    quality_lines = [
        "# Data Quality and Limitations",
        "",
        "- Source files were not modified or moved.",
        "- Parquet text is derived from review fields and may contain HTML tags and separator-delimited multiple reviews.",
        "- CSV exports contain missing values and duplicate records; duplicate/full-row counts were assessed rather than used to discard rows.",
        "- Encoding defects were observed in the slang and shared datasets; text was read with fallback handling.",
        "- General slang entries are not assumed to be Gen Z or fashion-specific.",
        "- No license metadata was embedded in the inspected source files. Obtain and document permissions or licensing before external redistribution.",
        "- Occurrence counts include every lexicon match found; one evidence row is retained per unique term/source record, preserving traceability without duplicating context.",
        "- Extraction is lexicon and pattern based. It does not infer meaning, sentiment, motivation, or behavioural significance.",
        "",
    ]
    (OUT_REPORTS / "data_quality_and_limitations.md").write_text("\n".join(quality_lines), encoding="utf-8")

    print(f"Created: {db_path}")
    print(f"Unique normalized expressions: {stats['unique_normalized']}")
    print(f"Candidate occurrences: {stats['candidate_phrases']}")
    print(f"Evidence rows: {stats['evidence_rows']}")


if __name__ == "__main__":
    main()
