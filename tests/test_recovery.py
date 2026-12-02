import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from index_recovery import export_records,write_new
class Recovery(unittest.TestCase):
    @patch.dict("os.environ",{"MEILI_BACKUP_KEY":"fixture"})
    @patch("index_recovery.request_json")
    def test_export(self,req):
        req.return_value={"total":1,"results":[{"url":"https://example.org/a","title":"Public","description":"Fixture"}]}
        raw,count=export_records();self.assertEqual(count,1);self.assertTrue(json.loads(raw)[0]["public"])
        req.return_value={"total":101,"results":[]}
        with self.assertRaises(ValueError):export_records()
    def test_create_only(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"backup.json";write_new(p,b"[]")
            self.assertEqual(p.stat().st_mode&0o777,0o600)
            with self.assertRaises(FileExistsError):write_new(p,b"not allowed")
            self.assertEqual(p.read_bytes(),b"[]")
