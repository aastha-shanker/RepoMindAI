from collections import deque
from dataclasses import dataclass, field

from app.models.code_chunk import PersistedDependencyEdge


@dataclass(frozen=True)
class DependencyNeighbor:
    """Neighbor file reached during bounded dependency graph traversal."""

    file_path: str
    relation_type: str  # "imports" | "imported_by"
    related_to_path: str
    hop_distance: int
    imported_items: tuple[str, ...] = field(default_factory=tuple)


class DependencyGraph:
    """Lightweight in-memory graph over internal dependency edges for one commit snapshot."""

    def __init__(self, edges: list[PersistedDependencyEdge]):
        self._outgoing: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
        self._incoming: dict[str, list[tuple[str, tuple[str, ...]]]] = {}

        for edge in edges:
            if edge.classification != "internal" or not edge.resolved_path:
                continue
            if edge.source_path == edge.resolved_path:
                continue
            items = tuple(edge.items) if edge.items else ()
            self._outgoing.setdefault(edge.source_path, []).append((edge.resolved_path, items))
            self._incoming.setdefault(edge.resolved_path, []).append((edge.source_path, items))

    def outgoing_dependencies(
        self,
        file_path: str,
        *,
        max_hops: int = 1,
    ) -> list[DependencyNeighbor]:
        return self._traverse(file_path, self._outgoing, "imports", max_hops=max_hops)

    def incoming_dependents(
        self,
        file_path: str,
        *,
        max_hops: int = 1,
    ) -> list[DependencyNeighbor]:
        return self._traverse(file_path, self._incoming, "imported_by", max_hops=max_hops)

    def expand_seed_files(
        self,
        seed_paths: list[str],
        *,
        max_hops: int = 1,
        max_neighbors: int = 8,
    ) -> list[DependencyNeighbor]:
        """Expand seed paths across both outgoing imports and incoming dependents.

        Cycle-safe, deterministic, excludes seed paths themselves, and respects hop/neighbor caps.
        """
        bounded_hops = max(0, min(2, max_hops))
        if bounded_hops == 0 or max_neighbors <= 0 or not seed_paths:
            return []

        seed_set = set(seed_paths)
        best_by_path: dict[str, DependencyNeighbor] = {}

        for seed in seed_paths:
            neighbors = (
                self.outgoing_dependencies(seed, max_hops=bounded_hops)
                + self.incoming_dependents(seed, max_hops=bounded_hops)
            )
            for nb in neighbors:
                if nb.file_path in seed_set:
                    continue
                existing = best_by_path.get(nb.file_path)
                if existing is None or nb.hop_distance < existing.hop_distance:
                    best_by_path[nb.file_path] = nb

        ranked = sorted(
            best_by_path.values(),
            key=lambda n: (n.hop_distance, 0 if n.relation_type == "imports" else 1, n.file_path),
        )
        return ranked[:max_neighbors]

    @staticmethod
    def _traverse(
        start_path: str,
        adjacency: dict[str, list[tuple[str, tuple[str, ...]]]],
        relation_type: str,
        *,
        max_hops: int,
    ) -> list[DependencyNeighbor]:
        bounded_hops = max(0, min(2, max_hops))
        if bounded_hops == 0:
            return []

        visited = {start_path}
        queue: deque[tuple[str, int, str]] = deque([(start_path, 0, start_path)])
        results: list[DependencyNeighbor] = []

        while queue:
            current, depth, origin = queue.popleft()
            if depth >= bounded_hops:
                continue
            for neighbor_path, items in adjacency.get(current, []):
                if neighbor_path in visited:
                    continue
                visited.add(neighbor_path)
                next_depth = depth + 1
                results.append(
                    DependencyNeighbor(
                        file_path=neighbor_path,
                        relation_type=relation_type,
                        related_to_path=origin if depth == 0 else current,
                        hop_distance=next_depth,
                        imported_items=items,
                    )
                )
                queue.append((neighbor_path, next_depth, current))

        return results
