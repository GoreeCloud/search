"""Development-only stdin-to-JSON extraction interface."""
import json
import sys
from dataclasses import asdict
from adapters.extraction import MAX_INPUT_BYTES, extract_html

def main() -> int:
    try:
        result = extract_html(sys.stdin.buffer.read(MAX_INPUT_BYTES + 1))
    except (ValueError, UnicodeError):
        print("invalid or oversized extraction input", file=sys.stderr)
        return 2
    print(json.dumps(asdict(result) if result else None, ensure_ascii=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
