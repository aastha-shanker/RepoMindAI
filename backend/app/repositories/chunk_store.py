import json
import math
import sqlite3
import struct
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator

from app.models.code_chunk import (
    CodeChunk,
    PersistedDependencyEdge,
    SearchFilters,
    SearchResult,
    SnapshotInfo,
)
from app.models.code_intelligence import FileDependency, SymbolReference


def _pack_vector(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def _unpack_vector(blob: bytes) -> list[float]:
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob))


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    if denom == 0.0:
        return 0.0
    return dot / denom


class ChunkStore:
    """Persistent SQLite storage for code chunks, float32 vectors, dependencies, and references.

    Provides idempotent indexing per (repository, commit_sha), exact cosine similarity
    search with metadata filtering, symbol lookup, and commit-isolated dependency edges.
    Requires no external DB dependency.
    """

    def __init__(self, db_path: str = "repomind_knowledge.db", busy_timeout_ms: int = 5000):
        self.db_path = db_path
        self.busy_timeout_ms = max(0, int(busy_timeout_ms))
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=max(0.0, self.busy_timeout_ms / 1000.0))
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(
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
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS code_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    repository TEXT NOT NULL,
                    commit_sha TEXT,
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
                    embedding_blob BLOB NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS file_dependencies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repository TEXT NOT NULL,
                    commit_sha TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    import_source TEXT NOT NULL,
                    module TEXT,
                    resolved_path TEXT,
                    classification TEXT NOT NULL,
                    items_json TEXT NOT NULL,
                    start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS symbol_references (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repository TEXT NOT NULL,
                    commit_sha TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    context_symbol_id TEXT,
                    start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chunks_repo_commit ON code_chunks(repository, commit_sha)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chunks_language ON code_chunks(language)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chunks_file_path ON code_chunks(file_path)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chunks_symbol_name ON code_chunks(symbol_name)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_deps_repo_commit_source "
                "ON file_dependencies(repository, commit_sha, source_path)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_deps_repo_commit_resolved "
                "ON file_dependencies(repository, commit_sha, resolved_path)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_refs_repo_commit_name "
                "ON symbol_references(repository, commit_sha, name)"
            )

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
        """Atomically and idempotently replace chunks (and optional graph edges/refs) for (repository, commit_sha)."""
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have identical length.")

        now_iso = datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM indexed_repositories WHERE repository = ? AND commit_sha = ?",
                (repository, commit_sha),
            ).fetchone()
            replaced = existing is not None

            conn.execute(
                "DELETE FROM code_chunks WHERE repository = ? AND commit_sha = ?",
                (repository, commit_sha),
            )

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

            conn.executemany(
                """
                INSERT OR REPLACE INTO code_chunks (
                    chunk_id, repository, commit_sha, file_path, file_sha,
                    language, file_type, chunk_type, symbol_id, symbol_name,
                    symbol_kind, parent_id, parent_name, start_line, end_line,
                    content, embedding_model, embedding_dim, embedding_blob
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

            if dependencies is not None:
                conn.execute(
                    "DELETE FROM file_dependencies WHERE repository = ? AND commit_sha = ?",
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
                    conn.executemany(
                        """
                        INSERT INTO file_dependencies (
                            repository, commit_sha, source_path, import_source, module,
                            resolved_path, classification, items_json, start_line, end_line
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        dep_rows,
                    )

            if references is not None:
                conn.execute(
                    "DELETE FROM symbol_references WHERE repository = ? AND commit_sha = ?",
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
                    conn.executemany(
                        """
                        INSERT INTO symbol_references (
                            repository, commit_sha, file_path, name, kind,
                            context_symbol_id, start_line, end_line
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        ref_rows,
                    )

            conn.execute(
                """
                INSERT OR REPLACE INTO indexed_repositories (
                    repository, commit_sha, tree_sha, embedding_model, chunk_count, indexed_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (repository, commit_sha, tree_sha, embedding_model, len(chunks), now_iso),
            )

        return len(chunks), replaced

    def count_chunks(self, filters: SearchFilters | None = None) -> int:
        where_sql, params = self._build_where(filters)
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM code_chunks {where_sql}",
                params,
            ).fetchone()
            return int(row["cnt"]) if row else 0

    @staticmethod
    def _build_where(filters: SearchFilters | None) -> tuple[str, list[object]]:
        if filters is None:
            return "", []
        clauses: list[str] = []
        params: list[object] = []
        if filters.repository:
            clauses.append("repository = ?")
            params.append(filters.repository)
        if filters.commit_sha:
            clauses.append("commit_sha = ?")
            params.append(filters.commit_sha)
        if filters.language:
            clauses.append("LOWER(language) = LOWER(?)")
            params.append(filters.language)
        if filters.file_path:
            clauses.append("file_path = ?")
            params.append(filters.file_path)
        if filters.symbol_name:
            clauses.append("LOWER(symbol_name) = LOWER(?)")
            params.append(filters.symbol_name)
        if not clauses:
            return "", []
        return "WHERE " + " AND ".join(clauses), params

    @staticmethod
    def _row_to_search_result(
        row: sqlite3.Row,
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
            start_line=row["start_line"],
            end_line=row["end_line"],
            content=row["content"],
            retrieval_source=retrieval_source,
            relation_type=relation_type,
            related_to_path=related_to_path,
            hop_distance=hop_distance,
        )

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
            rows = conn.execute(
                f"SELECT * FROM code_chunks {where_sql}",
                params,
            ).fetchall()

        total_searched = len(rows)
        scored: list[SearchResult] = []
        for row in rows:
            vec = _unpack_vector(row["embedding_blob"])
            score = cosine_similarity(query_embedding, vec)
            if score < min_score:
                continue
            scored.append(self._row_to_search_result(row, score=score))

        scored.sort(key=lambda r: (-r.score, r.file_path, r.start_line))
        return scored[: max(0, top_k)], total_searched

    def list_snapshots(self, repository: str | None = None) -> list[SnapshotInfo]:
        with self._connect() as conn:
            if repository:
                rows = conn.execute(
                    "SELECT * FROM indexed_repositories WHERE repository = ? ORDER BY indexed_at DESC",
                    (repository,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM indexed_repositories ORDER BY indexed_at DESC"
                ).fetchall()

            snapshots: list[SnapshotInfo] = []
            for row in rows:
                dep_cnt = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM file_dependencies WHERE repository = ? AND commit_sha = ?",
                    (row["repository"], row["commit_sha"]),
                ).fetchone()["cnt"]
                ref_cnt = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM symbol_references WHERE repository = ? AND commit_sha = ?",
                    (row["repository"], row["commit_sha"]),
                ).fetchone()["cnt"]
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
            row = conn.execute(
                "SELECT 1 FROM indexed_repositories WHERE repository = ? AND commit_sha = ?",
                (repository, commit_sha),
            ).fetchone()
            return row is not None

    def count_snapshots(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM indexed_repositories").fetchone()
            return int(row["cnt"]) if row else 0

    @staticmethod
    def _delete_snapshot_tx(conn: sqlite3.Connection, repository: str, commit_sha: str) -> dict[str, int]:
        chunks_del = conn.execute(
            "DELETE FROM code_chunks WHERE repository = ? AND commit_sha = ?",
            (repository, commit_sha),
        ).rowcount
        deps_del = conn.execute(
            "DELETE FROM file_dependencies WHERE repository = ? AND commit_sha = ?",
            (repository, commit_sha),
        ).rowcount
        refs_del = conn.execute(
            "DELETE FROM symbol_references WHERE repository = ? AND commit_sha = ?",
            (repository, commit_sha),
        ).rowcount
        conn.execute(
            "DELETE FROM indexed_repositories WHERE repository = ? AND commit_sha = ?",
            (repository, commit_sha),
        )
        return {
            "chunks_deleted": max(0, chunks_del),
            "dependencies_deleted": max(0, deps_del),
            "references_deleted": max(0, refs_del),
        }

    def delete_snapshot(self, repository: str, commit_sha: str) -> dict[str, int] | None:
        """Atomically delete a snapshot and all associated chunks, dependencies, and references."""
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM indexed_repositories WHERE repository = ? AND commit_sha = ?",
                (repository, commit_sha),
            ).fetchone()
            if existing is None:
                return None
            return self._delete_snapshot_tx(conn, repository, commit_sha)

    def cleanup_expired_snapshots(self, retention_days: int) -> int:
        """Delete snapshots older than retention_days (UTC) with cascading cleanup.

        If retention_days <= 0, automatic expiry is disabled and 0 is returned.
        """
        if retention_days <= 0:
            return 0

        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        removed = 0

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT repository, commit_sha, indexed_at FROM indexed_repositories"
            ).fetchall()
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
                    self._delete_snapshot_tx(conn, row["repository"], row["commit_sha"])
                    removed += 1

        return removed

    def get_dependencies(
        self,
        repository: str,
        commit_sha: str,
    ) -> list[PersistedDependencyEdge]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM file_dependencies
                WHERE repository = ? AND commit_sha = ?
                ORDER BY source_path, start_line
                """,
                (repository, commit_sha),
            ).fetchall()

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
    ) -> list[sqlite3.Row]:
        sql = (
            "SELECT * FROM code_chunks "
            "WHERE repository = ? AND commit_sha = ? AND file_path = ?"
        )
        params: list[object] = [repository, commit_sha, file_path]
        if language:
            sql += " AND LOWER(language) = LOWER(?)"
            params.append(language)
        sql += " ORDER BY start_line, end_line"
        with self._connect() as conn:
            return conn.execute(sql, params).fetchall()

    def get_parent_chunk(
        self,
        repository: str,
        commit_sha: str,
        parent_id: str,
    ) -> sqlite3.Row | None:
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT * FROM code_chunks
                WHERE repository = ? AND commit_sha = ? AND symbol_id = ?
                LIMIT 1
                """,
                (repository, commit_sha, parent_id),
            ).fetchone()

    def get_chunks_by_chunk_ids(self, chunk_ids: list[str]) -> dict[str, sqlite3.Row]:
        if not chunk_ids:
            return {}
        placeholders = ",".join("?" for _ in chunk_ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM code_chunks WHERE chunk_id IN ({placeholders})",
                chunk_ids,
            ).fetchall()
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
    ) -> list[sqlite3.Row]:
        if not symbol_names:
            return []
        lowered = sorted({s.lower() for s in symbol_names if s})
        if not lowered:
            return []
        placeholders = ",".join("?" for _ in lowered)
        clauses = [f"LOWER(symbol_name) IN ({placeholders})"]
        params: list[object] = list(lowered)
        if repository:
            clauses.append("repository = ?")
            params.append(repository)
        if commit_sha:
            clauses.append("commit_sha = ?")
            params.append(commit_sha)
        if language:
            clauses.append("LOWER(language) = LOWER(?)")
            params.append(language)
        if file_path:
            clauses.append("file_path = ?")
            params.append(file_path)
        sql = (
            "SELECT * FROM code_chunks WHERE "
            + " AND ".join(clauses)
            + " ORDER BY file_path, start_line LIMIT ?"
        )
        params.append(max(1, limit))
        with self._connect() as conn:
            return conn.execute(sql, params).fetchall()

    def get_snapshot_file_inventory(
        self,
        repository: str,
        commit_sha: str,
    ) -> dict[str, dict]:
        """Return per-file metadata (file_sha, language, symbols) for commit comparison."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT file_path, file_sha, language, symbol_name, symbol_kind,
                       start_line, end_line, content
                FROM code_chunks
                WHERE repository = ? AND commit_sha = ?
                ORDER BY file_path, start_line
                """,
                (repository, commit_sha),
            ).fetchall()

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
