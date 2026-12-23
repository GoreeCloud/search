"""Offline extraction adapter. No HTTP client, URL fetch or filesystem input."""
from dataclasses import dataclass
from hashlib import sha256
from trafilatura import extract

MAX_INPUT_BYTES = 512 * 1024
MAX_OUTPUT_CHARS = 128 * 1024
ENGINE = "trafilatura/2.4.0"

@dataclass(frozen=True, slots=True)
class Extraction:
    text: str
    sha256: str
    engine: str = ENGINE

def extract_html(html: bytes) -> Extraction | None:
    """Accept already retrieved UTF-8 HTML bytes; return plain text only."""
    if type(html) is not bytes or not html or len(html) > MAX_INPUT_BYTES:
        raise ValueError("invalid input size or type")
    decoded = html.decode("utf-8", errors="strict")
    if "\x00" in decoded:
        raise ValueError("invalid HTML: NUL")
    text = extract(decoded, output_format="txt", include_comments=False,
                   include_links=False, include_images=False, deduplicate=False)
    if not text:
        return None
    if len(text) > MAX_OUTPUT_CHARS:
        raise ValueError("output exceeds bound")
    return Extraction(text=text, sha256=sha256(html).hexdigest())
