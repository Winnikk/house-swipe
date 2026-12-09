import os
from pathlib import Path


def load_dotenv(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = (
        line.split("=", 1)
        for line in path.read_text().splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    return {key.strip(): value.strip().strip("\"'") for key, value in pairs}


def setting(name: str, default: str) -> str:
    return os.environ.get(name) or load_dotenv(Path(".env")).get(name) or default


def db_path() -> Path:
    return Path(setting("HOUSE_SWIPE_DB", "data/private/house.db"))


def photos_dir() -> Path:
    return Path(setting("HOUSE_SWIPE_PHOTOS", "data/private/photos"))


def profile_path() -> Path:
    local = Path("config/profile.local.yaml")
    fallback = local if local.exists() else Path("config/profile.example.yaml")
    return Path(setting("HOUSE_SWIPE_PROFILE", str(fallback)))
