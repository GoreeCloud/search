import hashlib
import json
import unittest
from unittest.mock import patch
from index_bundle import build,parse,restore,canonical,settings_subset
SETTINGS={"searchableAttributes":["title","description"],"displayedAttributes":["url","title","description"],"rankingRules":["words","typo","proximity","attribute","sort","exactness"],"stopWords":["the"],"synonyms":{"orchid":["flower"]}}
DOC={"url":"https://example.org/a","title":"Orchid","description":"Public fixture","public":True}
class Bundle(unittest.TestCase):
    @patch("index_bundle.read_settings",return_value=SETTINGS)
    @patch("index_bundle.export_records",return_value=(json.dumps([DOC]).encode(),1))
    @patch.dict("os.environ",{"MEILI_BACKUP_KEY":"fixture"})
    def test_roundtrip_and_tamper(self,records,settings):
        raw,n=build();data,docs=parse(raw);self.assertEqual(n,1);self.assertEqual(docs[0]["title"],"Orchid")
        x=json.loads(raw);x["records"][0]["title"]="changed"
        with self.assertRaises(ValueError):parse(canonical(x))
        x.pop("sha256");x["settings"]["embedders"]={"danger":"not accepted"}
        x["sha256"]=hashlib.sha256(canonical(x)).hexdigest()
        with self.assertRaises(ValueError):parse(canonical(x))
    def test_settings_minimization(self):
        for bad in (dict(SETTINGS,searchableAttributes=["secret"]),dict(SETTINGS,rankingRules=["external:asc"]),dict(SETTINGS,synonyms={"x":["a"]*21})):
            with self.assertRaises(ValueError):settings_subset(bad)
    @patch("index_bundle.update_settings")
    @patch("index_bundle.export_records",return_value=(b"[]",1))
    @patch.dict("os.environ",{"MEILI_BACKUP_KEY":"read","MEILI_SETTINGS_RESTORE_KEY":"settings","MEILI_INGEST_KEY":"write"},clear=True)
    def test_nonempty_denial(self,records,update):
        with self.assertRaises(ValueError):restore({"settings":SETTINGS},[])
        update.assert_not_called()
