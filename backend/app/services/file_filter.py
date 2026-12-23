from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True)
class FilterDecision:
    """Result of evaluating a repository path against language-agnostic filter rules."""

    exclude: bool
    reason: str | None = None


class FileFilter:
    """Language-agnostic filter for excluding unsafe, generated, binary, or noisy paths.

    Never uses programming-language allowlists. Unknown extensions remain eligible.
    """

    EXCLUDED_DIRECTORIES = frozenset(
        {
            ".git",
            ".hg",
            ".svn",
            "node_modules",
            "bower_components",
            "venv",
            ".venv",
            "env",
            ".tox",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            ".cache",
            "htmlcov",
            "dist",
            "build",
            "out",
            "target",
            "coverage",
            ".next",
            ".nuxt",
            ".svelte-kit",
            ".gradle",
            ".terraform",
            ".idea",
            "vendor",
        }
    )

    EXCLUDED_LOCKFILES = frozenset(
        {
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "bun.lockb",
            "poetry.lock",
            "uv.lock",
            "pipfile.lock",
            "cargo.lock",
            "composer.lock",
            "gemfile.lock",
            "go.sum",
            "podfile.lock",
        }
    )

    SENSITIVE_FILE_NAMES = frozenset(
        {
            ".env",
            ".env.local",
            ".env.development",
            ".env.production",
            ".env.staging",
            ".env.test",
            ".npmrc",
            ".pypirc",
            ".netrc",
            ".htpasswd",
            ".pgpass",
            "id_rsa",
            "id_dsa",
            "id_ecdsa",
            "id_ed25519",
            "credentials",
            "credentials.json",
            "credentials.yaml",
            "credentials.yml",
            "secrets.json",
            "secrets.yaml",
            "secrets.yml",
            "service-account.json",
        }
    )

    SAFE_ENV_TEMPLATES = frozenset(
        {
            ".env.example",
            ".env.sample",
            ".env.template",
        }
    )

    SENSITIVE_EXTENSIONS = (
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".jks",
        ".keystore",
        ".kdbx",
        ".ovpn",
    )

    DATABASE_EXTENSIONS = (
        ".sqlite",
        ".sqlite3",
        ".db",
        ".db-journal",
        ".db-wal",
        ".db-shm",
        ".mdb",
    )

    GENERATED_OR_MINIFIED_SUFFIXES = (
        ".min.js",
        ".min.css",
        ".min.mjs",
        ".bundle.js",
        ".js.map",
        ".css.map",
        ".mjs.map",
        ".map",
        ".pyc",
        ".pyo",
        ".pyd",
        ".class",
        ".o",
        ".obj",
        ".tsbuildinfo",
    )

    BINARY_EXTENSIONS = (
        # Images
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".ico",
        ".webp",
        ".tiff",
        ".tif",
        ".avif",
        ".psd",
        # Audio / Video
        ".mp3",
        ".wav",
        ".ogg",
        ".flac",
        ".aac",
        ".mp4",
        ".mov",
        ".avi",
        ".mkv",
        ".webm",
        # Archives / Packages
        ".zip",
        ".tar",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".whl",
        ".jar",
        ".war",
        ".ear",
        ".egg",
        # Fonts
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        # Documents / Executables / Native binaries
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".wasm",
        ".lib",
        ".a",
        ".parquet",
        ".avro",
        ".pkl",
        ".pickle",
        ".npy",
        ".npz",
    )

    def evaluate(self, path: str) -> FilterDecision:
        """Evaluate whether a POSIX repository path should be excluded."""
        if not path or not path.strip():
            return FilterDecision(exclude=True, reason="empty_path")

        normalized = path.replace("\\", "/").strip("/")
        if not normalized:
            return FilterDecision(exclude=True, reason="empty_path")

        parts = normalized.split("/")
        directories = parts[:-1]
        filename = parts[-1].lower()

        for part in directories:
            lower_part = part.lower()
            if lower_part in self.EXCLUDED_DIRECTORIES or lower_part.endswith(".egg-info"):
                return FilterDecision(exclude=True, reason="excluded_directory")

        if filename in self.SAFE_ENV_TEMPLATES:
            return FilterDecision(exclude=False)

        if filename in self.SENSITIVE_FILE_NAMES:
            return FilterDecision(exclude=True, reason="sensitive_file")

        if filename.startswith(".env."):
            return FilterDecision(exclude=True, reason="sensitive_file")

        if filename.endswith(self.SENSITIVE_EXTENSIONS):
            return FilterDecision(exclude=True, reason="private_key_or_cert")

        if filename.endswith(self.DATABASE_EXTENSIONS):
            return FilterDecision(exclude=True, reason="database_file")

        if filename in self.EXCLUDED_LOCKFILES:
            return FilterDecision(exclude=True, reason="lockfile")

        if filename.endswith(self.GENERATED_OR_MINIFIED_SUFFIXES):
            return FilterDecision(exclude=True, reason="generated_or_minified")

        suffix = PurePosixPath(filename).suffix
        if suffix in self.BINARY_EXTENSIONS:
            return FilterDecision(exclude=True, reason="binary_extension")

        return FilterDecision(exclude=False)

    def should_exclude(self, path: str) -> bool:
        """Convenience boolean wrapper around evaluate()."""
        return self.evaluate(path).exclude
