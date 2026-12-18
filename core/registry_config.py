"""SyncWatch - configurable server registry settings.

The public server list is stored in a GitHub repository's JSON file. No
repository is hardcoded: users configure their own repository, branch and
file path in Settings, or via environment variables:

    SYNCWATCH_SERVERS_REPO     e.g. "your-name/your-repo"
    SYNCWATCH_SERVERS_BRANCH   default: "main"
    SYNCWATCH_SERVERS_PATH     default: "syncwatch_servers.json"
"""
from dataclasses import dataclass
import os
from urllib.parse import quote

ENV_REPO = "SYNCWATCH_SERVERS_REPO"
ENV_BRANCH = "SYNCWATCH_SERVERS_BRANCH"
ENV_PATH = "SYNCWATCH_SERVERS_PATH"

DEFAULT_BRANCH = "main"
DEFAULT_PATH = "syncwatch_servers.json"


def normalize_repo(value: str) -> str:
    """Normalize a GitHub repository value to ``owner/repo``.

    Accepts ``owner/repo``, ``https://github.com/owner/repo`` and ``.git``
    suffixes. Returns an empty string when the value is not a valid repo.
    """
    text = (value or "").strip()
    if not text:
        return ""
    lower = text.lower()
    for prefix in (
        "https://github.com/",
        "http://github.com/",
        "https://www.github.com/",
        "http://www.github.com/",
        "github.com/",
        "www.github.com/",
    ):
        if lower.startswith(prefix):
            text = text[len(prefix):]
            break
    text = text.split("?", 1)[0].split("#", 1)[0].strip("/")
    if text.lower().endswith(".git"):
        text = text[:-4]
    parts = [part for part in text.split("/") if part]
    if len(parts) < 2:
        return ""
    return f"{parts[0]}/{parts[1]}"


def normalize_branch(value: str) -> str:
    """Normalize a Git branch name, falling back to ``main``."""
    return (value or "").strip() or DEFAULT_BRANCH


def normalize_path(value: str) -> str:
    """Normalize a repository file path, falling back to the default path."""
    text = (value or "").strip().replace("\\", "/").strip("/")
    return text or DEFAULT_PATH


@dataclass(frozen=True)
class ServerRegistryConfig:
    """Where SyncWatch reads/writes its server list."""

    repo: str = ""
    branch: str = DEFAULT_BRANCH
    path: str = DEFAULT_PATH

    @property
    def configured(self) -> bool:
        return bool(self.repo)

    @property
    def api_url(self) -> str:
        """GitHub Contents API URL (without the ref query)."""
        if not self.repo:
            return ""
        path = quote(self.path, safe="/")
        return f"https://api.github.com/repos/{self.repo}/contents/{path}"

    @property
    def api_get_url(self) -> str:
        """GitHub Contents API URL for reading from the configured branch."""
        if not self.repo:
            return ""
        ref = quote(self.branch, safe="")
        return f"{self.api_url}?ref={ref}"

    @property
    def raw_url(self) -> str:
        """Raw.githubusercontent.com URL for reading the configured file."""
        if not self.repo:
            return ""
        branch = quote(self.branch, safe="/")
        path = quote(self.path, safe="/")
        return f"https://raw.githubusercontent.com/{self.repo}/{branch}/{path}"


def resolve_server_registry_config(
    repo: str | None = None,
    branch: str | None = None,
    path: str | None = None,
) -> ServerRegistryConfig:
    """Resolve registry settings from arguments with environment fallbacks."""
    repo_value = repo if (repo or "").strip() else os.environ.get(ENV_REPO, "")
    branch_value = branch if (branch or "").strip() else os.environ.get(ENV_BRANCH, "")
    path_value = path if (path or "").strip() else os.environ.get(ENV_PATH, "")
    return ServerRegistryConfig(
        repo=normalize_repo(repo_value),
        branch=normalize_branch(branch_value),
        path=normalize_path(path_value),
    )


def setup_instructions() -> str:
    """Return a short user-facing configuration message."""
    return (
        "Server list is not configured. Open Settings and enter your own "
        "GitHub repository (owner/repo), branch, and server-list JSON path "
        "(or set SYNCWATCH_SERVERS_REPO, SYNCWATCH_SERVERS_BRANCH, and "
        "SYNCWATCH_SERVERS_PATH). Configure server host / cloudflare with "
        "the same repository so your server appears in your own list."
    )
