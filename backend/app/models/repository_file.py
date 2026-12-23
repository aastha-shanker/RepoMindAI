
from pydantic import BaseModel


class RepositoryFile(BaseModel):
    path: str
    content: str
    size: int
    sha: str

    language: str = "unknown"
    file_type: str = "text"
