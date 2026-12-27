"""Schema introspection + Chroma-backed retrieval, filtered by the caller's grants."""
from __future__ import annotations

import hashlib
import math
import re
import uuid
from dataclasses import dataclass, field

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncEngine

COLLECTION = "schema"


@dataclass
class TableInfo:
    schema: str
    name: str
    columns: list[tuple[str, str]]  # (name, type)
    comment: str = ""
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[str] = field(default_factory=list)  # "col -> schema.table.col"

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}"

    def to_document(self) -> str:
        cols = ", ".join(f"{n} {t}" for n, t in self.columns)
        parts = [f"Table {self.qualified}", f"Columns: {cols}"]
        if self.comment:
            parts.insert(1, f"Description: {self.comment}")
        if self.primary_key:
            parts.append(f"Primary key: {', '.join(self.primary_key)}")
        if self.foreign_keys:
            parts.append("Foreign keys: " + "; ".join(self.foreign_keys))
        return "\n".join(parts)


async def introspect(engine: AsyncEngine, schemas: list[str]) -> list[TableInfo]:
    def _run(sync_conn) -> list[TableInfo]:
        insp = inspect(sync_conn)
        out: list[TableInfo] = []
        for schema in schemas:
            # SQLite: "main" is the default database; other names are ATTACHed databases.
            sa_schema = None if sync_conn.dialect.name == "sqlite" and schema == "main" else schema
            for name in insp.get_table_names(schema=sa_schema):
                cols = [(c["name"], str(c["type"])) for c in insp.get_columns(name, schema=sa_schema)]
                pk = insp.get_pk_constraint(name, schema=sa_schema).get("constrained_columns", []) or []
                fks = []
                for fk in insp.get_foreign_keys(name, schema=sa_schema):
                    ref_schema = fk.get("referred_schema") or schema
                    for c, rc in zip(fk["constrained_columns"], fk["referred_columns"]):
                        fks.append(f"{c} -> {ref_schema}.{fk['referred_table']}.{rc}")
                try:
                    comment = (insp.get_table_comment(name, schema=sa_schema) or {}).get("text") or ""
                except NotImplementedError:
                    comment = ""
                out.append(TableInfo(schema, name, cols, comment, pk, fks))
        return out

    async with engine.connect() as conn:
        return await conn.run_sync(_run)


class HashEmbedding(EmbeddingFunction[Documents]):
    """Deterministic bag-of-words hashing embedding. Offline-safe; used in tests and as a fallback."""

    DIM = 256

    def __init__(self) -> None:  # chroma requires a no-arg-compatible ctor
        pass

    def __call__(self, input: Documents) -> Embeddings:
        out = []
        for doc in input:
            vec = [0.0] * self.DIM
            for tok in re.findall(r"[a-z0-9]+", doc.lower()):
                for variant in {tok, tok.rstrip("s")}:  # crude plural folding
                    h = int(hashlib.md5(variant.encode()).hexdigest(), 16)
                    vec[h % self.DIM] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out

    @staticmethod
    def name() -> str:
        return "vigil-hash"

    def get_config(self) -> dict:
        return {}

    @staticmethod
    def build_from_config(config: dict) -> "HashEmbedding":
        return HashEmbedding()


def make_embedding_function(kind: str):
    if kind == "hash":
        return HashEmbedding()
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

    return DefaultEmbeddingFunction()


class SchemaIndex:
    def __init__(self, embedding_function, persist_dir: str = ""):
        self._client = chromadb.PersistentClient(path=persist_dir) if persist_dir else chromadb.EphemeralClient()
        self._ef = embedding_function
        self._tables: dict[tuple[str, str], TableInfo] = {}
        self._collection = None
        # Chroma clients in one process share storage, so every index needs its own collection.
        self._name = f"{COLLECTION}-{uuid.uuid4().hex}"

    def close(self) -> None:
        if self._collection is not None:
            self._client.delete_collection(self._name)
            self._collection = None

    def build(self, tables: list[TableInfo]) -> None:
        try:
            self._client.delete_collection(self._name)
        except Exception:
            pass
        self._collection = self._client.create_collection(
            self._name, embedding_function=self._ef, metadata={"hnsw:space": "cosine"}
        )
        self._tables = {(t.schema.lower(), t.name.lower()): t for t in tables}
        if tables:
            self._collection.add(
                ids=[t.qualified for t in tables],
                documents=[t.to_document() for t in tables],
                metadatas=[{"schema": t.schema.lower(), "table": t.name.lower()} for t in tables],
            )

    def all_tables(self) -> list[TableInfo]:
        return list(self._tables.values())

    def visible_tables(self, grants: set[tuple[str, str]]) -> list[TableInfo]:
        g = {(s.lower(), t.lower()) for s, t in grants}
        return [t for (s, n), t in self._tables.items() if (s, "*") in g or (s, n) in g]

    def search(self, question: str, grants: set[tuple[str, str]], k: int = 6) -> list[TableInfo]:
        """Top-k tables relevant to the question, drawn ONLY from tables the user may see.

        Filtering happens before the LLM ever sees a table name or column.
        """
        visible = self.visible_tables(grants)
        if len(visible) <= k or self._collection is None:
            return visible
        ids = [t.qualified for t in visible]
        res = self._collection.query(query_texts=[question], n_results=k, ids=ids)
        found = res["ids"][0] if res["ids"] else []
        by_id = {t.qualified: t for t in visible}
        return [by_id[i] for i in found if i in by_id]
