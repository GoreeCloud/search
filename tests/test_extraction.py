import unittest
from hashlib import sha256
from unittest.mock import patch
from adapters.extraction import extract_html, MAX_INPUT_BYTES

ARTICLE = (b"<html><head><title>Fixture</title></head><body><article>"
           b"<h1>Independent discovery</h1><p>The synthetic garden research "
           b"collection contains ordinary sample text for a local extraction "
           b"test. The second sentence explains why this document is useful "
           b"for testing the original adapter without accessing the web.</p>"
           b"<p>Every test uses fictional content and checks the source digest. "
           b"Search should retrieve useful documents with transparent provenance "
           b"and predictable behavior on this local test fixture.</p>"
           b"</article><script>EXCLUDE_THIS_SCRIPT</script></body></html>")

class ExtractionTests(unittest.TestCase):
    def test_extract_plain_text(self):
        result = extract_html(ARTICLE)
        self.assertIsNotNone(result)
        self.assertIn("synthetic garden research", result.text)
        self.assertNotIn("EXCLUDE_THIS_SCRIPT", result.text)
        self.assertEqual(result.sha256, sha256(ARTICLE).hexdigest())
    def test_reject_empty_oversize_wrong_type(self):
        for value in (b"", b"x" * (MAX_INPUT_BYTES + 1), "html"):
            with self.subTest(value_type=type(value)):
                with self.assertRaises(ValueError): extract_html(value)
    def test_reject_bad_utf8_and_nul(self):
        for value in (b"\xff", b"<p>\x00</p>"):
            with self.assertRaises(ValueError): extract_html(value)
    def test_no_url_or_image_output(self):
        data = ARTICLE.replace(b"</article>", b'<img src="https://example.invalid/pixel"></article>')
        result = extract_html(data)
        self.assertNotIn("example.invalid", result.text)
    def test_repeat_is_independent(self):
        self.assertEqual(extract_html(ARTICLE), extract_html(ARTICLE))
    def test_output_limit(self):
        with patch("adapters.extraction.extract", return_value="x" * (128*1024+1)):
            with self.assertRaises(ValueError): extract_html(ARTICLE)

if __name__ == "__main__": unittest.main()
