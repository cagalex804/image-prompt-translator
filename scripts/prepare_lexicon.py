import hashlib
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile

from lexicon import build_lexicon
from remote_zip import read_zip_member


ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "app" / "lexicon.sqlite3"
CSV_URL = (
    "https://raw.githubusercontent.com/SuzumiyaAkizuki/DanbooruSearchOnline/"
    "07d0d6a2b1186680da1cc5f0e78f2bd0dc892af6/origin_database/tags_enhanced.csv"
)
CSV_HASH = "1d6b844261d63bd8a25869876cd5b1a851e9a4e2b79da252e764a0dc8cf5314a"
RAG_ARCHIVE_URL = (
    "https://github.com/aerince/ComfyUI-Danbooru-RAG-Tags/releases/download/"
    "v1.0.0/ComfyUI-Danbooru-RAG-Tags-v1.0.0-full.zip"
)
RAG_MEMBER = "ComfyUI-Danbooru-RAG-Tags/danbooru_rag/data/danbooru_tags.xlsx"
RAG_HASH = "f55a707bd86b9a8aaa641527fd4355228f7c8fb29d47644a22142ee70e9b5c74"
DOWNLOAD_LIMIT = 16 * 1024 * 1024


def save_verified(path: Path, data: bytes, checksum: str) -> None:
    if hashlib.sha256(data).hexdigest() != checksum:
        raise ValueError(f"{path.name} did not match the expected SHA-256 digest")
    path.write_bytes(data)


def main() -> int:
    if DATABASE.is_file():
        return 0

    try:
        with TemporaryDirectory(prefix="lexicon-", dir=ROOT / ".local") as staging:
            staging = Path(staging)
            csv_path = staging / "DanbooruSearch.csv"
            xlsx_path = staging / "danbooru_tags.xlsx"
            database_path = staging / DATABASE.name

            print("Downloading DanbooruSearch glossary...", flush=True)
            with urlopen(CSV_URL, timeout=30) as response:
                csv_bytes = response.read(DOWNLOAD_LIMIT + 1)
            if len(csv_bytes) > DOWNLOAD_LIMIT:
                raise ValueError("The DanbooruSearch download exceeded the expected size")
            csv_text = csv_bytes.decode("gb18030").replace("\r\n", "\n")
            save_verified(csv_path, csv_text.encode("utf-8"), CSV_HASH)

            print("Downloading RAG Tags glossary...", flush=True)
            workbook = read_zip_member(RAG_ARCHIVE_URL, RAG_MEMBER, max_member_bytes=DOWNLOAD_LIMIT)
            save_verified(xlsx_path, workbook, RAG_HASH)

            print("Building the local tag index...", flush=True)
            stats = build_lexicon(csv_path, xlsx_path, database_path)
            database_path.replace(DATABASE)
            print(f"Tag index ready: {stats['tags']:,} tags.", flush=True)
        return 0
    except (OSError, ValueError, BadZipFile, KeyError, sqlite3.Error) as error:
        print(f"Could not prepare the glossary: {error}", file=sys.stderr)
        print("Check that python.org, github.com and raw.githubusercontent.com are reachable, then launch again.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
