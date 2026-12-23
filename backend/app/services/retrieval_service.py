import re

from app.core.config import Settings, get_settings
from app.models.code_chunk import SearchFilters, SearchResponse, SearchResult
from app.repositories.chunk_store import ChunkStore
from app.services.dependency_graph import DependencyGraph
from app.services.embedding_service import EmbeddingProvider, create_embedding_provider


_IDENTIFIER_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b")
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "what", "where",
        "when", "which", "how", "does", "are", "was", "were", "have", "has",
        "had", "can", "could", "should", "would", "will", "about", "into",
        "file", "files", "code", "function", "class", "method", "module",
        "import", "imports", "used", "using", "defined", "define", "called",
        "call", "repo", "repository", "project", "change", "changes", "impact",
    }
)


def extract_query_symbols(query: str) -> list[str]:
    """Extract likely code symbol identifiers from a natural-language query."""
    candidates: list[str] = []
    seen: set[str] = set()
    for match in _IDENTIFIER_RE.findall(query):
        lower = match.lower()
        if lower in _STOPWORDS or lower in seen:
            continue
        seen.add(lower)
        candidates.append(match)
    return candidates


class RetrievalService:
    """Semantic, symbol-aware, and dependency-aware retrieval over indexed chunks."""

    def __init__(
        self,
        chunk_store: ChunkStore,
        embedding_provider: EmbeddingProvider | None = None,
        settings: Settings | None = None,
    ):
        self.chunk_store = chunk_store
        self._embedding_provider = embedding_provider
        self.settings = settings or get_settings()

    def _get_provider(self) -> EmbeddingProvider:
        if self._embedding_provider is not None:
            return self._embedding_provider
        return create_embedding_provider(self.settings)

    async def search(
        self,
        *,
        query: str,
        filters: SearchFilters | None = None,
        top_k: int | None = None,
        min_score: float | None = None,
        expand_dependencies: bool | None = None,
        symbol_aware: bool | None = None,
        expand_context: bool | None = None,
        max_dependency_hops: int | None = None,
        max_expanded_chunks: int | None = None,
        max_context_chars: int | None = None,
    ) -> SearchResponse:
        cleaned_query = query.strip()
        if not cleaned_query:
            raise ValueError("Search query must not be empty.")

        effective_top_k = min(
            max(1, top_k if top_k is not None else self.settings.retrieval_default_top_k),
            self.settings.retrieval_max_top_k,
        )
        effective_min_score = (
            min_score if min_score is not None else self.settings.retrieval_min_score
        )
        do_expand_deps = (
            expand_dependencies
            if expand_dependencies is not None
            else self.settings.retrieval_expand_dependencies
        )
        do_symbol_aware = (
            symbol_aware
            if symbol_aware is not None
            else (self.settings.retrieval_symbol_aware or bool(filters and filters.symbol_name))
        )
        do_expand_ctx = (
            expand_context
            if expand_context is not None
            else self.settings.retrieval_expand_context
        )
        hop_limit = max(
            0,
            min(
                2,
                max_dependency_hops
                if max_dependency_hops is not None
                else self.settings.retrieval_max_dependency_hops,
            ),
        )
        expand_limit = max(
            0,
            max_expanded_chunks
            if max_expanded_chunks is not None
            else self.settings.retrieval_max_expanded_chunks,
        )
        char_budget = max(
            500,
            max_context_chars
            if max_context_chars is not None
            else self.settings.retrieval_max_context_chars,
        )

        # Short-circuit cleanly when the index has no matching chunks.
        available_chunks = self.chunk_store.count_chunks(filters)
        if available_chunks == 0:
            return SearchResponse(
                query=cleaned_query,
                total_chunks_searched=0,
                results=[],
                message="No indexed chunks matched the search scope.",
            )

        provider = self._get_provider()
        vectors = await provider.embed_texts([cleaned_query])
        if not vectors or not vectors[0]:
            return SearchResponse(
                query=cleaned_query,
                total_chunks_searched=0,
                results=[],
                message="Embedding provider returned an empty query vector.",
            )

        results, total_searched = self.chunk_store.search(
            query_embedding=vectors[0],
            filters=filters,
            top_k=effective_top_k,
            min_score=effective_min_score,
        )

        if not (do_expand_deps or do_symbol_aware or do_expand_ctx):
            return SearchResponse(
                query=cleaned_query,
                total_chunks_searched=total_searched,
                results=results,
            )

        by_id: dict[str, SearchResult] = {r.chunk_id: r for r in results}
        matched_symbols: set[str] = set()
        expanded_added: list[SearchResult] = []
        used_chars = sum(len(r.content) for r in results)

        # 1. Symbol-aware boosting and matching
        if do_symbol_aware:
            query_symbols = (
                [filters.symbol_name]
                if filters and filters.symbol_name
                else extract_query_symbols(cleaned_query)
            )
            lowered_targets = {s.lower() for s in query_symbols if s}

            for hit in results:
                if hit.symbol_name and hit.symbol_name.lower() in lowered_targets:
                    hit.score = min(1.0, hit.score + self.settings.retrieval_symbol_match_boost)
                    hit.relation_type = "symbol_match"
                    matched_symbols.add(hit.symbol_name)

            sym_rows = self.chunk_store.get_symbol_matches(
                repository=filters.repository if filters else None,
                commit_sha=filters.commit_sha if filters else None,
                symbol_names=query_symbols,
                language=filters.language if filters else None,
                file_path=filters.file_path if filters else None,
                limit=max(1, expand_limit),
            )
            base_score = results[0].score if results else 0.7
            for row in sym_rows:
                cid = row["chunk_id"]
                if cid in by_id or len(expanded_added) >= expand_limit:
                    continue
                content_len = len(row["content"])
                if used_chars + content_len > char_budget:
                    continue
                candidate = self.chunk_store._row_to_search_result(
                    row,
                    score=min(0.99, base_score * 0.9),
                    retrieval_source="symbol",
                    relation_type="symbol_match",
                    related_to_path=None,
                    hop_distance=0,
                )
                by_id[cid] = candidate
                expanded_added.append(candidate)
                used_chars += content_len
                if candidate.symbol_name:
                    matched_symbols.add(candidate.symbol_name)

        # 2. Context expansion: parent class/container & adjacent chunks within same commit
        if do_expand_ctx and results and len(expanded_added) < expand_limit:
            seed_chunk_rows = self.chunk_store.get_chunks_by_chunk_ids(
                [r.chunk_id for r in results]
            )
            for seed in results:
                if len(expanded_added) >= expand_limit:
                    break
                if not seed.commit_sha:
                    continue
                seed_row = seed_chunk_rows.get(seed.chunk_id)
                if seed_row is None:
                    continue

                parent_id = seed_row["parent_id"]
                if parent_id:
                    parent_row = self.chunk_store.get_parent_chunk(
                        seed.repository, seed.commit_sha, parent_id
                    )
                    if parent_row is not None and parent_row["chunk_id"] not in by_id:
                        content_len = len(parent_row["content"])
                        if used_chars + content_len <= char_budget:
                            parent_hit = self.chunk_store._row_to_search_result(
                                parent_row,
                                score=seed.score * 0.85,
                                retrieval_source="context",
                                relation_type="parent_symbol",
                                related_to_path=seed.file_path,
                                hop_distance=1,
                            )
                            by_id[parent_hit.chunk_id] = parent_hit
                            expanded_added.append(parent_hit)
                            used_chars += content_len

                if len(expanded_added) >= expand_limit:
                    break

                file_rows = self.chunk_store.get_chunks_for_file(
                    seed.repository,
                    seed.commit_sha,
                    seed.file_path,
                    language=filters.language if filters else None,
                )
                for row in file_rows:
                    if len(expanded_added) >= expand_limit:
                        break
                    cid = row["chunk_id"]
                    if cid in by_id:
                        continue
                    is_adjacent = (
                        row["end_line"] >= seed.start_line - 15
                        and row["start_line"] <= seed.end_line + 15
                    )
                    if not is_adjacent:
                        continue
                    content_len = len(row["content"])
                    if used_chars + content_len > char_budget:
                        continue
                    adj_hit = self.chunk_store._row_to_search_result(
                        row,
                        score=seed.score * 0.8,
                        retrieval_source="context",
                        relation_type="adjacent",
                        related_to_path=seed.file_path,
                        hop_distance=1,
                    )
                    by_id[cid] = adj_hit
                    expanded_added.append(adj_hit)
                    used_chars += content_len

        # 3. Dependency-aware expansion (strictly isolated per (repository, commit_sha))
        if do_expand_deps and results and hop_limit > 0 and len(expanded_added) < expand_limit:
            decay = self.settings.retrieval_dependency_score_decay
            seeds_by_snapshot: dict[tuple[str, str], list[SearchResult]] = {}
            for hit in results:
                if hit.commit_sha:
                    seeds_by_snapshot.setdefault((hit.repository, hit.commit_sha), []).append(hit)

            for (repo_name, commit_sha), snap_seeds in seeds_by_snapshot.items():
                if len(expanded_added) >= expand_limit:
                    break
                edges = self.chunk_store.get_dependencies(repo_name, commit_sha)
                if not edges:
                    continue
                graph = DependencyGraph(edges)
                seed_paths = list(dict.fromkeys(s.file_path for s in snap_seeds))
                seed_score_by_path = {}
                for s in snap_seeds:
                    seed_score_by_path[s.file_path] = max(
                        seed_score_by_path.get(s.file_path, 0.0), s.score
                    )

                neighbors = graph.expand_seed_files(
                    seed_paths,
                    max_hops=hop_limit,
                    max_neighbors=expand_limit,
                )
                for nb in neighbors:
                    if len(expanded_added) >= expand_limit:
                        break
                    file_rows = self.chunk_store.get_chunks_for_file(
                        repo_name,
                        commit_sha,
                        nb.file_path,
                        language=filters.language if filters else None,
                    )
                    if not file_rows:
                        continue

                    chosen = self._select_neighbor_chunk(file_rows, nb.imported_items, by_id)
                    if chosen is None:
                        continue

                    content_len = len(chosen["content"])
                    if used_chars + content_len > char_budget:
                        continue

                    origin_score = seed_score_by_path.get(nb.related_to_path, snap_seeds[0].score)
                    score = origin_score * (decay ** nb.hop_distance)
                    dep_hit = self.chunk_store._row_to_search_result(
                        chosen,
                        score=score,
                        retrieval_source="dependency",
                        relation_type=nb.relation_type,
                        related_to_path=nb.related_to_path,
                        hop_distance=nb.hop_distance,
                    )
                    by_id[dep_hit.chunk_id] = dep_hit
                    expanded_added.append(dep_hit)
                    used_chars += content_len

        combined = list(by_id.values())
        combined.sort(key=lambda r: (r.hop_distance > 0, -r.score, r.file_path, r.start_line))

        return SearchResponse(
            query=cleaned_query,
            total_chunks_searched=total_searched,
            results=combined,
            expanded_chunks=len(expanded_added),
            matched_symbols=sorted(matched_symbols),
        )

    @staticmethod
    def _select_neighbor_chunk(rows: list, imported_items: tuple[str, ...], existing: dict):
        """Prefer a symbol chunk matching an imported item, then any symbol chunk, then first chunk."""
        wanted = {item.lower() for item in imported_items if item}
        candidates = [r for r in rows if r["chunk_id"] not in existing]
        if not candidates:
            return None
        if wanted:
            for row in candidates:
                sym = row["symbol_name"]
                if sym and sym.lower() in wanted:
                    return row
        for row in candidates:
            if row["chunk_type"] == "symbol":
                return row
        return candidates[0]
