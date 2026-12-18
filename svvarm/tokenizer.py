"""Load cached vocabulary without network access."""

import hashlib
import os
import tempfile
from pathlib import Path

import tiktoken


def offline_tokenizer():
    # tiktoken normally downloads missing (or corrupt) ranks on first use.
    # Check the published cl100k_base cache key and digest before loading.
    directory = os.environ.get(
        "TIKTOKEN_CACHE_DIR",
        os.environ.get(
            "DATA_GYM_CACHE_DIR", os.path.join(tempfile.gettempdir(), "data-gym-cache")
        ),
    )
    url = "https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken"
    path = Path(directory) / hashlib.sha1(url.encode()).hexdigest()
    digest = "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"
    if (
        not directory
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != digest
    ):
        raise SystemExit(
            "cl100k_base is not cached. Run 'svvarm benchmark' once with network access to cache the public vocabulary."
        )
    return tiktoken.get_encoding("cl100k_base")
