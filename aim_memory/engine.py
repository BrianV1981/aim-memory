from datetime import datetime, timezone
import re
import struct

import lancedb
from lancedb.rerankers import Reranker
import pandas as pd
import pyarrow as pa

LANCE_DB_PATH = "./memory_lance"


def blob_to_vec(blob):
    if not blob:
        return None
    n = len(blob) // 4
    return list(struct.unpack(f"{n}f", blob))


def _escape_sql_literal(value: str) -> str:
    return str(value).replace("'", "''")


def rebuild_fts_index(table) -> None:
    """Rebuild Tantivy FTS index on `content` without deprecated LanceDB calls."""
    try:
        from lancedb.index import FTS

        table.create_index("content", config=FTS(), replace=True)
    except (ImportError, TypeError, AttributeError):
        table.create_fts_index("content", replace=True)


def generate_tantivy_query(query: str):
    stopwords = {
        "a", "about", "above", "after", "again", "against", "all", "am", "an",
        "and", "any", "are", "as", "at", "be", "because", "been", "before",
        "being", "below", "between", "both", "but", "by", "can", "could", "did",
        "do", "does", "doing", "down", "during", "each", "few", "for", "from",
        "further", "had", "has", "have", "having", "he", "her", "here", "hers",
        "herself", "him", "himself", "his", "how", "i", "if", "in", "into", "is",
        "it", "its", "itself", "just", "me", "more", "most", "my", "myself",
        "no", "nor", "not", "of", "off", "on", "once", "only", "or", "other",
        "our", "ours", "ourselves", "out", "over", "own", "s", "same", "she",
        "should", "so", "some", "such", "t", "than", "that", "the", "their",
        "theirs", "them", "themselves", "then", "there", "these", "they",
        "this", "those", "through", "to", "too", "under", "until", "up", "very",
        "was", "we", "were", "what", "when", "where", "which", "while", "who",
        "whom", "why", "will", "with", "would", "you", "your", "yours",
        "yourself", "yourselves",
    }

    tokens = re.findall(r"\b[A-Za-z]+\b|\(|\)", query)
    processed = []
    proper_nouns = []

    for t in tokens:
        if t in ("(", ")"):
            processed.append(t)
            continue
        if t.upper() in ("AND", "OR"):
            processed.append(t.upper())
            continue
        if t.lower() in stopwords or len(t) <= 1:
            continue

        if t[0].isupper():
            proper_nouns.append(t)
            processed.append("+" + t.lower() + "*")
        else:
            processed.append(t.lower() + "*")

    fts_query = " ".join(processed)
    fts_query = re.sub(r"\(\s*(AND|OR)\b", "(", fts_query)
    fts_query = re.sub(r"\b(AND|OR)\s*\)", ")", fts_query)
    fts_query = re.sub(r"\b(AND|OR)\s+(AND|OR)\b", r"\1", fts_query)
    fts_query = re.sub(r"^\s*(AND|OR)\b", "", fts_query)
    fts_query = re.sub(r"\b(AND|OR)\s*$", "", fts_query)

    return fts_query.strip(), proper_nouns


class EntityIntersectionReranker(Reranker):
    def __init__(self, proper_nouns=None):
        super().__init__()
        self.proper_nouns = proper_nouns or []

    def rerank_hybrid(
        self, query: str, vector_results: pa.Table, fts_results: pa.Table
    ) -> pa.Table:
        vec_df = (
            vector_results.to_pandas() if vector_results.num_rows > 0 else pd.DataFrame()
        )
        fts_df = (
            fts_results.to_pandas() if fts_results.num_rows > 0 else pd.DataFrame()
        )

        scores = {}
        k = 60

        if not fts_df.empty:
            for rank, row in fts_df.iterrows():
                idx = f"{row['fragment_id']}_{row['session_id']}"
                scores[idx] = scores.get(idx, 0) + 1.0 / (k + rank + 1)

        if not vec_df.empty:
            for rank, row in vec_df.iterrows():
                idx = f"{row['fragment_id']}_{row['session_id']}"
                scores[idx] = scores.get(idx, 0) + 1.0 / (k + rank + 1)

        if vec_df.empty and fts_df.empty:
            return vector_results

        combined_df = pd.concat([vec_df, fts_df]).drop_duplicates(
            subset=["fragment_id", "session_id"]
        )
        combined_df["_uid"] = (
            combined_df["fragment_id"].astype(str)
            + "_"
            + combined_df["session_id"].astype(str)
        )
        combined_df = combined_df[combined_df["_uid"].isin(scores.keys())].copy()
        combined_df["_relevance_score"] = combined_df["_uid"].map(scores)

        if self.proper_nouns:
            def _boost(row):
                content = str(row.get("content", "")).lower()
                if any(pn.lower() in content for pn in self.proper_nouns):
                    return row["_relevance_score"] * 1.5
                return row["_relevance_score"]

            combined_df["_relevance_score"] = combined_df.apply(_boost, axis=1)

        combined_df = combined_df.sort_values("_relevance_score", ascending=False)
        combined_df["score"] = combined_df["_relevance_score"]
        return pa.Table.from_pandas(combined_df)


class VectorBackend:
    def __init__(self, path: str = LANCE_DB_PATH):
        self.path = path
        self.db = lancedb.connect(self.path)
        self.table_name = "fragments"

    def ensure_table(self):
        if self.table_name not in self.db.list_tables().tables:
            schema = pa.schema(
                [
                    pa.field("fragment_id", pa.int64()),
                    pa.field("session_id", pa.string()),
                    pa.field("type", pa.string()),
                    pa.field("content", pa.string()),
                    pa.field("timestamp", pa.string()),
                    pa.field("metadata", pa.string()),
                    pa.field("parent_id", pa.int64()),
                    pa.field("source_db", pa.string()),
                    pa.field("vector", pa.list_(pa.float32(), 768)),
                ]
            )
            self.db.create_table(self.table_name, schema=schema)

    def get_table(self):
        self.ensure_table()
        return self.db.open_table(self.table_name)

    def add_fragments(self, fragments):
        table = self.get_table()
        current_id = table.count_rows() + 1

        records = []
        for frag in fragments:
            vec = frag.get("vector")
            if not vec or len(vec) != 768:
                continue

            records.append(
                {
                    "fragment_id": frag.get("fragment_id", current_id),
                    "session_id": frag.get("session_id", ""),
                    "type": frag.get("type", "session_history"),
                    "content": frag.get("content", ""),
                    "timestamp": frag.get(
                        "timestamp",
                        datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    ),
                    "metadata": frag.get("metadata", "{}"),
                    "parent_id": frag.get("parent_id", None),
                    "source_db": frag.get("source_db", "live_session"),
                    "vector": vec,
                }
            )
            current_id += 1

        if records:
            table.add(records)
            rebuild_fts_index(table)
            print(f"[SUCCESS] Added {len(records)} fragments to LanceDB and rebuilt FTS index.")

    def search(self, query_vec, original_query: str, top_k: int = 10, session_filter=None):
        table = self.get_table()
        if table.count_rows() == 0:
            return []

        fts_query, proper_nouns = generate_tantivy_query(original_query)
        reranker = EntityIntersectionReranker(proper_nouns=proper_nouns)

        def execute_query(t):
            if query_vec is not None:
                q = t.search(query_type="hybrid").rerank(reranker)
                q = q.vector(query_vec)
                if fts_query:
                    q = q.text(fts_query)
            else:
                if not fts_query:
                    return []
                q = t.search(fts_query, query_type="fts")
            if session_filter:
                q = q.where(f"session_id = '{_escape_sql_literal(session_filter)}'")
            return q.limit(max(100, top_k * 2)).to_list()

        results = execute_query(table)
        results.sort(key=lambda x: x.get("score", x.get("_score", 0)), reverse=True)
        results = results[: max(100, top_k * 2)]

        formatted_results = []
        for r in results:
            score_val = r.get("score")
            if score_val is None:
                score_val = r.get("_score", 0.0)
            formatted_results.append(
                {
                    "id": r["fragment_id"],
                    "session_id": r["session_id"],
                    "type": r["type"],
                    "content": r["content"],
                    "timestamp": r["timestamp"],
                    "metadata": r["metadata"],
                    "parent_id": r["parent_id"],
                    "score": float(score_val),
                    "filename": r.get("source_db", ""),
                }
            )
        return formatted_results
