import sqlite3
from pathlib import Path


ROOT = Path(r"D:\Aaryatech AI products\Shared Datasets\FashionVocabulary Research")
DB = ROOT / "03_Vocabulary_Database" / "fashion_vocabulary.db"


conn = sqlite3.connect(DB)
print("integrity:", conn.execute("PRAGMA integrity_check").fetchone()[0])
print("terms:", conn.execute("SELECT COUNT(*) FROM vocabulary_terms").fetchone()[0])
print("evidence:", conn.execute("SELECT COUNT(*) FROM phrase_evidence").fetchone()[0])
print("variants:", conn.execute("SELECT COUNT(*) FROM vocabulary_variants").fetchone()[0])
print("review rows:", conn.execute("SELECT COUNT(*) FROM vocabulary_review").fetchone()[0])
print("pending:", conn.execute("SELECT COUNT(*) FROM vocabulary_terms WHERE review_status='pending'").fetchone()[0])
print("multi-word:", conn.execute("SELECT COUNT(*) FROM vocabulary_terms WHERE instr(normalized_phrase, ' ')>0").fetchone()[0])
print("orphan evidence:", conn.execute(
    "SELECT COUNT(*) FROM phrase_evidence e LEFT JOIN vocabulary_terms t ON t.term_id=e.term_id WHERE t.term_id IS NULL"
).fetchone()[0])
print("layers:", conn.execute(
    "SELECT proposed_knowledge_layer, COUNT(*) FROM vocabulary_terms GROUP BY proposed_knowledge_layer"
).fetchall())
print("categories:", conn.execute(
    "SELECT candidate_category, COUNT(*) FROM vocabulary_terms GROUP BY candidate_category ORDER BY candidate_category"
).fetchall())

placeholders = ",".join(["?"] * 5)
rows = conn.execute(
    f"""
    SELECT t.original_phrase, t.normalized_phrase, e.source_dataset,
           e.source_record_id, e.original_text, e.surrounding_context
    FROM vocabulary_terms t
    JOIN phrase_evidence e ON e.term_id=t.term_id
    WHERE t.normalized_phrase IN ({placeholders})
    GROUP BY t.original_phrase, e.source_dataset, e.source_record_id
    LIMIT 12
    """,
    ("runs small", "true to size", "oversized", "see-through", "flattering"),
).fetchall()
print("samples:")
for row in rows:
    print(row)

sample_report = [
    "# Extracted Phrase Verification Samples",
    "",
    "These samples are direct matches retained from source text. They are candidate phrases only and are not approved meanings.",
    "",
]
desired = ("runs small", "true to size", "oversized", "see-through", "flattering", "stretchy", "soft", "quality")
for term in desired:
    row = conn.execute(
        """
        SELECT t.original_phrase, e.source_dataset, e.source_record_id,
               e.original_text, e.source_rating_if_available
        FROM vocabulary_terms t
        JOIN phrase_evidence e ON e.term_id=t.term_id
        WHERE t.normalized_phrase=?
        LIMIT 1
        """,
        (term,),
    ).fetchone()
    if row:
        sample_report.extend([
            f"## {row[0]}",
            "",
            f"- Source: `{row[1]}`",
            f"- Record ID: `{row[2]}`",
            f"- Rating: `{row[4] or 'not available'}`",
            f"- Original source sentence: {row[3]}",
            "",
        ])

(ROOT / "04_Reports" / "extracted_phrase_samples.md").write_text(
    "\n".join(sample_report),
    encoding="utf-8",
)

conn.close()
