from app.models.code_chunk import (
    CommitComparisonResponse,
    FileChangeSummary,
    ImpactedFile,
    SymbolChangeSummary,
)
from app.repositories.chunk_store import ChunkStore
from app.services.dependency_graph import DependencyGraph


class SnapshotNotFoundError(Exception):
    """Raised when one or both requested commit snapshots are not indexed."""


class CommitDiffService:
    """Compares two indexed commit snapshots and assesses dependency-based impact."""

    def __init__(self, chunk_store: ChunkStore):
        self.chunk_store = chunk_store

    def compare_snapshots(
        self,
        *,
        repository: str,
        base_commit_sha: str,
        target_commit_sha: str,
        max_impact_hops: int = 2,
    ) -> CommitComparisonResponse:
        if not self.chunk_store.snapshot_exists(repository, base_commit_sha):
            raise SnapshotNotFoundError(
                f"Base snapshot '{repository}@{base_commit_sha}' is not indexed."
            )
        if not self.chunk_store.snapshot_exists(repository, target_commit_sha):
            raise SnapshotNotFoundError(
                f"Target snapshot '{repository}@{target_commit_sha}' is not indexed."
            )

        base_inv = self.chunk_store.get_snapshot_file_inventory(repository, base_commit_sha)
        target_inv = self.chunk_store.get_snapshot_file_inventory(repository, target_commit_sha)

        base_paths = set(base_inv.keys())
        target_paths = set(target_inv.keys())

        added_files: list[FileChangeSummary] = []
        removed_files: list[FileChangeSummary] = []
        modified_files: list[FileChangeSummary] = []
        unchanged_files = 0

        for path in sorted(target_paths - base_paths):
            info = target_inv[path]
            sym_changes = [
                SymbolChangeSummary(
                    symbol_name=name,
                    symbol_kind=sym["kind"],
                    change_type="added",
                    base_lines=None,
                    target_lines=(sym["start_line"], sym["end_line"]),
                )
                for name, sym in sorted(info["symbols"].items())
            ]
            added_files.append(
                FileChangeSummary(
                    file_path=path,
                    change_type="added",
                    language=info["language"],
                    base_file_sha=None,
                    target_file_sha=info["file_sha"],
                    symbol_changes=sym_changes,
                )
            )

        for path in sorted(base_paths - target_paths):
            info = base_inv[path]
            sym_changes = [
                SymbolChangeSummary(
                    symbol_name=name,
                    symbol_kind=sym["kind"],
                    change_type="removed",
                    base_lines=(sym["start_line"], sym["end_line"]),
                    target_lines=None,
                )
                for name, sym in sorted(info["symbols"].items())
            ]
            removed_files.append(
                FileChangeSummary(
                    file_path=path,
                    change_type="removed",
                    language=info["language"],
                    base_file_sha=info["file_sha"],
                    target_file_sha=None,
                    symbol_changes=sym_changes,
                )
            )

        for path in sorted(base_paths & target_paths):
            base_info = base_inv[path]
            target_info = target_inv[path]
            if base_info["file_sha"] == target_info["file_sha"]:
                unchanged_files += 1
                continue

            symbol_changes = self._diff_symbols(base_info["symbols"], target_info["symbols"])
            modified_files.append(
                FileChangeSummary(
                    file_path=path,
                    change_type="modified",
                    language=target_info["language"],
                    base_file_sha=base_info["file_sha"],
                    target_file_sha=target_info["file_sha"],
                    symbol_changes=symbol_changes,
                )
            )

        changed_paths = {f.file_path for f in modified_files} | {f.file_path for f in removed_files}
        impacted_files = self._compute_impact(
            repository=repository,
            base_commit_sha=base_commit_sha,
            target_commit_sha=target_commit_sha,
            changed_paths=changed_paths,
            max_hops=max_impact_hops,
        )

        summary = (
            f"Compared {repository}@{base_commit_sha[:7]}..{target_commit_sha[:7]}: "
            f"{len(added_files)} added, {len(removed_files)} removed, "
            f"{len(modified_files)} modified, {unchanged_files} unchanged, "
            f"{len(impacted_files)} potentially impacted dependent file(s)."
        )

        return CommitComparisonResponse(
            repository=repository,
            base_commit_sha=base_commit_sha,
            target_commit_sha=target_commit_sha,
            added_files=added_files,
            removed_files=removed_files,
            modified_files=modified_files,
            unchanged_files=unchanged_files,
            impacted_files=impacted_files,
            summary=summary,
        )

    @staticmethod
    def _diff_symbols(base_symbols: dict, target_symbols: dict) -> list[SymbolChangeSummary]:
        changes: list[SymbolChangeSummary] = []
        base_names = set(base_symbols.keys())
        target_names = set(target_symbols.keys())

        for name in sorted(target_names - base_names):
            sym = target_symbols[name]
            changes.append(
                SymbolChangeSummary(
                    symbol_name=name,
                    symbol_kind=sym["kind"],
                    change_type="added",
                    target_lines=(sym["start_line"], sym["end_line"]),
                )
            )
        for name in sorted(base_names - target_names):
            sym = base_symbols[name]
            changes.append(
                SymbolChangeSummary(
                    symbol_name=name,
                    symbol_kind=sym["kind"],
                    change_type="removed",
                    base_lines=(sym["start_line"], sym["end_line"]),
                )
            )
        for name in sorted(base_names & target_names):
            b = base_symbols[name]
            t = target_symbols[name]
            if b["content"] != t["content"] or b["start_line"] != t["start_line"] or b["end_line"] != t["end_line"]:
                changes.append(
                    SymbolChangeSummary(
                        symbol_name=name,
                        symbol_kind=t["kind"],
                        change_type="modified",
                        base_lines=(b["start_line"], b["end_line"]),
                        target_lines=(t["start_line"], t["end_line"]),
                    )
                )
        return changes

    def _compute_impact(
        self,
        *,
        repository: str,
        base_commit_sha: str,
        target_commit_sha: str,
        changed_paths: set[str],
        max_hops: int,
    ) -> list[ImpactedFile]:
        if not changed_paths:
            return []

        # Combine edges from both base and target snapshots so dependents of removed files are captured.
        edges = self.chunk_store.get_dependencies(repository, target_commit_sha)
        edges.extend(self.chunk_store.get_dependencies(repository, base_commit_sha))
        if not edges:
            return []

        graph = DependencyGraph(edges)
        impact_map: dict[str, dict] = {}

        for changed in sorted(changed_paths):
            for nb in graph.incoming_dependents(changed, max_hops=max_hops):
                if nb.file_path in changed_paths:
                    continue
                entry = impact_map.setdefault(
                    nb.file_path,
                    {"impacted_by": set(), "hop_distance": nb.hop_distance},
                )
                entry["impacted_by"].add(changed)
                entry["hop_distance"] = min(entry["hop_distance"], nb.hop_distance)

        return sorted(
            [
                ImpactedFile(
                    file_path=path,
                    impacted_by=sorted(info["impacted_by"]),
                    hop_distance=info["hop_distance"],
                    relation_type="imported_by",
                )
                for path, info in impact_map.items()
            ],
            key=lambda item: (item.hop_distance, item.file_path),
        )
