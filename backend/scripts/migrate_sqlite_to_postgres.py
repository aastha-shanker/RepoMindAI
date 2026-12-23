"""Repeatable, idempotent SQLite -> Neon PostgreSQL migration utility.

Reads backend/repomind_knowledge.db in read-only mode (never modifies or deletes it)
and transfers all 4 tables into Neon PostgreSQL preserving PKs, timestamps, and
exact float32 embedding BYTEA blobs. Never prints credentials or connection strings.

Usage (from backend/):
    .\\venv\\Scripts\\python.exe scripts\\migrate_sqlite_to_postgres.py
"""

from pathlib import Path
import sqlite3
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import psycopg
from psycopg.rows import dict_row

from app.core.config import get_settings
from app.repositories.postgres_chunk_store import init_postgres_schema


def migrate(sqlite_path: Path, pg_url: str) -> None:
    if not sqlite_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")

    sq_uri = f"file:{sqlite_path.as_posix()}?mode=ro"
    sq_conn = sqlite3.connect(sq_uri, uri=True)
    sq_conn.row_factory = sqlite3.Row

    try:
        repos = sq_conn.execute("SELECT * FROM indexed_repositories").fetchall()
        chunks = sq_conn.execute("SELECT * FROM code_chunks").fetchall()
        deps = sq_conn.execute("SELECT * FROM file_dependencies").fetchall()
        refs = sq_conn.execute("SELECT * FROM symbol_references").fetchall()
    finally:
        sq_conn.close()

    print(
        f"SQLite source (read-only): repos={len(repos)}, chunks={len(chunks)}, "
        f"deps={len(deps)}, refs={len(refs)}"
    )

    with psycopg.connect(pg_url, row_factory=dict_row) as pg_conn:
        init_postgres_schema(pg_conn)

        with pg_conn.cursor() as cur:
            # 1. Parent snapshots (upsert idempotently)
            for r in repos:
                cur.execute(
                    """
                    INSERT INTO indexed_repositories (
                        repository, commit_sha, tree_sha, embedding_model, chunk_count, indexed_at
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (repository, commit_sha) DO UPDATE SET
                        tree_sha = EXCLUDED.tree_sha,
                        embedding_model = EXCLUDED.embedding_model,
                        chunk_count = EXCLUDED.chunk_count,
                        indexed_at = EXCLUDED.indexed_at
                    """,
                    (
                        r["repository"],
                        r["commit_sha"],
                        r["tree_sha"],
                        r["embedding_model"],
                        r["chunk_count"],
                        r["indexed_at"],
                    ),
                )

            # 2. Chunks + exact float32 BYTEA blobs (upsert idempotently)
            chunk_rows = [
                (
                    c["chunk_id"],
                    c["repository"],
                    c["commit_sha"],
                    c["file_path"],
                    c["file_sha"],
                    c["language"],
                    c["file_type"],
                    c["chunk_type"],
                    c["symbol_id"],
                    c["symbol_name"],
                    c["symbol_kind"],
                    c["parent_id"],
                    c["parent_name"],
                    c["start_line"],
                    c["end_line"],
                    c["content"],
                    c["embedding_model"],
                    c["embedding_dim"],
                    bytes(c["embedding_blob"]),
                )
                for c in chunks
            ]
            if chunk_rows:
                cur.executemany(
                    """
                    INSERT INTO code_chunks (
                        chunk_id, repository, commit_sha, file_path, file_sha,
                        language, file_type, chunk_type, symbol_id, symbol_name,
                        symbol_kind, parent_id, parent_name, start_line, end_line,
                        content, embedding_model, embedding_dim, embedding_blob
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (chunk_id) DO UPDATE SET
                        repository = EXCLUDED.repository,
                        commit_sha = EXCLUDED.commit_sha,
                        file_path = EXCLUDED.file_path,
                        file_sha = EXCLUDED.file_sha,
                        language = EXCLUDED.language,
                        file_type = EXCLUDED.file_type,
                        chunk_type = EXCLUDED.chunk_type,
                        symbol_id = EXCLUDED.symbol_id,
                        symbol_name = EXCLUDED.symbol_name,
                        symbol_kind = EXCLUDED.symbol_kind,
                        parent_id = EXCLUDED.parent_id,
                        parent_name = EXCLUDED.parent_name,
                        start_line = EXCLUDED.start_line,
                        end_line = EXCLUDED.end_line,
                        content = EXCLUDED.content,
                        embedding_model = EXCLUDED.embedding_model,
                        embedding_dim = EXCLUDED.embedding_dim,
                        embedding_blob = EXCLUDED.embedding_blob
                    """,
                    chunk_rows,
                )

            # 3. Replace dependencies & references per migrated snapshot (idempotent)
            snapshot_keys = {(r["repository"], r["commit_sha"]) for r in repos}
            for repo_name, commit_sha in snapshot_keys:
                cur.execute(
                    "DELETE FROM file_dependencies WHERE repository = %s AND commit_sha = %s",
                    (repo_name, commit_sha),
                )
                cur.execute(
                    "DELETE FROM symbol_references WHERE repository = %s AND commit_sha = %s",
                    (repo_name, commit_sha),
                )

            dep_rows = [
                (
                    d["repository"],
                    d["commit_sha"],
                    d["source_path"],
                    d["import_source"],
                    d["module"],
                    d["resolved_path"],
                    d["classification"],
                    d["items_json"],
                    d["start_line"],
                    d["end_line"],
                )
                for d in deps
            ]
            if dep_rows:
                cur.executemany(
                    """
                    INSERT INTO file_dependencies (
                        repository, commit_sha, source_path, import_source, module,
                        resolved_path, classification, items_json, start_line, end_line
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    dep_rows,
                )

            ref_rows = [
                (
                    rf["repository"],
                    rf["commit_sha"],
                    rf["file_path"],
                    rf["name"],
                    rf["kind"],
                    rf["context_symbol_id"],
                    rf["start_line"],
                    rf["end_line"],
                )
                for rf in refs
            ]
            if ref_rows:
                cur.executemany(
                    """
                    INSERT INTO symbol_references (
                        repository, commit_sha, file_path, name, kind,
                        context_symbol_id, start_line, end_line
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    ref_rows,
                )

        pg_conn.commit()

        # Verify integrity
        with pg_conn.cursor() as cur:
            pg_counts = {}
            for table in ("indexed_repositories", "code_chunks", "file_dependencies", "symbol_references"):
                cur.execute(f"SELECT COUNT(*) AS cnt FROM {table}")
                pg_counts[table] = int(cur.fetchone()["cnt"])

            cur.execute("SELECT DISTINCT embedding_dim FROM code_chunks ORDER BY embedding_dim")
            pg_dims = [int(r["embedding_dim"]) for r in cur.fetchall()]

            cur.execute("SELECT DISTINCT OCTET_LENGTH(embedding_blob) AS blen FROM code_chunks ORDER BY blen")
            pg_blob_lens = [int(r["blen"]) for r in cur.fetchall()]

            cur.execute("SELECT COUNT(DISTINCT (repository, commit_sha)) AS cnt FROM indexed_repositories")
            pg_distinct_snaps = int(cur.fetchone()["cnt"])

            cur.execute(
                """
                SELECT COUNT(*) AS cnt FROM code_chunks c
                LEFT JOIN indexed_repositories r
                  ON c.repository = r.repository AND c.commit_sha = r.commit_sha
                WHERE r.repository IS NULL
                """
            )
            orphan_chunks = int(cur.fetchone()["cnt"])

        print(f"PostgreSQL target: {pg_counts}")
        print(f"Distinct snapshots: {pg_distinct_snaps}, dims: {pg_dims}, blob_bytes: {pg_blob_lens}, orphans: {orphan_chunks}")

        assert pg_counts["indexed_repositories"] >= len(repos)
        assert pg_counts["code_chunks"] >= len(chunks)
        assert pg_counts["file_dependencies"] >= len(deps)
        assert pg_counts["symbol_references"] >= len(refs)
        assert orphan_chunks == 0
        if chunks:
            assert all(blen == dim * 4 for blen in pg_blob_lens for dim in pg_dims)

        print("MIGRATION_AND_INTEGRITY_VERIFIED")


def main() -> None:
    settings = get_settings()
    pg_url = settings.direct_url or settings.database_url
    if not pg_url:
        raise SystemExit("ERROR: Set DIRECT_URL or DATABASE_URL in backend/.env before migrating.")

    sqlite_path = Path(settings.knowledge_db_path)
    if not sqlite_path.is_absolute():
        sqlite_path = BACKEND_DIR / sqlite_path

    migrate(sqlite_path, pg_url)


if __name__ == "__main__":
    main()
