"""Cricsheet data downloader.

Downloads ZIP archives of ball-by-ball JSON match data and the player
registry CSV from cricsheet.org, saving to data/raw/.
"""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path  # noqa: TC003 — used at runtime

import httpx

logger = logging.getLogger(__name__)

BASE_URL = "https://cricsheet.org/downloads"

# ZIP archives keyed by (format, gender) -> filename
ZIP_FILES: list[str] = [
    "tests_male_json.zip",
    "odis_male_json.zip",
    "t20s_male_json.zip",
    "tests_female_json.zip",
    "odis_female_json.zip",
    "t20s_female_json.zip",
]

PEOPLE_CSV_URL = f"{BASE_URL}/people.csv"


def _extract_dir_name(zip_name: str) -> str:
    """Derive the extraction directory name from a zip filename.

    'tests_male_json.zip' -> 'tests_male'
    """
    return zip_name.removesuffix("_json.zip")


def _download_file(
    client: httpx.Client,
    url: str,
    dest: Path,
    *,
    if_modified: bool = True,
) -> bool:
    """Download a file, optionally skipping if not modified.

    Returns True if a new file was downloaded.
    """
    headers: dict[str, str] = {}
    if if_modified and dest.exists():
        # Use file mtime as If-Modified-Since
        from email.utils import formatdate

        mtime = dest.stat().st_mtime
        headers["If-Modified-Since"] = formatdate(mtime, usegmt=True)

    logger.info("Downloading %s ...", url)
    with client.stream("GET", url, headers=headers) as response:
        if response.status_code == 304:
            logger.info("  Not modified, skipping: %s", dest.name)
            return False

        response.raise_for_status()

        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb") as f:
            for chunk in response.iter_bytes(chunk_size=65_536):
                f.write(chunk)

    size_mb = dest.stat().st_size / (1024 * 1024)
    logger.info("  Saved %s (%.1f MB)", dest.name, size_mb)
    return True


def _extract_zip(zip_path: Path, extract_to: Path) -> int:
    """Extract a ZIP archive and return the number of files extracted."""
    extract_to.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = [m for m in zf.namelist() if m.endswith(".json")]
        zf.extractall(extract_to, members=members)
        logger.info("  Extracted %d JSON files to %s", len(members), extract_to.name)
        return len(members)


def download_cricsheet(data_dir: Path) -> None:
    """Download and extract all Cricsheet ZIP archives.

    Args:
        data_dir: Root data directory (e.g. Path("data")).
                  ZIPs saved to data/raw/, extracted to data/raw/{format}/.
    """
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    total_files = 0
    with httpx.Client(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True) as client:
        for zip_name in ZIP_FILES:
            url = f"{BASE_URL}/{zip_name}"
            zip_path = raw_dir / zip_name
            extract_dir = raw_dir / _extract_dir_name(zip_name)

            downloaded = _download_file(client, url, zip_path)

            # Extract if newly downloaded or extraction dir is missing
            if downloaded or not extract_dir.exists():
                count = _extract_zip(zip_path, extract_dir)
                total_files += count
            else:
                existing = len(list(extract_dir.glob("*.json")))
                logger.info("  Using cached %s (%d files)", extract_dir.name, existing)
                total_files += existing

    logger.info("Total match files available: %d", total_files)


def download_player_registry(data_dir: Path) -> Path:
    """Download people.csv player registry.

    Args:
        data_dir: Root data directory.

    Returns:
        Path to the downloaded people.csv file.
    """
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    dest = raw_dir / "people.csv"

    with httpx.Client(timeout=httpx.Timeout(30.0), follow_redirects=True) as client:
        _download_file(client, PEOPLE_CSV_URL, dest)

    return dest
