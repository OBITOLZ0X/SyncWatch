"""SyncWatch - server registry settings.

By default SyncWatch fetches the official public server list from the
SyncWatch repository. Users who host their own server can override the
source in Settings (or via environment variables):

    SYNCWATCH_SERVERS_REPO     e.g. "your-name/your-repo"
    SYNCWATCH_SERVERS_BRANCH   default: "main"
    SYNCWATCH_SERVERS_PATH     default: "syncwatch_servers.json"

Leave the settings blank to keep using the official server list.
"""
from dataclasses import dataclass
import os
from urllib.parse import quote

ENV_REPO = "SYNCWATCH_SERVERS_REPO"
ENV_BRANCH = "SYNCWATCH_SERVERS_BRANCH"
ENV_PATH = "SYNCWATCH_SERVERS_PATH"

# Official public server list used when no custom repository is configured.
DEFAULT_REPO = "OBITOLZ0X/SyncWatch"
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
    def is_default(self) -> bool:
        """True when using the official SyncWatch server list."""
        return (
            self.repo == DEFAULT_REPO
            and self.branch == DEFAULT_BRANCH
            and self.path == DEFAULT_PATH
        )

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
    """Resolve registry settings from arguments with environment fallbacks.

    When neither an explicit repository nor ``SYNCWATCH_SERVERS_REPO`` is
    provided, the official SyncWatch server list is used.
    """
    repo_value = repo if (repo or "").strip() else os.environ.get(ENV_REPO, "")
    branch_value = branch if (branch or "").strip() else os.environ.get(ENV_BRANCH, "")
    path_value = path if (path or "").strip() else os.environ.get(ENV_PATH, "")
    normalized_repo = normalize_repo(repo_value)
    if not normalized_repo:
        # Blank/invalid repository means "use the official server list".
        return ServerRegistryConfig(
            repo=DEFAULT_REPO,
            branch=DEFAULT_BRANCH,
            path=DEFAULT_PATH,
        )
    return ServerRegistryConfig(
        repo=normalized_repo,
        branch=normalize_branch(branch_value),
        path=normalize_path(path_value),
    )


def setup_instructions() -> str:
    """Return a short user-facing configuration message."""
    return (
        "Could not load the server list. Check your internet connection, or "
        "open Settings and optionally enter your own GitHub repository "
        "(owner/repo), branch, and server-list JSON path. Leave those fields "
        "blank to use the official SyncWatch server list."
    )
