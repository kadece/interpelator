import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import dzielnice as d, ocr


class DistrictOCR(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(d, "DATA_DIR", Path(tmp.name)))
        self.enterContext(patch("pipeline.gazetteer.load", return_value=None))
        self.enterContext(patch("pipeline.ocr.check_local"))
        self.enterContext(patch("pipeline.config.load_secrets"))
        self.enterContext(patch.dict("os.environ", {"MISTRAL_API_KEY": "test", "OCR_PROVIDER": "mistral"}))
        self.cloud = self.enterContext(patch("pipeline.ocr._ocr_mistral"))
        self.local = self.enterContext(patch("pipeline.ocr._ocr_tesseract"))
        self.chat = self.enterContext(patch("pipeline.llm.chat_json"))
        self.doc = dict(id="test", slug="test", pdf_pismo_url="p", status="udzielono", pdf_odpowiedz_url="a")
        d.save_documents("ursus", [self.doc])

    def batch(self, mode="local"):
        d.main(["process", "--mode", mode, "--dzielnica", "ursus", "--max-process", "1"])
        return d.load_documents("ursus")[0]

    def test_local_resume_review_and_enrich(self):
        printed = "Proszę poprawić oświetlenie uliczne przy przystanku autobusowym. " * 5
        self.local.side_effect = [printed, "W sprawie: xxx # ?!"]
        result = self.batch()
        self.assertEqual(result["tresc"], printed)
        self.assertTrue(result["ocr_odpowiedz_review"])
        self.assertNotIn("tresc_odpowiedzi", result)
        self.assertFalse(d._pending(result, "enrich"))
        self.batch()
        self.assertEqual(self.local.call_count, 2)
        self.cloud.assert_not_called()
        self.chat.assert_not_called()
        self.cloud.side_effect = RuntimeError("429")
        with self.assertRaises(RuntimeError):
            self.batch("review")
        self.assertTrue(d.load_documents("ursus")[0]["ocr_odpowiedz_review"])
        self.cloud.side_effect = None
        self.cloud.return_value = "Odpowiedź"
        result = self.batch("review")
        self.cloud.assert_called_with("a")
        self.assertEqual(result["tresc"], printed)
        self.assertEqual(result["tresc_odpowiedzi"], "Odpowiedź")
        self.assertFalse(d._pending(result, "review"))
        self.assertTrue(d._pending(result, "enrich"))
        with patch("pipeline.summarize.summarize") as summary, patch("pipeline.geo.locate") as locate:
            d._process_one(result, object(), "enrich")
            summary.assert_called_once()
            locate.assert_called_once()
        self.assertEqual(self.cloud.call_count, 2)

    def test_docx_and_dictionary(self):
        self.doc.update(docx_pismo_url="docx", tresc_odpowiedzi="Już odczytano")
        with patch("pipeline.ocr.text_from_docx", return_value=("tekst " * 50, "docx", 1)), \
                patch("pipeline.geo.locate") as locate:
            d._process_one(self.doc, object(), "local")
            self.assertFalse(locate.call_args.kwargs["use_llm"])
        self.local.assert_not_called()
        self.cloud.assert_not_called()
        self.assertEqual(self.doc["ocr_engine"], "docx")

    def test_no_implicit_paid_batch(self):
        for mode in ("review", "enrich"):
            with self.assertRaises(SystemExit):
                d.main(["process", "--mode", mode])
        self.cloud.assert_not_called()
        self.chat.assert_not_called()

    def test_network_failure_does_not_send_pdf_to_cloud(self):
        self.local.side_effect = RuntimeError("timeout")
        with self.assertRaises(SystemExit):
            self.batch()
        result = d.load_documents("ursus")[0]
        self.assertTrue(d._pending(result, "local"))
        self.assertFalse(d._pending(result, "review"))
        self.cloud.assert_not_called()

    def test_readable_heading_is_not_enough(self):
        self.assertTrue(ocr.needs_review("Urząd Dzielnicy Warszawa " * 80 + "w sprawie: ? 3"))
