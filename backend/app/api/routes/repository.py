import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, HttpUrl

from app.models.code_intelligence import RepositoryAnalysis
from app.models.repository import AnalyzeRepositoryResponse
from app.services.code_intelligence_service import CodeIntelligenceService
from app.services.github_service import (
    GitHubConnectionError,
    GitHubForbiddenError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubService,
    GitHubTimeoutError,
    GitHubUpstreamError,
)

router = APIRouter(
    prefix="/api/repository",
    tags=["Repository"],
)

github_service = GitHubService()
code_intelligence_service = CodeIntelligenceService()


class RepositoryRequest(BaseModel):
    url: HttpUrl


def parse_github_url(url: str) -> tuple[str, str]:
    pattern = (
        r"^https?://github\.com/"
        r"([A-Za-z0-9_.-]+)/"
        r"([A-Za-z0-9_.-]+)/?$"
    )

    match = re.match(pattern, url)

    if not match:
        raise ValueError("Invalid GitHub repository URL.")

    owner, raw_repo = match.groups()
    repo = raw_repo.removesuffix(".git")

    if owner in {"", ".", ".."} or repo in {"", ".", ".."}:
        raise ValueError("Invalid GitHub repository URL.")

    return owner, repo


@router.post("/analyze", response_model=AnalyzeRepositoryResponse)
async def analyze_repository(request: RepositoryRequest):
    try:
        owner, repo = parse_github_url(str(request.url))

        result = await github_service.ingest_repository(owner, repo)
        metadata = result["metadata"]
        commit_sha = result["commit_sha"]
        tree_sha = result["tree_sha"]
        tree_entries = result["tree_entries"]
        rate_limit = result["rate_limit"]

        if result["truncated"]:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "Repository tree is too large to retrieve "
                        "completely. Full ingestion is not supported yet."
                    ),
                    "repository": metadata["full_name"],
                    "default_branch": metadata["default_branch"],
                    "commit_sha": commit_sha,
                    "tree_sha": tree_sha,
                    "truncated": True,
                    "total_files_in_tree": len(tree_entries),
                },
            )

        collection = result["collection"]

        return AnalyzeRepositoryResponse(
            message="Repository source collected successfully",
            repository=metadata["full_name"],
            description=metadata.get("description"),
            language=metadata.get("language"),
            stars=metadata["stargazers_count"],
            default_branch=metadata["default_branch"],
            total_files_in_tree=len(tree_entries),
            collected_files=collection["total_files"],
            total_source_size_bytes=collection["total_size"],
            skipped_files=collection["skipped_files"],
            source_files=collection["files"],
            commit_sha=commit_sha,
            tree_sha=tree_sha,
            diagnostics=collection["diagnostics"],
            rate_limit=rate_limit,
        )

    except HTTPException:
        raise

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    except GitHubNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=error.message,
        )

    except GitHubRateLimitError as error:
        headers = {}
        if error.rate_limit and error.rate_limit.retry_after_seconds is not None:
            headers["Retry-After"] = str(error.rate_limit.retry_after_seconds)
        raise HTTPException(
            status_code=429,
            detail=error.message,
            headers=headers or None,
        )

    except GitHubForbiddenError as error:
        raise HTTPException(
            status_code=403,
            detail=error.message,
        )

    except GitHubTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail=error.message,
        )

    except (GitHubConnectionError, GitHubUpstreamError) as error:
        raise HTTPException(
            status_code=502,
            detail=error.message,
        )


@router.post("/structure", response_model=RepositoryAnalysis)
async def analyze_repository_structure(request: RepositoryRequest):
    """Ingest a repository snapshot (Stage 2) and extract structural code intelligence (Stage 3)."""
    try:
        owner, repo = parse_github_url(str(request.url))

        result = await github_service.ingest_repository(owner, repo)
        metadata = result["metadata"]
        commit_sha = result["commit_sha"]
        tree_sha = result["tree_sha"]
        tree_entries = result["tree_entries"]

        if result["truncated"]:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "Repository tree is too large to retrieve "
                        "completely. Full ingestion is not supported yet."
                    ),
                    "repository": metadata["full_name"],
                    "default_branch": metadata["default_branch"],
                    "commit_sha": commit_sha,
                    "tree_sha": tree_sha,
                    "truncated": True,
                    "total_files_in_tree": len(tree_entries),
                },
            )

        collection = result["collection"]
        return code_intelligence_service.analyze_repository(
            repository=metadata["full_name"],
            files=collection["files"],
            commit_sha=commit_sha,
            tree_sha=tree_sha,
        )

    except HTTPException:
        raise

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        )

    except GitHubNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail=error.message,
        )

    except GitHubRateLimitError as error:
        headers = {}
        if error.rate_limit and error.rate_limit.retry_after_seconds is not None:
            headers["Retry-After"] = str(error.rate_limit.retry_after_seconds)
        raise HTTPException(
            status_code=429,
            detail=error.message,
            headers=headers or None,
        )

    except GitHubForbiddenError as error:
        raise HTTPException(
            status_code=403,
            detail=error.message,
        )

    except GitHubTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail=error.message,
        )

    except (GitHubConnectionError, GitHubUpstreamError) as error:
        raise HTTPException(
            status_code=502,
            detail=error.message,
        )
