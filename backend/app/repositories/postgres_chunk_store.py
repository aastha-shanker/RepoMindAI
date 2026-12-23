import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.models.code_chunk import (
    CodeChunk,
    PersistedDependencyEdge,
    SearchFilters,
    SearchResult,
    SnapshotInfo,
)
from app.models.code_intelligence import FileDependency, SymbolReference
from app.repositories.chunk_store import (
    _pack_vector,
    _unpack_vector,
    cosine_similarity,
)


POSTGRES_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS indexed_repositories (
        repository TEXT NOT NULL,
        commit_sha TEXT NOT NULL,
        tree_sha TEXT,
        embedding_model TEXT NOT NULL,
        chunk_count INTEGER NOT NULL,
        indexed_at TEXT NOT NULL,
        PRIMARY KEY (repository, commit_sha)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS code_chunks (
        chunk_id TEXT PRIMARY KEY,
        repository TEXT NOT NULL,
        commit_sha TEXT NOT NULL,
        file_path TEXT NOT NULL,
        file_sha TEXT NOT NULL,
        language TEXT NOT NULL,
        file_type TEXT NOT NULL,
        chunk_type TEXT NOT NULL,
        symbol_id TEXT,
        symbol_name TEXT,
        symbol_kind TEXT,
        parent_id TEXT,
        parent_name TEXT,
        start_line INTEGER NOT NULL,
        end_line INTEGER NOT NULL,
        content TEXT NOT NULL,
        embedding_model TEXT NOT NULL,
        embedding_dim INTEGER NOT NULL,
        embedding_blob BYTEA NOT NULL,
        FOREIGN KEY (repository, commit_sha)
            REFERENCES indexed_repositories(repository, commit_sha)
            ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS file_dependencies (
        id BIGSERIAL PRIMARY KEY,
        repository TEXT NOT NULL,
        commit_sha TEXT NOT NULL,
        source_path TEXT NOT NULL,
        import_source TEXT NOT NULL,
        module TEXT,
        resolved_path TEXT,
        classification TEXT NOT NULL,
        items_json TEXT NOT NULL,
        start_line INTEGER NOT NULL,
        end_line INTEGER NOT NULL,
        FOREIGN KEY (repository, commit_sha)
            REFERENCES indexed_repositories(repository, commit_sha)
            ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS symbol_references (
        id BIGSERIAL PRIMARY KEY,
        repository TEXT NOT NULL,
        commit_sha TEXT NOT NULL,
        file_path TEXT NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        context_symbol_id TEXT,
        start_line INTEGER NOT NULL,
        end_line INTEGER NOT NULL,
        FOREIGN KEY (repository, commit_sha)
            REFERENCES indexed_repositories(repository, commit_sha)
            ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_chunks_repo_commit ON code_chunks(repository, commit_sha)",
    "CREATE INDEX IF NOT EXISTS idx_chunks_language ON code_chunks(language)",
    "CREATE INDEX IF NOT EXISTS idx_chunks_file_path ON code_chunks(file_path)",
    "CREATE INDEX IF NOT EXISTS idx_chunks_symbol_name ON code_chunks(symbol_name)",
    "CREATE INDEX IF NOT EXISTS idx_deps_repo_commit_source ON file_dependencies(repository, commit_sha, source_path)",
    "CREATE INDEX IF NOT EXISTS idx_deps_repo_commit_resolved ON file_dependencies(repository, commit_sha, resolved_path)",
    "CREATE INDEX IF NOT EXISTS idx_refs_repo_commit_name ON symbol_references(repository, commit_sha, name)",
)


def init_postgres_schema(conn: psycopg.Connection) -> None:
    """Create the RepoMind PostgreSQL schema idempotently."""
    with conn.cursor() as cur:
        for stmt in POSTGRES_SCHEMA_STATEMENTS:
            cur.execute(stmt)


class PostgresChunkStore:
    """Neon PostgreSQL implementation matching the exact ChunkStore interface.

    Stores float32 embedding vectors in BYTEA, enforces cascading snapshot deletion
    via composite foreign keys on (repository, commit_sha), and uses parameterized
    queries via psycopg v3 with a small ConnectionPool.
    """

    def __init__(
        self,
        database_url: str,
        *,
        direct_url: str | None = None,
        min_size: int = 1,
        max_size: int = 4,
        init_schema: bool = True,
    ):
        if not database_url:
            raise ValueError("DATABASE_URL is required for PostgresChunkStore.")
        self._database_url = database_url
        self._direct_url = direct_url
        self._pool = ConnectionPool(
            conninfo=database_url,
            min_size=max(0, min_size),
            max_size=max(1, max_size),
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
            open=True,
        )
        if init_schema:
            self._init_schema()

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        with self._pool.connection() as conn:
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _init_schema(self) -> None:
        if self._direct_url:
            with psycopg.connect(self._direct_url, row_factory=dict_row) as conn:
                init_postgres_schema(conn)
                conn.commit()
            return
        with self._connect() as conn:
            init_postgres_schema(conn)

    def upsert_repository_chunks(
        self,
        *,
        repository: str,
        commit_sha: str,
        tree_sha: str | None,
        chunks: list[CodeChunk],
        embeddings: list[list[float]],
        embedding_model: str,
        dependencies: list[FileDependency] | None = None,
        references: list[SymbolReference] | None = None,
    ) -> tuple[int, bool]:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have identical length.")

        now_iso = datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM indexed_repositories WHERE repository = %s AND commit_sha = %s",
                    (repository, commit_sha),
                )
                replaced = cur.fetchone() is not None

                # Ensure parent row exists first to satisfy FK constraint on child tables.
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
                    (repository, commit_sha, tree_sha, embedding_model, len(chunks), now_iso),
                )

                cur.execute(
                    "DELETE FROM code_chunks WHERE repository = %s AND commit_sha = %s",
                    (repository, commit_sha),
                )

                if chunks:
                    rows = [
                        (
                            chunk.chunk_id,
                            chunk.repository,
                            chunk.commit_sha or commit_sha,
                            chunk.file_path,
                            chunk.file_sha,
                            chunk.language,
                            chunk.file_type,
                            chunk.chunk_type,
                            chunk.symbol_id,
                            chunk.symbol_name,
                            chunk.symbol_kind,
                            chunk.parent_id,
                            chunk.parent_name,
                            chunk.start_line,
                            chunk.end_line,
                            chunk.content,
                            embedding_model,
                            len(vec),
                            _pack_vector(vec),
                        )
                        for chunk, vec in zip(chunks, embeddings)
                    ]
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
                        rows,
                    )

                if dependencies is not None:
                    cur.execute(
                        "DELETE FROM file_dependencies WHERE repository = %s AND commit_sha = %s",
                        (repository, commit_sha),
                    )
                    if dependencies:
                        dep_rows = [
                            (
                                repository,
                                commit_sha,
                                dep.source_path,
                                dep.import_source,
                                dep.module,
                                dep.resolved_path,
                                dep.classification,
                                json.dumps(dep.items),
                                dep.location.start_line,
                                dep.location.end_line,
                            )
                            for dep in dependencies
                        ]
                        cur.executemany(
                            """
                            INSERT INTO file_dependencies (
                                repository, commit_sha, source_path, import_source, module,
                                resolved_path, classification, items_json, start_line, end_line
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            dep_rows,
                        )

                if references is not None:
                    cur.execute(
                        "DELETE FROM symbol_references WHERE repository = %s AND commit_sha = %s",
                        (repository, commit_sha),
                    )
                    if references:
                        ref_rows = [
                            (
                                repository,
                                commit_sha,
                                ref.file_path,
                                ref.name,
                                ref.kind,
                                ref.context_symbol_id,
                                ref.location.start_line,
                                ref.location.end_line,
                            )
                            for ref in references
                        ]
                        cur.executemany(
                            """
                            INSERT INTO symbol_references (
                                repository, commit_sha, file_path, name, kind,
                                context_symbol_id, start_line, end_line
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            ref_rows,
                        )

        return len(chunks), replaced

    @staticmethod
    def _build_where(filters: SearchFilters | None) -> tuple[str, list[object]]:
        if filters is None:
            return "", []
        clauses: list[str] = []
        params: list[object] = []
        if filters.repository:
            clauses.append("repository = %s")
            params.append(filters.repository)
        if filters.commit_sha:
            clauses.append("commit_sha = %s")
            params.append(filters.commit_sha)
        if filters.language:
            clauses.append("LOWER(language) = LOWER(%s)")
            params.append(filters.language)
        if filters.file_path:
            clauses.append("file_path = %s")
            params.append(filters.file_path)
        if filters.symbol_name:
            clauses.append("LOWER(symbol_name) = LOWER(%s)")
            params.append(filters.symbol_name)
        if not clauses:
            return "", []
        return "WHERE " + " AND ".join(clauses), params

    @staticmethod
    def _row_to_search_result(
        row: dict,
        *,
        score: float,
        retrieval_source: str = "semantic",
        relation_type: str | None = None,
        related_to_path: str | None = None,
        hop_distance: int = 0,
    ) -> SearchResult:
        return SearchResult(
            chunk_id=row["chunk_id"],
            score=score,
            repository=row["repository"],
            commit_sha=row["commit_sha"],
            file_path=row["file_path"],
            language=row["language"],
            file_type=row["file_type"],
            chunk_type=row["chunk_type"],
            symbol_name=row["symbol_name"],
            symbol_kind=row["symbol_kind"],
            parent_name=row["parent_name"],
            start_line=int(row["start_line"]),
            end_line=int(row["end_line"]),
            content=row["content"],
            retrieval_source=retrieval_source,
            relation_type=relation_type,
            related_to_path=related_to_path,
            hop_distance=hop_distance,
        )

    def count_chunks(self, filters: SearchFilters | None = None) -> int:
        where_sql, params = self._build_where(filters)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) AS cnt FROM code_chunks {where_sql}", params)
                row = cur.fetchone()
                return int(row["cnt"]) if row else 0

    def search(
        self,
        *,
        query_embedding: list[float],
        filters: SearchFilters | None = None,
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> tuple[list[SearchResult], int]:
        where_sql, params = self._build_where(filters)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(f"SELECT * FROM code_chunks {where_sql}", params)
                rows = cur.fetchall()

        total_searched = len(rows)
        scored: list[SearchResult] = []
        for row in rows:
            raw_blob = bytes(row["embedding_blob"])
            vec = _unpack_vector(raw_blob)
            score = cosine_similarity(query_embedding, vec)
            if score < min_score:
                continue
            scored.append(self._row_to_search_result(row, score=score))

        scored.sort(key=lambda r: (-r.score, r.file_path, r.start_line))
        return scored[: max(0, top_k)], total_searched

    def list_snapshots(self, repository: str | None = None) -> list[SnapshotInfo]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                if repository:
                    cur.execute(
                        "SELECT * FROM indexed_repositories WHERE repository = %s ORDER BY indexed_at DESC",
                        (repository,),
                    )
                else:
                    cur.execute("SELECT * FROM indexed_repositories ORDER BY indexed_at DESC")
                rows = cur.fetchall()

                snapshots: list[SnapshotInfo] = []
                for row in rows:
                    cur.execute(
                        "SELECT COUNT(*) AS cnt FROM file_dependencies WHERE repository = %s AND commit_sha = %s",
                        (row["repository"], row["commit_sha"]),
                    )
                    dep_cnt = cur.fetchone()["cnt"]
                    cur.execute(
                        "SELECT COUNT(*) AS cnt FROM symbol_references WHERE repository = %s AND commit_sha = %s",
                        (row["repository"], row["commit_sha"]),
                    )
                    ref_cnt = cur.fetchone()["cnt"]
                    snapshots.append(
                        SnapshotInfo(
                            repository=row["repository"],
                            commit_sha=row["commit_sha"],
                            tree_sha=row["tree_sha"],
                            embedding_model=row["embedding_model"],
                            chunk_count=int(row["chunk_count"]),
                            dependency_count=int(dep_cnt),
                            reference_count=int(ref_cnt),
                            indexed_at=row["indexed_at"],
                        )
                    )
                return snapshots

    def snapshot_exists(self, repository: str, commit_sha: str) -> bool:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM indexed_repositories WHERE repository = %s AND commit_sha = %s",
                    (repository, commit_sha),
                )
                return cur.fetchone() is not None

    def count_snapshots(self) -> int:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM indexed_repositories")
                row = cur.fetchone()
                return int(row["cnt"]) if row else 0

    @staticmethod
    def _delete_snapshot_tx(cur: psycopg.Cursor, repository: str, commit_sha: str) -> dict[str, int]:
        cur.execute(
            "DELETE FROM code_chunks WHERE repository = %s AND commit_sha = %s",
            (repository, commit_sha),
        )
        chunks_del = max(0, cur.rowcount)
        cur.execute(
            "DELETE FROM file_dependencies WHERE repository = %s AND commit_sha = %s",
            (repository, commit_sha),
        )
        deps_del = max(0, cur.rowcount)
        cur.execute(
            "DELETE FROM symbol_references WHERE repository = %s AND commit_sha = %s",
            (repository, commit_sha),
        )
        refs_del = max(0, cur.rowcount)
        cur.execute(
            "DELETE FROM indexed_repositories WHERE repository = %s AND commit_sha = %s",
            (repository, commit_sha),
        )
        return {
            "chunks_deleted": chunks_del,
            "dependencies_deleted": deps_del,
            "references_deleted": refs_del,
        }

    def delete_snapshot(self, repository: str, commit_sha: str) -> dict[str, int] | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM indexed_repositories WHERE repository = %s AND commit_sha = %s",
                    (repository, commit_sha),
                )
                if cur.fetchone() is None:
                    return None
                return self._delete_snapshot_tx(cur, repository, commit_sha)

    def cleanup_expired_snapshots(self, retention_days: int) -> int:
        if retention_days <= 0:
            return 0

        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        removed = 0

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT repository, commit_sha, indexed_at FROM indexed_repositories")
                rows = cur.fetchall()
                for row in rows:
                    raw_ts = row["indexed_at"]
                    if not raw_ts:
                        continue
                    try:
                        parsed = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
                        if parsed.tzinfo is None:
                            parsed = parsed.replace(tzinfo=timezone.utc)
                    except ValueError:
                        continue
                    if parsed < cutoff:
                        self._delete_snapshot_tx(cur, row["repository"], row["commit_sha"])
                        removed += 1

        return removed

    def get_dependencies(self, repository: str, commit_sha: str) -> list[PersistedDependencyEdge]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM file_dependencies
                    WHERE repository = %s AND commit_sha = %s
                    ORDER BY source_path, start_line
                    """,
                    (repository, commit_sha),
                )
                rows = cur.fetchall()

        edges: list[PersistedDependencyEdge] = []
        for row in rows:
            try:
                items = json.loads(row["items_json"]) if row["items_json"] else []
            except ValueError:
                items = []
            edges.append(
                PersistedDependencyEdge(
                    repository=row["repository"],
                    commit_sha=row["commit_sha"],
                    source_path=row["source_path"],
                    import_source=row["import_source"],
                    module=row["module"],
                    resolved_path=row["resolved_path"],
                    classification=row["classification"],
                    items=items if isinstance(items, list) else [],
                    start_line=int(row["start_line"]),
                    end_line=int(row["end_line"]),
                )
            )
        return edges

    def get_chunks_for_file(
        self,
        repository: str,
        commit_sha: str,
        file_path: str,
        *,
        language: str | None = None,
    ) -> list[dict]:
        sql = (
            "SELECT * FROM code_chunks "
            "WHERE repository = %s AND commit_sha = %s AND file_path = %s"
        )
        params: list[object] = [repository, commit_sha, file_path]
        if language:
            sql += " AND LOWER(language) = LOWER(%s)"
            params.append(language)
        sql += " ORDER BY start_line, end_line"
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall()

    def get_parent_chunk(
        self,
        repository: str,
        commit_sha: str,
        parent_id: str,
    ) -> dict | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM code_chunks
                    WHERE repository = %s AND commit_sha = %s AND symbol_id = %s
                    LIMIT 1
                    """,
                    (repository, commit_sha, parent_id),
                )
                return cur.fetchone()

    def get_chunks_by_chunk_ids(self, chunk_ids: list[str]) -> dict[str, dict]:
        if not chunk_ids:
            return {}
        placeholders = ",".join("%s" for _ in chunk_ids)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT * FROM code_chunks WHERE chunk_id IN ({placeholders})",
                    chunk_ids,
                )
                rows = cur.fetchall()
        return {row["chunk_id"]: row for row in rows}

    def get_symbol_matches(
        self,
        *,
        repository: str | None,
        commit_sha: str | None,
        symbol_names: list[str],
        language: str | None = None,
        file_path: str | None = None,
        limit: int = 10,
    ) -> list[dict]:
        if not symbol_names:
            return []
        lowered = sorted({s.lower() for s in symbol_names if s})
        if not lowered:
            return []
        placeholders = ",".join("%s" for _ in lowered)
        clauses = [f"LOWER(symbol_name) IN ({placeholders})"]
        params: list[object] = list(lowered)
        if repository:
            clauses.append("repository = %s")
            params.append(repository)
        if commit_sha:
            clauses.append("commit_sha = %s")
            params.append(commit_sha)
        if language:
            clauses.append("LOWER(language) = LOWER(%s)")
            params.append(language)
        if file_path:
            clauses.append("file_path = %s")
            params.append(file_path)
        sql = (
            "SELECT * FROM code_chunks WHERE "
            + " AND ".join(clauses)
            + " ORDER BY file_path, start_line LIMIT %s"
        )
        params.append(max(1, limit))
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall()

    def get_snapshot_file_inventory(self, repository: str, commit_sha: str) -> dict[str, dict]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT file_path, file_sha, language, symbol_name, symbol_kind,
                           start_line, end_line, content
                    FROM code_chunks
                    WHERE repository = %s AND commit_sha = %s
                    ORDER BY file_path, start_line
                    """,
                    (repository, commit_sha),
                )
                rows = cur.fetchall()

        inventory: dict[str, dict] = {}
        for row in rows:
            path = row["file_path"]
            entry = inventory.setdefault(
                path,
                {
                    "file_sha": row["file_sha"],
                    "language": row["language"],
                    "symbols": {},
                },
            )
            sym_name = row["symbol_name"]
            if sym_name:
                entry["symbols"][sym_name] = {
                    "kind": row["symbol_kind"],
                    "start_line": int(row["start_line"]),
                    "end_line": int(row["end_line"]),
                    "content": row["content"],
                }
        return inventory
