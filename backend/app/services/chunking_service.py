import hashlib
import re

from app.core.config import Settings, get_settings
from app.models.code_chunk import CodeChunk
from app.models.code_intelligence import CodeSymbol, FileAnalysis, RepositoryAnalysis
from app.models.repository_file import RepositoryFile


_HEADING_RE = re.compile(r"^#{1,6}\s+\S")


def compute_chunk_id(
    *,
    repository: str,
    commit_sha: str | None,
    file_path: str,
    symbol_id: str | None,
    start_line: int,
    end_line: int,
    part_index: int,
) -> str:
    """Compute a deterministic SHA-256 chunk identifier."""
    payload = "|".join(
        [
            repository,
            commit_sha or "",
            file_path,
            symbol_id or "",
            str(start_line),
            str(end_line),
            str(part_index),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ChunkingService:
    """Creates boundary-aware, deterministic CodeChunk objects from Stage 3 analysis."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def chunk_repository(
        self,
        *,
        analysis: RepositoryAnalysis,
        files: list[RepositoryFile],
    ) -> list[CodeChunk]:
        files_by_path = {f.path: f for f in files}
        chunks: list[CodeChunk] = []

        for fa in analysis.files:
            repo_file = files_by_path.get(fa.file_path)
            if repo_file is None or not repo_file.content.strip():
                continue

            file_chunks = self._chunk_file(
                repository=analysis.repository,
                commit_sha=analysis.commit_sha,
                analysis=fa,
                content=repo_file.content,
            )
            chunks.extend(file_chunks)

        return chunks

    def _chunk_file(
        self,
        *,
        repository: str,
        commit_sha: str | None,
        analysis: FileAnalysis,
        content: str,
    ) -> list[CodeChunk]:
        lines = content.splitlines()
        if not lines:
            return []

        if analysis.symbols:
            return self._chunk_by_symbols(
                repository=repository,
                commit_sha=commit_sha,
                analysis=analysis,
                lines=lines,
            )

        if analysis.file_type == "documentation" and analysis.file_path.lower().endswith((".md", ".mdx")):
            heading_chunks = self._chunk_by_headings(
                repository=repository,
                commit_sha=commit_sha,
                analysis=analysis,
                lines=lines,
            )
            if heading_chunks:
                return heading_chunks

        return self._chunk_by_line_window(
            repository=repository,
            commit_sha=commit_sha,
            analysis=analysis,
            lines=lines,
            base_start_line=1,
            chunk_type="generic",
            symbol=None,
        )

    def _chunk_by_symbols(
        self,
        *,
        repository: str,
        commit_sha: str | None,
        analysis: FileAnalysis,
        lines: list[str],
    ) -> list[CodeChunk]:
        chunks: list[CodeChunk] = []
        parent_ids_with_children = {s.parent_id for s in analysis.symbols if s.parent_id}

        for sym in analysis.symbols:
            start_idx = max(0, sym.location.start_line - 1)
            end_idx = min(len(lines), sym.location.end_line)
            if start_idx >= end_idx:
                continue

            sym_lines = lines[start_idx:end_idx]
            sym_text = "\n".join(sym_lines)

            # If a container (e.g. large class) has child method symbols and exceeds max size,
            # skip emitting the entire container body so child methods carry clean focused chunks.
            if sym.id in parent_ids_with_children and len(sym_text) > self.settings.chunk_max_chars:
                continue

            chunks.extend(
                self._chunk_by_line_window(
                    repository=repository,
                    commit_sha=commit_sha,
                    analysis=analysis,
                    lines=sym_lines,
                    base_start_line=start_idx + 1,
                    chunk_type="symbol",
                    symbol=sym,
                )
            )

        if not chunks:
            return self._chunk_by_line_window(
                repository=repository,
                commit_sha=commit_sha,
                analysis=analysis,
                lines=lines,
                base_start_line=1,
                chunk_type="generic",
                symbol=None,
            )

        return chunks

    def _chunk_by_headings(
        self,
        *,
        repository: str,
        commit_sha: str | None,
        analysis: FileAnalysis,
        lines: list[str],
    ) -> list[CodeChunk]:
        sections: list[tuple[int, list[str]]] = []
        current_start = 1
        current_lines: list[str] = []

        for idx, line in enumerate(lines, start=1):
            if _HEADING_RE.match(line) and current_lines:
                sections.append((current_start, current_lines))
                current_start = idx
                current_lines = [line]
            else:
                current_lines.append(line)

        if current_lines:
            sections.append((current_start, current_lines))

        chunks: list[CodeChunk] = []
        for sec_start, sec_lines in sections:
            if not "\n".join(sec_lines).strip():
                continue
            chunks.extend(
                self._chunk_by_line_window(
                    repository=repository,
                    commit_sha=commit_sha,
                    analysis=analysis,
                    lines=sec_lines,
                    base_start_line=sec_start,
                    chunk_type="heading",
                    symbol=None,
                )
            )
        return chunks

    def _chunk_by_line_window(
        self,
        *,
        repository: str,
        commit_sha: str | None,
        analysis: FileAnalysis,
        lines: list[str],
        base_start_line: int,
        chunk_type: str,
        symbol: CodeSymbol | None,
    ) -> list[CodeChunk]:
        max_chars = max(100, self.settings.chunk_max_chars)
        overlap = max(0, self.settings.chunk_overlap_lines)

        chunks: list[CodeChunk] = []
        idx = 0
        part_index = 0
        n = len(lines)

        while idx < n:
            char_count = 0
            end_idx = idx
            while end_idx < n:
                line_len = len(lines[end_idx]) + 1
                if end_idx > idx and char_count + line_len > max_chars:
                    break
                char_count += line_len
                end_idx += 1

            window_lines = lines[idx:end_idx]
            text = "\n".join(window_lines)
            if len(text) > max_chars and end_idx - idx == 1:
                text = text[:max_chars]

            start_line = base_start_line + idx
            end_line = base_start_line + end_idx - 1

            if text.strip():
                chunk_id = compute_chunk_id(
                    repository=repository,
                    commit_sha=commit_sha,
                    file_path=analysis.file_path,
                    symbol_id=symbol.id if symbol else None,
                    start_line=start_line,
                    end_line=end_line,
                    part_index=part_index,
                )
                chunks.append(
                    CodeChunk(
                        chunk_id=chunk_id,
                        repository=repository,
                        commit_sha=commit_sha,
                        file_path=analysis.file_path,
                        file_sha=analysis.file_sha,
                        language=analysis.language,
                        file_type=analysis.file_type,
                        chunk_type=chunk_type,
                        symbol_id=symbol.id if symbol else None,
                        symbol_name=symbol.name if symbol else None,
                        symbol_kind=symbol.kind if symbol else None,
                        parent_id=symbol.parent_id if symbol else None,
                        parent_name=symbol.parent_name if symbol else None,
                        start_line=start_line,
                        end_line=end_line,
                        content=text,
                    )
                )
                part_index += 1

            if end_idx >= n:
                break
            next_idx = max(idx + 1, end_idx - overlap)
            idx = next_idx

        return chunks
