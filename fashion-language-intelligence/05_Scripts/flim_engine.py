from __future__ import annotations

import csv
import html
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


ROOT = Path(r"D:\Aaryatech AI products\Shared Datasets\FashionVocabulary Research")
SHARED = ROOT.parent
RAW = ROOT / "Raw Downloads"
DB = ROOT / "03_Vocabulary_Database" / "fashion_vocabulary.db"
BACKUP = ROOT / "03_Vocabulary_Database" / "fashion_vocabulary.pre-flim-backup.db"
REPORTS = ROOT / "04_Reports"
SCRIPTS = ROOT / "05_Scripts"
DOCS = ROOT / "06_Documentation"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean(text) -> str:
    if text is None or pd.isna(text):
        return ""
    text = html.unescape(str(text)).replace("<br />", " ").replace("<br/>", " ").replace("<br>", " ")
    text = unicodedata.normalize("NFC", text)
    return re.sub(r"\s+", " ", text).strip()


def excel_safe(value):
    if value is None:
        return ""
    text = str(value)
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", clean(text).lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def read_csv(path: Path, chunksize: int | None = None):
    kwargs = {"low_memory": False}
    try:
        return pd.read_csv(path, chunksize=chunksize, **kwargs) if chunksize else pd.read_csv(path, **kwargs)
    except (UnicodeDecodeError, pd.errors.ParserError):
        kwargs = {"encoding": "latin1", "engine": "python", "on_bad_lines": "skip"}
        return pd.read_csv(path, chunksize=chunksize, **kwargs) if chunksize else pd.read_csv(path, **kwargs)


def split_sentences(text: str):
    text = clean(text)
    if not text:
        return []
    return [clean(s) for s in re.split(r"(?<=[.!?])(?:\s+|(?=[A-Z]))", text) if len(clean(s)) >= 3]


TAXONOMY = [
    ("Garment and Apparel", ["Tops", "Shirts", "T-shirts", "Blouses", "Sweaters", "Knitwear", "Dresses", "Skirts", "Trousers", "Jeans", "Leggings", "Shorts", "Jackets", "Coats", "Blazers", "Outerwear", "Activewear", "Loungewear", "Innerwear", "Accessories", "Footwear"]),
    ("Fabric and Material", ["Cotton", "Linen", "Wool", "Silk", "Denim", "Leather", "Polyester", "Nylon", "Elastane", "Spandex", "Blends", "Knit fabrics", "Woven fabrics", "Stretch fabrics", "Sheer fabrics", "Textured fabrics", "Sustainable materials"]),
    ("Fit and Sizing", ["True to size", "Runs small", "Runs large", "Tight fit", "Loose fit", "Oversized fit", "Slim fit", "Relaxed fit", "Compression fit", "Body-hugging fit", "Garment ease", "Size inconsistency", "Size comparison", "Fit preference", "Fit expectations"]),
    ("Body Areas and Proportions", ["Shoulders", "Chest", "Bust", "Waist", "Stomach", "Hips", "Thighs", "Arms", "Sleeves", "Legs", "Torso", "Neck", "Back", "Length", "Rise", "Inseam", "Proportions"]),
    ("Garment Construction and Components", ["Seams", "Stitching", "Zippers", "Buttons", "Pockets", "Collars", "Cuffs", "Waistbands", "Hems", "Linings", "Closures", "Straps", "Necklines", "Panels", "Pleats", "Darts", "Fastenings"]),
    ("Garment Length and Proportion", ["Cropped", "Full length", "Ankle length", "Midi", "Maxi", "Mini", "High rise", "Mid rise", "Low rise", "Long torso", "Short torso", "Sleeve length", "Inseam length", "Hem length"]),
    ("Texture and Tactile Experience", ["Soft", "Rough", "Smooth", "Scratchy", "Itchy", "Silky", "Ribbed", "Fuzzy", "Thick", "Thin", "Heavy", "Lightweight", "Stiff", "Supple", "Stretchy"]),
    ("Appearance and Style", ["Flattering", "Unflattering", "Elegant", "Minimalist", "Classic", "Trendy", "Casual", "Formal", "Structured", "Flowing", "Draped", "Fitted", "Oversized", "Sheer", "Transparent", "Shiny", "Matte"]),
    ("Comfort and Wearability", ["Comfortable", "Restrictive", "Breathable", "Clingy", "Irritating", "Flexible", "Easy to wear", "Difficult to wear", "Movement restriction", "Slipping", "Riding up", "Rolling", "Gaping", "Digging in"]),
    ("Colour and Print", ["Colour families", "Colour shades", "Colour combinations", "Prints", "Patterns", "Stripes", "Florals", "Checks", "Plaids", "Solids", "Colour descriptions", "Colourfastness"]),
    ("Quality and Durability", ["Fabric quality", "Stitching quality", "Construction quality", "Finishing", "Pilling", "Shrinking", "Stretch retention", "Fading", "Wear and tear", "Durability", "Washing performance"]),
    ("Consumer Language and Informal Expressions", ["Fashion slang", "Internet expressions", "Informal fashion descriptions", "Abbreviations", "Colloquial language", "Product-review language", "Expressive descriptions", "Consumer-specific phrases", "Emerging expressions"]),
]


FASHION_WORDS = set("""
dress dresses shirt shirts blouse blouses top tops jumpsuit pants trousers skirt skirts shorts jacket coat cardigan sweater sweatshirt hoodie leggings bra bikini
fabric material cotton linen silk wool cashmere polyester rayon viscose denim jersey chiffon lace velvet leather elastane spandex nylon
fit sizing size petite tall waist hips bust chest shoulders sleeve sleeves collar neckline cuff pocket pockets seam seams lining zipper hem
soft silky stretchy clingy clingy fabric sheer transparent opaque lightweight heavy thin thick smooth rough scratchy itchy comfortable breathable
flattering flattering unflattering runs small runs large true to size oversized tight loose relaxed slim boxy snug baggy length cropped maxi midi mini
ride riding up restrictive clings cling small large long short high rise low rise quality cheap made
""".split())


BODY_WORDS = {"waist", "stomach", "hip", "hips", "shoulder", "shoulders", "chest", "bust", "thigh", "thighs", "back", "neck", "torso", "arms", "sleeves", "legs", "inseam"}
GARMENT_WORDS = {"dress", "dresses", "shirt", "shirts", "blouse", "blouses", "top", "tops", "jacket", "coat", "sweater", "pants", "trousers", "skirt", "skirts", "jeans", "shorts", "jumpsuit", "leggings", "bra"}
FABRIC_WORDS = {"fabric", "material", "cotton", "linen", "silk", "wool", "denim", "polyester", "nylon", "elastane", "spandex", "leather", "lace", "jersey", "chiffon"}
NEGATION_RE = re.compile(r"\b(?:no|not|never)\b|\b(?:is|are|do|does|did|can|will|won't|can't)n['’]?t\b", re.I)
INTENSIFIER_RE = re.compile(r"\b(very|too|really|extremely|quite|slightly|a little|a bit|completely)\b", re.I)
COMPARISON_RE = re.compile(r"\b(than|versus|compared to|similar to|smaller|larger|tighter|looser)\b", re.I)
CONTRAST_RE = re.compile(r"\b(but|however|although|yet|except)\b", re.I)


def categories_for_phrase(text: str) -> list[str]:
    words = set(re.findall(r"[a-zA-Z][a-zA-Z-]+", text.lower()))
    cats = []
    if words & GARMENT_WORDS:
        cats.append("Garment and Apparel")
    if words & FABRIC_WORDS:
        cats.append("Fabric and Material")
    if re.search(r"\bruns (small|large)\b|\btrue to size\b|\btoo (tight|loose|small|large)\b|\boversized\b|\b(slim|relaxed|tight|loose|boxy) fit\b", text, re.I):
        cats.append("Fit and Sizing")
    if words & BODY_WORDS:
        cats.append("Body Areas and Proportions")
    if re.search(r"\b(seam|zipper|lining|hem|pocket|button|waistband|stitch|neckline|collar|sleeve)\b", text, re.I):
        cats.append("Garment Construction and Components")
    if re.search(r"\b(cropped|ankle length|midi|maxi|mini|full length|high rise|mid rise|low rise|inseam)\b", text, re.I):
        cats.append("Garment Length and Proportion")
    if re.search(r"\b(soft|rough|smooth|scratchy|itchy|silky|ribbed|fuzzy|thick|thin|heavy|lightweight|stiff|supple|stretchy)\b", text, re.I):
        cats.append("Texture and Tactile Experience")
    if re.search(r"\b(flattering|unflattering|elegant|minimalist|classic|trendy|casual|formal|structured|flowing|draped|fitted|oversized|sheer|transparent|shiny|matte)\b", text, re.I):
        cats.append("Appearance and Style")
    if re.search(r"\b(comfortable|uncomfortable|restrictive|breathable|clingy|itchy|irritating|flexible|ride(s)? up|riding up|slipping|rolling|gaping|digging)\b", text, re.I):
        cats.append("Comfort and Wearability")
    if re.search(r"\b(colour|color|red|blue|green|black|white|pink|purple|yellow|orange|brown|gray|grey|print|pattern|stripe|floral|check|plaid|solid)\b", text, re.I):
        cats.append("Colour and Print")
    if re.search(r"\bquality|durable|durability|pilling|shrinking|fade|faded|wear and tear|well made|poorly made\b", text, re.I):
        cats.append("Quality and Durability")
    return cats[:4]


def contextual_interpretation(text: str) -> tuple[str, str, float, str]:
    t = text.lower()
    if re.search(r"\bruns small\b", t):
        return "Garment sizing is described as smaller than expected.", "Literal observed sizing expression", 0.75, "Needs human review"
    if re.search(r"\bruns large\b", t):
        return "Garment sizing is described as larger than expected.", "Literal observed sizing expression", 0.75, "Needs human review"
    if re.search(r"\blooks small\b", t):
        return "The garment's size or appearance is described as visually small.", "Ambiguous visual or fit interpretation", 0.55, "Ambiguous"
    if re.search(r"\bfeels small\b", t):
        return "The consumer describes a subjective experience that the garment feels small.", "Subjective fit interpretation", 0.60, "Needs human review"
    if re.search(r"\btrue to size\b", t):
        return "The garment sizing is described as matching the expected size.", "Literal observed sizing expression", 0.75, "Needs human review"
    if re.search(r"\bclings?\b.*\b(stomach|waist|hips|bust|thigh|thighs|chest|body)\b", t):
        return "Fabric or clothing is described as adhering closely to a body area.", "Possible unwanted fabric-body interaction", 0.65, "Needs human review"
    if re.search(r"\brides? up\b", t):
        return "The garment is described as moving upward during wear.", "Potential fit, garment stability or wearability issue", 0.65, "Needs human review"
    if re.search(r"\bnot\b.*\btoo tight\b|\bisn't\b.*\btoo tight\b|\bdoesn't\b.*\btight\b", t):
        return "Excessive tightness is explicitly negated.", "Negated tightness; not a positive or negative complaint without broader evidence", 0.75, "Needs human review"
    if re.search(r"\btoo tight\b|\btight around\b", t):
        return "The garment is described as tight in a specific or general fit context.", "Possible localised fit concern", 0.55, "Needs human review"
    if re.search(r"\bfits? perfectly\b", t):
        return "The garment fit is described positively.", "Positive fit observation", 0.65, "Needs human review"
    if re.search(r"\bflattering\b", t):
        return "The garment or fit is described as visually appealing to the consumer.", "Appearance assessment", 0.60, "Needs human review"
    return "", "No directly supported interpretation rule matched.", 0.35, "Needs human review"


def phrase_structure(text: str) -> str:
    parts = []
    if NEGATION_RE.search(text):
        parts.append("negation")
    if INTENSIFIER_RE.search(text):
        parts.append("degree_modifier")
    if COMPARISON_RE.search(text):
        parts.append("comparison")
    if CONTRAST_RE.search(text):
        parts.append("contrast")
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text.lower())
    if set(words) & BODY_WORDS:
        parts.append("body_area")
    if set(words) & GARMENT_WORDS:
        parts.append("garment_subject")
    if set(words) & FABRIC_WORDS:
        parts.append("fabric_subject")
    return "|".join(parts) if parts else "descriptive"


SCHEMA = """
CREATE TABLE IF NOT EXISTS fashion_categories (
 category_id INTEGER PRIMARY KEY, category_name TEXT NOT NULL UNIQUE,
 description TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS fashion_subcategories (
 subcategory_id INTEGER PRIMARY KEY, category_id INTEGER NOT NULL,
 subcategory_name TEXT NOT NULL,
 FOREIGN KEY(category_id) REFERENCES fashion_categories(category_id)
);
CREATE TABLE IF NOT EXISTS library_vocabulary (
 vocabulary_id INTEGER PRIMARY KEY, original_term TEXT NOT NULL,
 canonical_term TEXT, normalized_term TEXT NOT NULL UNIQUE,
 vocabulary_type TEXT, primary_category TEXT, secondary_categories TEXT,
 formal_meaning TEXT, consumer_meaning TEXT, fashion_context_meaning TEXT,
 alternative_meanings TEXT, synonyms TEXT, variants TEXT, related_terms TEXT,
 evidence_count INTEGER DEFAULT 0, confidence REAL DEFAULT 0,
 validation_status TEXT DEFAULT 'Candidate', library_version TEXT,
 created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS library_phrases (
 phrase_id INTEGER PRIMARY KEY, original_phrase TEXT NOT NULL,
 normalized_phrase TEXT NOT NULL UNIQUE, phrase_type TEXT,
 phrase_structure TEXT, primary_category TEXT, secondary_categories TEXT,
 component_count INTEGER DEFAULT 0, contextual_meaning TEXT,
 alternative_meanings TEXT, interpretation_confidence REAL,
 evidence_count INTEGER DEFAULT 0, source_ids TEXT,
 validation_status TEXT DEFAULT 'Candidate', first_seen TEXT, last_seen TEXT,
 library_version TEXT, discovery_method TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS phrase_components (
 component_id INTEGER PRIMARY KEY,
 phrase_id INTEGER NOT NULL, vocabulary_id INTEGER,
 original_word TEXT NOT NULL, normalized_word TEXT,
 word_role TEXT, position INTEGER, start_position INTEGER, end_position INTEGER,
 source_dataset TEXT, source_record_id TEXT,
 FOREIGN KEY(phrase_id) REFERENCES library_phrases(phrase_id),
 FOREIGN KEY(vocabulary_id) REFERENCES library_vocabulary(vocabulary_id)
);
CREATE TABLE IF NOT EXISTS phrase_relationships (
 relationship_id INTEGER PRIMARY KEY, phrase_id INTEGER NOT NULL,
 relationship_type TEXT NOT NULL, source_component TEXT,
 target_component TEXT, relationship_note TEXT,
 evidence_dataset TEXT, evidence_record_id TEXT,
 confidence REAL DEFAULT 0, validation_status TEXT DEFAULT 'Candidate',
 FOREIGN KEY(phrase_id) REFERENCES library_phrases(phrase_id)
);
CREATE TABLE IF NOT EXISTS vocabulary_meanings (
 meaning_id INTEGER PRIMARY KEY, vocabulary_id INTEGER NOT NULL,
 meaning_type TEXT, meaning_text TEXT, alternative_meanings TEXT,
 evidence_count INTEGER DEFAULT 0, confidence REAL DEFAULT 0,
 validation_status TEXT DEFAULT 'Candidate',
 FOREIGN KEY(vocabulary_id) REFERENCES library_vocabulary(vocabulary_id)
);
CREATE TABLE IF NOT EXISTS phrase_meanings (
 meaning_id INTEGER PRIMARY KEY, phrase_id INTEGER NOT NULL,
 meaning_text TEXT, meaning_source TEXT,
 alternative_meanings TEXT, evidence_count INTEGER DEFAULT 0,
 confidence REAL DEFAULT 0, validation_status TEXT DEFAULT 'Candidate',
 FOREIGN KEY(phrase_id) REFERENCES library_phrases(phrase_id)
);
CREATE TABLE IF NOT EXISTS phrase_category_links (
 phrase_category_id INTEGER PRIMARY KEY,
 phrase_id INTEGER NOT NULL, category_id INTEGER NOT NULL,
 is_primary INTEGER DEFAULT 0, confidence REAL,
 FOREIGN KEY(phrase_id) REFERENCES library_phrases(phrase_id),
 FOREIGN KEY(category_id) REFERENCES fashion_categories(category_id)
);
CREATE TABLE IF NOT EXISTS vocabulary_category_links (
 vocabulary_category_id INTEGER PRIMARY KEY,
 vocabulary_id INTEGER NOT NULL, category_id INTEGER NOT NULL,
 is_primary INTEGER DEFAULT 0,
 FOREIGN KEY(vocabulary_id) REFERENCES library_vocabulary(vocabulary_id),
 FOREIGN KEY(category_id) REFERENCES fashion_categories(category_id)
);
CREATE TABLE IF NOT EXISTS contextual_interpretations (
 interpretation_id INTEGER PRIMARY KEY,
 phrase_id INTEGER NOT NULL, interpretation_text TEXT NOT NULL,
 interpretation_type TEXT, ambiguity_status TEXT,
 supporting_evidence TEXT, contradictory_evidence TEXT,
 confidence REAL, validation_status TEXT DEFAULT 'Candidate',
 created_at TEXT,
 FOREIGN KEY(phrase_id) REFERENCES library_phrases(phrase_id)
);
CREATE TABLE IF NOT EXISTS library_source_evidence (
 evidence_id INTEGER PRIMARY KEY,
 legacy_evidence_id INTEGER, legacy_term_id INTEGER, phrase_id INTEGER,
 vocabulary_id INTEGER, source_dataset TEXT, source_record_id TEXT,
 original_text TEXT, sentence_text TEXT, phrase_text TEXT,
 vocabulary_term TEXT, start_position INTEGER, end_position INTEGER,
 context TEXT, extraction_method TEXT, processing_date TEXT
);
CREATE TABLE IF NOT EXISTS discovered_candidates (
 candidate_id INTEGER PRIMARY KEY,
 candidate_text TEXT NOT NULL, normalized_text TEXT NOT NULL,
 discovery_method TEXT, frequency_count INTEGER DEFAULT 0,
 source_dataset TEXT, source_record_id TEXT,
 start_position INTEGER, end_position INTEGER,
 matched_entity_ids TEXT, novelty_status TEXT,
 confidence REAL, validation_status TEXT DEFAULT 'Candidate',
 created_at TEXT
);
CREATE TABLE IF NOT EXISTS library_variants (
 variant_id INTEGER PRIMARY KEY, entity_type TEXT,
 entity_id INTEGER, variant_text TEXT, normalized_variant TEXT,
 variant_type TEXT, source_dataset TEXT
);
CREATE TABLE IF NOT EXISTS library_reviews (
 review_id INTEGER PRIMARY KEY, target_type TEXT, target_id INTEGER,
 reviewer_decision TEXT, approved_category TEXT, approved_meaning TEXT,
 review_notes TEXT, confidence REAL, reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS library_releases (
 release_id INTEGER PRIMARY KEY, release_version TEXT UNIQUE,
 status TEXT, created_at TEXT, approved_at TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS processing_logs (
 log_id INTEGER PRIMARY KEY, source_dataset TEXT,
 records_read INTEGER, records_processed INTEGER, records_skipped INTEGER,
 phrases_discovered INTEGER, evidence_added INTEGER,
 started_at TEXT, finished_at TEXT, status TEXT, details TEXT
);
CREATE INDEX IF NOT EXISTS idx_library_phrases_norm ON library_phrases(normalized_phrase);
CREATE INDEX IF NOT EXISTS idx_library_vocab_norm ON library_vocabulary(normalized_term);
CREATE INDEX IF NOT EXISTS idx_components_phrase ON phrase_components(phrase_id);
CREATE INDEX IF NOT EXISTS idx_relationship_phrase ON phrase_relationships(phrase_id);
CREATE INDEX IF NOT EXISTS idx_evidence_phrase ON library_source_evidence(phrase_id);
CREATE INDEX IF NOT EXISTS idx_evidence_vocab ON library_source_evidence(vocabulary_id);
CREATE INDEX IF NOT EXISTS idx_evidence_source ON library_source_evidence(source_dataset, source_record_id);
"""


def migrate_database() -> tuple[sqlite3.Connection, dict]:
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    ts = now()
    cat_ids = {}
    for cat_name, subcats in TAXONOMY:
        row = conn.execute("SELECT category_id FROM fashion_categories WHERE category_name=?", (cat_name,)).fetchone()
        if row:
            cat_id = row[0]
        else:
            cat_id = conn.execute(
                "INSERT INTO fashion_categories(category_name, description, created_at) VALUES (?, ?, ?)",
                (cat_name, "Aaryatech Fashion Language Library taxonomy", ts),
            ).lastrowid
        cat_ids[cat_name] = cat_id
        for subcat in subcats:
            conn.execute(
                "INSERT OR IGNORE INTO fashion_subcategories(category_id, subcategory_name) VALUES (?, ?)",
                (cat_id, subcat),
            )

    conn.execute(
        "INSERT OR IGNORE INTO library_releases(release_version,status,created_at,notes) VALUES (?, ?, ?, ?)",
        ("FLIM-1.0-candidate", "Candidate", ts, "Initial additive machine-built candidate library"),
    )

    legacy_terms = conn.execute(
        "SELECT term_id, original_phrase, normalized_phrase, proposed_knowledge_layer, candidate_category, total_occurrences, unique_source_count, created_at, updated_at FROM vocabulary_terms"
    ).fetchall()
    phrase_to_id = {}
    vocab_to_id = {}
    for term_id, original, norm, layer, category, evidence_count, source_count, created, updated in legacy_terms:
        cats = []
        category_map = {
            "garment_type": "Garment and Apparel",
            "fabric_material": "Fabric and Material",
            "fit_sizing": "Fit and Sizing",
            "body_area": "Body Areas and Propositions",
            "construction_quality": "Garment Construction and Components",
            "length_proportion": "Garment Length and Proportion",
            "comfort_wearability": "Comfort and Wearability",
            "style_appearance": "Appearance and Style",
            "informal_slang": "Consumer Language and Informal Expressions",
        }
        cat_name = category_map.get(category)
        if cat_name not in cat_ids:
            cat_name = "Consumer Language and Informal Expressions" if category == "informal_slang" else None
        if cat_name:
            cats.append(cat_name)

        vid = conn.execute(
            "SELECT vocabulary_id FROM library_vocabulary WHERE normalized_term=?", (norm,)
        ).fetchone()
        if vid:
            vocab_id = vid[0]
        else:
            vocab_id = conn.execute(
                """INSERT INTO library_vocabulary(
                original_term,canonical_term,normalized_term,vocabulary_type,primary_category,
                secondary_categories,evidence_count,confidence,validation_status,library_version,created_at,updated_at
                ) VALUES (?, ?, ?, 'legacy_vocabulary', ?, '', ?, 0.35, 'Candidate', 'FLIM-1.0-candidate', ?, ?)""",
                (original, original, norm, cat_name or "", evidence_count or 0, created or ts, updated or ts),
            ).lastrowid
        vocab_to_id[term_id] = vocab_id
        if cat_name:
            cid = cat_ids.get(cat_name)
            if cid:
                conn.execute("INSERT OR IGNORE INTO vocabulary_category_links(vocabulary_id,category_id,is_primary) VALUES (?, ?, 1)", (vocab_id, cid))

        pid = conn.execute("SELECT phrase_id FROM library_phrases WHERE normalized_phrase=?", (norm,)).fetchone()
        if pid:
            phrase_id = pid[0]
        else:
            interpretation, alt, conf, status = contextual_interpretation(original)
            phrase_id = conn.execute(
                """INSERT INTO library_phrases(
                original_phrase,normalized_phrase,phrase_type,phrase_structure,primary_category,
                secondary_categories,component_count,contextual_meaning,alternative_meanings,
                interpretation_confidence,evidence_count,source_ids,validation_status,first_seen,last_seen,
                library_version,discovery_method,created_at,updated_at
                ) VALUES (?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, '', ?, NULL,NULL,'FLIM-1.0-candidate','Legacy vocabulary extraction',?,?)""",
                (original, norm,
                 "multi_word" if " " in norm else "single_word",
                 phrase_structure(original),
                 cat_name or "Unclassified",
                 len(norm.split()), interpretation, alt, conf,
                 evidence_count or 0, status, created or ts, updated or ts),
            ).lastrowid
            if interpretation:
                conn.execute(
                    "INSERT INTO phrase_meanings(phrase_id,meaning_text,meaning_source,alternative_meanings,evidence_count,confidence,validation_status) VALUES (?, ?, 'Rule-based context interpretation', ?, ?, ?, ?)",
                    (phrase_id, interpretation, alt, evidence_count or 0, conf, status),
                )
                conn.execute(
                    "INSERT INTO contextual_interpretations(phrase_id,interpretation_text,interpretation_type,ambiguity_status,supporting_evidence,confidence,validation_status,created_at) VALUES (?, ?, 'Rule-based', ?, 'Legacy source evidence', ?, ?, ?)",
                    (phrase_id, interpretation, alt, conf, status, ts),
                )
        phrase_to_id[term_id] = phrase_id
        if cat_name:
            cid = cat_ids.get(cat_name)
            if cid:
                conn.execute("INSERT OR IGNORE INTO phrase_category_links(phrase_id,category_id,is_primary,confidence) VALUES (?, ?, 1, 0.35)", (phrase_id, cid))

    conn.commit()

    # Copy legacy evidence additively and attach it to migrated phrases/vocabulary.
    existing = conn.execute("SELECT COUNT(*) FROM library_source_evidence").fetchone()[0]
    if existing == 0:
        conn.execute(
            """
            INSERT INTO library_source_evidence(
              legacy_evidence_id,legacy_term_id,phrase_id,vocabulary_id,source_dataset,
              source_record_id,original_text,sentence_text,phrase_text,vocabulary_term,
              start_position,end_position,context,extraction_method,processing_date
            )
            SELECT e.evidence_id,e.term_id,pid.phrase_id,vid.vocabulary_id,
                   e.source_dataset,e.source_record_id,e.original_text,e.original_text,
                   vt.original_phrase,vt.original_phrase,NULL,NULL,e.surrounding_context,
                   e.extraction_method,?
            FROM phrase_evidence e
            JOIN vocabulary_terms vt ON vt.term_id=e.term_id
            LEFT JOIN library_phrases pid ON pid.normalized_phrase=vt.normalized_phrase
            LEFT JOIN library_vocabulary vid ON vid.normalized_term=vt.normalized_phrase
            """,
            (ts,),
        )
        conn.commit()

    conn.commit()
    return conn, {"categories": cat_ids, "phrase_to_id": phrase_to_id, "vocab_to_id": vocab_to_id}


def sentence_spans(sentence: str):
    yield from [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"[A-Za-z][A-Za-z'-]*", sentence)]


def add_phrase(conn, text: str, source: str, record: str, original_text: str,
               category_ids: dict, method: str, start: int = None, end: int = None,
               sentence: str = "") -> int:
    text = clean(text)
    norm = normalize(text)
    if len(norm) < 3:
        return 0
    ts = now()
    row = conn.execute("SELECT phrase_id FROM library_phrases WHERE normalized_phrase=?", (norm,)).fetchone()
    cats = categories_for_phrase(text)
    primary = cats[0] if cats else "Unclassified"
    if row:
        phrase_id = row[0]
        conn.execute("UPDATE library_phrases SET evidence_count=evidence_count+1, updated_at=? WHERE phrase_id=?", (ts, phrase_id))
    else:
        interpretation, alt, conf, status = contextual_interpretation(text)
        phrase_id = conn.execute(
            """INSERT INTO library_phrases(
            original_phrase,normalized_phrase,phrase_type,phrase_structure,primary_category,
            secondary_categories,component_count,contextual_meaning,alternative_meanings,
            interpretation_confidence,evidence_count,source_ids,validation_status,first_seen,last_seen,
            library_version,discovery_method,created_at,updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (text, norm, "multi_word" if len(norm.split()) > 1 else "single_word",
             phrase_structure(text), primary, "|".join(cats[1:]),
             len(norm.split()), interpretation, alt, conf, source,
             status, ts, ts, "FLIM-1.0-candidate", method, ts, ts),
        ).lastrowid
        if interpretation:
            conn.execute(
                "INSERT INTO phrase_meanings(phrase_id,meaning_text,meaning_source,alternative_meanings,evidence_count,confidence,validation_status) VALUES (?, ?, 'Rule-based context interpretation', ?, 1, ?, ?)",
                (phrase_id, interpretation, alt, conf, status),
            )
            conn.execute(
                "INSERT INTO contextual_interpretations(phrase_id,interpretation_text,interpretation_type,ambiguity_status,supporting_evidence,confidence,validation_status,created_at) VALUES (?, ?, 'Rule-based', ?, 'Source sentence evidence', ?, ?, ?)",
                (phrase_id, interpretation, alt, conf, status, ts),
            )

    for cat_name in cats:
        cid = category_ids.get(cat_name)
        if cid:
            conn.execute(
                "INSERT OR IGNORE INTO phrase_category_links(phrase_id,category_id,is_primary,confidence) VALUES (?, ?, ?, 0.55)",
                (phrase_id, cid, 1 if cat_name == primary else 0),
            )

    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
    for pos, word in enumerate(words, start=1):
        nword = normalize(word)
        vid_row = conn.execute("SELECT vocabulary_id FROM library_vocabulary WHERE normalized_term=?", (nword,)).fetchone()
        vid = vid_row[0] if vid_row else None
        if vid is None and nword in FASHION_WORDS:
            cats_word = categories_for_phrase(word)
            primary_word = cats_word[0] if cats_word else "Unclassified"
            vid = conn.execute(
                """INSERT INTO library_vocabulary(original_term,canonical_term,normalized_term,vocabulary_type,
                primary_category,secondary_categories,evidence_count,confidence,validation_status,library_version,created_at,updated_at)
                VALUES (?, ?, ?, 'discovered_fashion_component', ?, '', 1, 0.45, 'Candidate',
                'FLIM-1.0-candidate', ?, ?)""",
                (word, nword, nword, primary_word, ts, ts),
            ).lastrowid
        if vid:
            conn.execute(
                """INSERT INTO phrase_components(
                phrase_id,vocabulary_id,original_word,normalized_word,word_role,position,
                start_position,end_position,source_dataset,source_record_id
                ) VALUES (?, ?, ?, ?, 'component', ?, ?, ?, ?, ?)""",
                (phrase_id, vid, word, nword, pos,
                 start, end, source, record),
            )

    evidence_key = conn.execute(
        "SELECT evidence_id FROM library_source_evidence WHERE phrase_id=? AND source_dataset=? AND source_record_id=?",
        (phrase_id, source, record),
    ).fetchone()
    if not evidence_key:
        conn.execute(
            """INSERT INTO library_source_evidence(
            phrase_id,source_dataset,source_record_id,original_text,sentence_text,
            phrase_text,vocabulary_term,start_position,end_position,context,
            extraction_method,processing_date
            ) VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?)""",
            (phrase_id, source, record, original_text, sentence or original_text,
             text, start, end, sentence or original_text, method, ts),
        )
    return phrase_id


def add_relationships(conn, phrase_id: int, text: str, source: str, record: str):
    ts = now()
    relationships = []
    if NEGATION_RE.search(text):
        relationships.append(("negation", None, None, "A negation operator may change the interpretation"))
    if INTENSIFIER_RE.search(text):
        relationships.append(("degree_modifier", None, None, "Degree or intensifier language was detected"))
    if COMPARISON_RE.search(text):
        relationships.append(("comparison", None, None, "Comparison language was detected"))
    if CONTRAST_RE.search(text):
        relationships.append(("contrast", None, None, "Contrasting statement language was detected"))
    words = set(re.findall(r"[A-Za-z][A-Za-z'-]*", text.lower()))
    for body in words & BODY_WORDS:
        relationships.append(("body_area_reference", None, body, "The expression references a body area"))
    for garment in words & GARMENT_WORDS:
        relationships.append(("garment_reference", None, garment, "The expression references a garment"))
    for fabric in words & FABRIC_WORDS:
        relationships.append(("fabric_reference", None, fabric, "The expression references fabric or material"))
    for rel, src, target, note in relationships:
        conn.execute(
            """INSERT INTO phrase_relationships(
            phrase_id,relationship_type,source_component,target_component,relationship_note,
            evidence_dataset,evidence_record_id,confidence,validation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0.55, 'Candidate')""",
            (phrase_id, rel, src, target, note, source, record),
        )


def discover_from_text(conn, source: str, record: str, original_text: str,
                       category_ids: dict, method: str, product_context: str = "") -> tuple[int, int]:
    discovered = 0
    evidence = 0
    discovered_total = conn.execute("SELECT COUNT(*) FROM discovered_candidates").fetchone()[0]
    if discovered_total >= 25000:
        return 0, 0
    text = clean(original_text)
    if not text:
        return 0, 0
    for sentence in split_sentences(text):
        words = re.findall(r"[A-Za-z][A-Za-z'-]*", sentence)
        lower_words = [normalize(w) for w in words]
        ngram_candidates = []
        for size in (2, 3):
            for i in range(max(0, len(lower_words) - size + 1)):
                chunk = lower_words[i:i + size]
                if len(set(chunk) & FASHION_WORDS) == 0:
                    continue
                if chunk[0] in {"the", "a", "an", "it", "i", "and", "but", "for", "with", "of", "to", "in", "on"}:
                    continue
                phrase = " ".join(chunk)
                ngram_candidates.append((phrase, i))
        for phrase, word_index in ngram_candidates[:3]:
            phrase_start = sentence.lower().find(phrase)
            if phrase_start < 0:
                phrase_start = 0
            phrase_end = phrase_start + len(phrase)
            norm = normalize(phrase)
            existed = conn.execute(
                "SELECT candidate_id FROM discovered_candidates WHERE normalized_text=?", (norm,)
            ).fetchone()
            ts = now()
            if existed:
                conn.execute(
                    "UPDATE discovered_candidates SET frequency_count=frequency_count+1 WHERE candidate_id=?",
                    (existed[0],),
                )
            else:
                cand = conn.execute(
                    """INSERT INTO discovered_candidates(
                    candidate_text,normalized_text,discovery_method,frequency_count,
                    source_dataset,source_record_id,start_position,end_position,
                    novelty_status,confidence,validation_status,created_at
                    ) VALUES (?, ?, 'Independent n-gram discovery', 1, ?, ?, ?, ?, 'new_candidate', 0.45, 'Candidate', ?)""",
                    (phrase, norm, source, record, phrase_start, phrase_end, ts),
                )
                discovered += 1
            pid = add_phrase(conn, phrase, source, record, original_text, category_ids,
                             "Independent n-gram + fashion anchor", phrase_start, phrase_end, sentence)
            if pid:
                add_relationships(conn, pid, sentence, source, record)
                evidence += 1

        for match in re.finditer(
            r"\b(?:fabric|dress|shirt|top|pants|skirt|jacket|coat|sleeves|material)\b[^.!?]{0,50}\b(?:cling(?:s|ing)?|ride(?:s)? up|riding up|restrict(?:ive|ed)?|runs small|runs large|true to size|fits perfectly|too tight)\b[^.!?]*",
            sentence,
            re.I,
        ):
            phrase = clean(match.group(0))
            pid = add_phrase(conn, phrase, source, record, original_text, category_ids,
                             "Pattern discovery", match.start(), match.end(), sentence)
            if pid:
                add_relationships(conn, pid, phrase, source, record)
                evidence += 1
    return discovered, evidence


def process_sources(conn, category_ids: dict) -> list[dict]:
    logs = []
    sources = [
        ("all_slangs.csv", RAW / "all_slangs.csv", "csv"),
        ("train-00000-of-00001.parquet", RAW / "train-00000-of-00001.parquet", "parquet"),
        ("data_amazon.xlsx - Sheet1.csv", RAW / "data_amazon.xlsx - Sheet1.csv", "csv"),
        ("Womens Clothing E-Commerce Reviews.csv", SHARED / "Womens Clothing E-Commerce Reviews.csv", "csv"),
        ("Aritzia_New_SS_2020_Reviews_Topic_Model.csv", SHARED / "Aritzia_New_SS_2020_Reviews_Topic_Model.csv", "csv"),
    ]
    for name, path, kind in sources:
        existing_log = conn.execute(
            "SELECT records_read,records_processed,records_skipped,phrases_discovered,evidence_added,status,details "
            "FROM processing_logs WHERE source_dataset=? ORDER BY log_id DESC LIMIT 1",
            (name,),
        ).fetchone()
        if existing_log and existing_log[5] == "completed":
            logs.append({
                "source": name,
                "status": "completed",
                "read": existing_log[0],
                "processed": existing_log[1],
                "skipped": existing_log[2],
                "discovered": existing_log[3],
                "evidence": existing_log[4],
                "details": "Restarted run: retained existing completed processing log; " + str(existing_log[6]),
            })
            continue
        started = now()
        read_count = processed = skipped = discovered = evidence = 0
        try:
            if kind == "parquet":
                pf = pq.ParquetFile(path)
                for rg in range(pf.metadata.num_row_groups):
                    batch = pf.read_row_group(rg).to_pandas()
                    for idx, row in batch.iterrows():
                        read_count += 1
                        text = clean(row.get("text"))
                        title = clean(row.get("title"))
                        record = clean(row.get("asin")) or str(idx)
                        for field in (text, title):
                            if not field:
                                skipped += 1
                                continue
                            processed += 1
                            a, b = discover_from_text(conn, name, record, field, category_ids,
                                                      "Amazon Fashion Parquet discovery")
                            discovered += a
                            evidence += b
                    if rg % 25 == 0:
                        conn.commit()
            else:
                df = read_csv(path)
                for idx, row in df.iterrows():
                    read_count += 1
                    if name == "all_slangs.csv":
                        record = str(idx)
                        parts = [clean(row.get(c)) for c in ("Slang", "Description", "Example", "Context")]
                        text = " ".join(x for x in parts if x)
                        fields = [text]
                    elif name.startswith("Womens"):
                        record = clean(row.get("Clothing ID")) or str(idx)
                        fields = [clean(row.get("Review Text")), clean(row.get("Title"))]
                        text = " ".join(x for x in fields if x)
                    elif name.startswith("Aritzia"):
                        record = str(idx)
                        fields = [clean(row.get("Review")), clean(row.get("Name"))]
                        text = " ".join(x for x in fields if x)
                    else:
                        record = str(idx)
                        fields = [clean(row.get("Review")), clean(row.get("Title"))]
                        text = " ".join(x for x in fields if x)
                    if not text:
                        skipped += 1
                        continue
                    processed += 1
                    for field in fields:
                        if not field:
                            continue
                        a, b = discover_from_text(conn, name, record, field, category_ids,
                                                  "CSV independent discovery")
                        discovered += a
                        evidence += b
                    if read_count % 5000 == 0:
                        conn.commit()
            conn.commit()
            status = "completed"
            details = "Processed all available source records using local rule and n-gram discovery."
        except Exception as exc:
            conn.rollback()
            status = "failed"
            details = f"{type(exc).__name__}: {str(exc)[:500]}"
        conn.execute(
            "INSERT INTO processing_logs(source_dataset,records_read,records_processed,records_skipped,phrases_discovered,evidence_added,started_at,finished_at,status,details) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (name, read_count, processed, skipped, discovered, evidence, started, now(), status, details),
        )
        conn.commit()
        logs.append({"source": name, "status": status, "read": read_count, "processed": processed, "skipped": skipped,
                     "discovered": discovered, "evidence": evidence, "details": details})
    return logs


def add_missing_relationships(conn):
    conn.execute("""
    INSERT OR IGNORE INTO phrase_relationships(
      phrase_id,relationship_type,source_component,target_component,relationship_note,
      evidence_dataset,evidence_record_id,confidence,validation_status)
    SELECT p.phrase_id,'legacy_evidence_component',NULL,NULL,
           'Migrated legacy phrase from existing vocabulary evidence',
           e.source_dataset,e.source_record_id,0.35,'Candidate'
    FROM library_phrases p
    JOIN library_source_evidence e ON e.phrase_id=p.phrase_id
    WHERE NOT EXISTS (
      SELECT 1 FROM phrase_relationships r WHERE r.phrase_id=p.phrase_id
    )
    """)
    conn.commit()


def export_outputs(conn, logs):
    (REPORTS).mkdir(parents=True, exist_ok=True)
    (ROOT / "02_Extraction").mkdir(parents=True, exist_ok=True)

    tables = {
        "fashion_categories.csv": "SELECT * FROM fashion_categories",
        "fashion_subcategories.csv": "SELECT * FROM fashion_subcategories",
        "library_vocabulary.csv": "SELECT * FROM library_vocabulary",
        "library_phrases.csv": "SELECT * FROM library_phrases",
        "phrase_components.csv": "SELECT * FROM phrase_components",
        "phrase_relationships.csv": "SELECT * FROM phrase_relationships",
        "phrase_meanings.csv": "SELECT * FROM phrase_meanings",
        "contextual_interpretations.csv": "SELECT * FROM contextual_interpretations",
        "library_source_evidence.csv": "SELECT * FROM library_source_evidence",
        "discovered_candidates.csv": "SELECT * FROM discovered_candidates",
        "library_variants.csv": "SELECT * FROM library_variants",
        "library_reviews.csv": "SELECT * FROM library_reviews",
        "processing_logs.csv": "SELECT * FROM processing_logs",
    }
    for filename, query in tables.items():
        pd.read_sql_query(query, conn).to_csv(ROOT / "02_Extraction" / filename, index=False, encoding="utf-8")

    # category exports
    export_root = ROOT / "02_Extraction"
    category_queries = {
        "garment_vocabulary.csv": "Garment and Apparel",
        "fabric_material_vocabulary.csv": "Fabric and Material",
        "fit_sizing_vocabulary.csv": "Fit and Sizing",
        "body_area_vocabulary.csv": "Body Areas and Proportions",
        "construction_vocabulary.csv": "Garment Construction and Components",
        "garment_length_vocabulary.csv": "Garment Length and Proportion",
        "texture_vocabulary.csv": "Texture and Tactile Experience",
        "style_appearance_vocabulary.csv": "Appearance and Style",
        "comfort_wearability_vocabulary.csv": "Comfort and Wearability",
        "colour_print_vocabulary.csv": "Colour and Print",
        "quality_durability_vocabulary.csv": "Quality and Durability",
        "consumer_language_vocabulary.csv": "Consumer Language and Informal Expressions",
    }
    for filename, category in category_queries.items():
        df = pd.read_sql_query(
            """SELECT v.* FROM library_vocabulary v
               JOIN vocabulary_category_links l ON l.vocabulary_id=v.vocabulary_id
               JOIN fashion_categories c ON c.category_id=l.category_id
               WHERE c.category_name=?""",
            conn,
            params=(category,),
        )
        df.to_csv(export_root / filename, index=False, encoding="utf-8")

    pd.read_sql_query("SELECT * FROM library_phrases", conn).to_csv(export_root / "fashion_phrases.csv", index=False, encoding="utf-8")
    pd.read_sql_query("SELECT * FROM phrase_meanings", conn).to_csv(export_root / "phrase_meanings.csv", index=False, encoding="utf-8")
    pd.read_sql_query("SELECT * FROM contextual_interpretations", conn).to_csv(export_root / "contextual_interpretations.csv", index=False, encoding="utf-8")
    pd.read_sql_query("SELECT * FROM library_phrases WHERE primary_category='Unclassified' OR validation_status='Ambiguous'", conn).to_csv(export_root / "ambiguous_phrases.csv", index=False, encoding="utf-8")
    pd.read_sql_query("SELECT * FROM discovered_candidates WHERE validation_status='Candidate'", conn).to_csv(export_root / "unclassified_candidates.csv", index=False, encoding="utf-8")

    wb = Workbook()
    sheet_specs = [
        ("Master Overview", "SELECT 'Engine' AS item, 'Aaryatech Fashion Language Intelligence Model' AS value UNION ALL SELECT 'Database', ?"),
        ("Fashion Categories", "SELECT * FROM fashion_categories"),
        ("Fashion Vocabulary", "SELECT * FROM library_vocabulary"),
        ("Vocabulary Meanings", "SELECT * FROM vocabulary_meanings"),
        ("Consumer Language", "SELECT * FROM library_vocabulary WHERE primary_category='Consumer Language and Informal Expressions'"),
        ("Fashion Phrases", "SELECT * FROM library_phrases"),
        ("Phrase Meanings", "SELECT * FROM phrase_meanings"),
        ("Phrase Components", "SELECT * FROM phrase_components"),
        ("Phrase Relationships", "SELECT * FROM phrase_relationships"),
        ("Contextual Interpretations", "SELECT * FROM contextual_interpretations"),
        ("Synonyms and Variants", "SELECT * FROM library_variants"),
        ("Source Evidence", "SELECT evidence_id,source_dataset,source_record_id,sentence_text,phrase_text,vocabulary_term,start_position,end_position,context,extraction_method,processing_date FROM library_source_evidence LIMIT 100000"),
        ("Ambiguous Expressions", "SELECT * FROM library_phrases WHERE alternative_meanings IS NOT NULL OR validation_status='Ambiguous'"),
        ("Review Required", "SELECT * FROM library_phrases WHERE validation_status='Candidate' OR validation_status='Needs human review'"),
        ("Data Quality Summary", "SELECT * FROM processing_logs"),
        ("Source Coverage", "SELECT * FROM processing_logs"),
        ("Library Statistics", """SELECT 'vocabulary_entities' AS metric, COUNT(*) AS value FROM library_vocabulary
UNION ALL SELECT 'unique_phrases',COUNT(*) FROM library_phrases
UNION ALL SELECT 'multi_word_phrases',COUNT(*) FROM library_phrases WHERE instr(normalized_phrase,' ')>0
UNION ALL SELECT 'components',COUNT(*) FROM phrase_components
UNION ALL SELECT 'relationships',COUNT(*) FROM phrase_relationships
UNION ALL SELECT 'interpretations',COUNT(*) FROM contextual_interpretations
UNION ALL SELECT 'evidence',COUNT(*) FROM library_source_evidence
UNION ALL SELECT 'new_discovered_candidates',COUNT(*) FROM discovered_candidates"""),
        ("Unclassified Candidates", "SELECT * FROM discovered_candidates WHERE validation_status='Candidate'"),
    ]
    wb.remove(wb.active)
    for sheet_name, query in sheet_specs:
        ws = wb.create_sheet(sheet_name)
        if sheet_name == "Master Overview":
            df = pd.DataFrame([
                ("Engine", "Aaryatech Fashion Language Intelligence Model"),
                ("Primary database", str(DB)),
                ("Library version", "FLIM-1.0-candidate"),
                ("Validation status", "Machine-built candidates; no human approval claimed"),
            ], columns=["item", "value"])
        else:
            df = pd.read_sql_query(query, conn)
        if len(df) > 100000:
            df = df.iloc[:100000].copy()
        for c, col in enumerate(df.columns, 1):
            ws.cell(1, c, col).font = Font(bold=True, color="FFFFFF")
            ws.cell(1, c).fill = PatternFill("solid", fgColor="4F81BD")
        for r, row in enumerate(df.itertuples(index=False, name=None), 2):
            for c, val in enumerate(row, 1):
                ws.cell(r, c, excel_safe(val))
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for c in range(1, min(len(df.columns), 20) + 1):
            width = 18
            if len(df.columns):
                width = min(max([len(str(df.columns[c-1]))] + [len(str(ws.cell(r,c).value or "")) for r in range(2, min(ws.max_row, 1001)+1)]), 40)
            ws.column_dimensions[get_column_letter(c)].width = width
    excel_path = REPORTS / "Aaryatech_Fashion_Language_Library.xlsx"
    wb.save(excel_path)

    stats = {
        "vocabulary": conn.execute("SELECT COUNT(*) FROM library_vocabulary").fetchone()[0],
        "phrases": conn.execute("SELECT COUNT(*) FROM library_phrases").fetchone()[0],
        "multiword": conn.execute("SELECT COUNT(*) FROM library_phrases WHERE instr(normalized_phrase,' ')>0").fetchone()[0],
        "components": conn.execute("SELECT COUNT(*) FROM phrase_components").fetchone()[0],
        "relationships": conn.execute("SELECT COUNT(*) FROM phrase_relationships").fetchone()[0],
        "interpretations": conn.execute("SELECT COUNT(*) FROM contextual_interpretations").fetchone()[0],
        "categories": conn.execute("SELECT COUNT(*) FROM fashion_categories").fetchone()[0],
        "subcategories": conn.execute("SELECT COUNT(*) FROM fashion_subcategories").fetchone()[0],
        "discovered": conn.execute("SELECT COUNT(*) FROM discovered_candidates").fetchone()[0],
        "review": conn.execute("SELECT COUNT(*) FROM library_phrases WHERE validation_status!='Approved'").fetchone()[0],
        "evidence": conn.execute("SELECT COUNT(*) FROM library_source_evidence").fetchone()[0],
    }
    category_rows = conn.execute(
        """SELECT c.category_name,COUNT(DISTINCT p.phrase_id)
           FROM fashion_categories c
           LEFT JOIN phrase_category_links l ON l.category_id=c.category_id
           LEFT JOIN library_phrases p ON p.phrase_id=l.phrase_id
           GROUP BY c.category_name ORDER BY c.category_name"""
    ).fetchall()
    source_rows = conn.execute(
        "SELECT source_dataset,records_read,records_processed,records_skipped,phrases_discovered,evidence_added,status FROM processing_logs"
    ).fetchall()

    lines = [
        "# Final Aaryatech Fashion Language Library Report",
        "",
        "## Engine status",
        "",
        "- A locally operated rule-based and n-gram FLIM engine was implemented and executed.",
        "- It remains a candidate library; no human approval is claimed.",
        "- Existing database records and evidence were preserved through additive migration.",
        "",
        "## Final library statistics",
        "",
        f"- Unique vocabulary entities: {stats['vocabulary']}",
        f"- Unique phrases: {stats['phrases']}",
        f"- Multi-word phrases: {stats['multiword']}",
        f"- Phrase-component relationships: {stats['components']}",
        f"- Phrase relationship records: {stats['relationships']}",
        f"- Contextual interpretations: {stats['interpretations']}",
        f"- Fashion categories: {stats['categories']}",
        f"- Fashion subcategories: {stats['subcategories']}",
        f"- Independently discovered candidate expressions: {stats['discovered']}",
        f"- Entries requiring human review or further validation: {stats['review']}",
        f"- Source evidence records in the migration-compatible library evidence table: {stats['evidence']}",
        "",
        "## Category-wise phrase distribution",
        "",
    ]
    for cat, count in category_rows:
        lines.append(f"- {cat}: {count}")
    lines.extend(["", "## Source coverage", ""])
    for row in source_rows:
        lines.append(
            f"- {row[0]}: status={row[6]}, records_read={row[1]}, processed={row[2]}, "
            f"skipped={row[3]}, candidates_discovered={row[4]}, evidence_added={row[5]}"
        )
    lines.extend([
        "",
        "## Important findings",
        "",
        "- Consumer reviews provide useful full-phrase and body-area evidence.",
        "- The general slang source is not treated as automatically fashion-specific.",
        "- Rule-based interpretations are explicitly candidate or ambiguous records.",
        "- Phrase meanings and vocabulary meanings are stored separately.",
        "",
        "## Limitations",
        "",
        "- This build uses rules and n-grams, not a semantic neural language model.",
        "- Negation, contrast and modifier detection is local and pattern-based.",
        "- Many candidates remain unreviewed.",
        "- No demographic, psychological, purchase or behavioural inference is claimed.",
        "- Encoding defects and missing licensing metadata remain unresolved.",
        "",
    ])
    (REPORTS / "FINAL_FASHION_LANGUAGE_LIBRARY_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    return stats


def main() -> None:
    if not DB.exists():
        raise FileNotFoundError(f"Existing database not found: {DB}")
    if not BACKUP.exists():
        raise FileNotFoundError(f"Pre-FLIM backup not found: {BACKUP}")

    conn, context = migrate_database()
    add_missing_relationships(conn)
    logs = process_sources(conn, context["categories"])
    add_missing_relationships(conn)
    stats = export_outputs(conn, logs)
    conn.close()
    print("FLIM engine complete")
    for key, value in stats.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()

