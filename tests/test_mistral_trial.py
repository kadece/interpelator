import os
import unittest
from unittest.mock import Mock, patch

from pipeline import mistral_trial as t


def document(id, date="2026-12-01", **extra):
    return {"id": id, "data": date, "tresc": "Pismo", "ocr_engine": "tesseract", **extra}


class SelectionTests(unittest.TestCase):
    def test_limit_unique_and_priorities(self):
        rows = [document(str(i), "2026-12-01") for i in range(1100)]
        rows += [rows[0], document("newer-docx", "2026-12-31") | {"ocr_engine": "docx"}]
        rows += [document("done", "2026-12-31", podsumowanie_pismo="OK", lok_wzmianki_zrodlo="llm")]
        weak = {"id": "weak", "data": "2026-12-31", "ocr_review": True, "pdf_pismo_url": "https://bip.warszawa.pl/scan.pdf"}
        rows += [weak, weak, {"id": "no-pdf", "ocr_review": True}]
        selected, ready, review = t.select({"ursus": rows}, 1000, 20)
        ids = [doc["id"] for _, doc in selected]
        self.assertEqual(len(ids), 1000)
        self.assertEqual(len(set(ids)), 1000)
        self.assertEqual((ready, review), (1101, 1))
        self.assertIn("weak", ids)
        self.assertNotIn("done", ids)
        self.assertNotIn("newer-docx", ids)
        self.assertNotIn("no-pdf", ids)

    def test_limits(self):
        for limit, review in [(1001, 20), (0, 0), (5, 6), (50, 21), (50, -1)]:
            with self.assertRaises(ValueError):
                t.select({}, limit, review)


class ProcessingTests(unittest.TestCase):
    def test_no_overwrite_manual_and_existing_summary(self):
        doc = document("one", podsumowanie_pismo="Gotowe", lokalizacja_status="reczna",
                       lokalizacje=[{"lat": 52.1, "lon": 20.1}], tresc_odpowiedzi="Odpowiedź")
        meter = Mock()
        meter.chat.return_value = {"pismo": "Inne", "odpowiedz": "Urząd odpowiada"}
        t.process(doc, meter, None)
        self.assertEqual(doc["podsumowanie_pismo"], "Gotowe")
        self.assertEqual(doc["podsumowanie_odpowiedz"], "Urząd odpowiada")
        self.assertEqual(doc["lokalizacje"], [{"lat": 52.1, "lon": 20.1}])
        meter.chat.assert_called_once()
        meter.scan.assert_not_called()

    def test_review_only_flagged_missing_and_then_enrich(self):
        doc = {"id": "weak", "ocr_review": True, "pdf_pismo_url": "url",
               "pdf_odpowiedz_url": "not-flagged", "status": "udzielono"}
        meter = Mock()
        meter.scan.return_value = "Odczytane pismo"
        meter.chat.side_effect = [{"pismo": "Radny pyta", "odpowiedz": ""},
                                 {"miejsca": []}]
        with patch.object(t.geo, "locate") as locate:
            t.process(doc, meter, None)
        meter.scan.assert_called_once_with("url")
        self.assertEqual(doc["ocr_engine"], "mistral-ocr")
        self.assertNotIn("ocr_review", doc)
        self.assertEqual(doc["lok_wzmianki_zrodlo"], "llm")
        locate.assert_called_once()
        self.assertEqual(meter.chat.call_count, 2)

    def test_done_does_not_call_api(self):
        doc = document("done", podsumowanie_pismo="OK", lok_wzmianki_zrodlo="llm")
        meter = Mock()
        t.process(doc, meter, None)
        self.assertEqual(meter.mock_calls, [])

    def test_partial_survives_api_stop(self):
        doc = document("part")
        meter = Mock()
        meter.chat.side_effect = [{"pismo": "Radny pyta", "odpowiedz": ""}, t.ApiStop("429")]
        with self.assertRaises(t.ApiStop):
            t.process(doc, meter, None)
        self.assertEqual(doc["podsumowanie_pismo"], "Radny pyta")
        self.assertNotIn("lok_wzmianki_zrodlo", doc)


class MeterTests(unittest.TestCase):
    @patch.dict(os.environ, {"MISTRAL_API_KEY": "test-key-not-real"})
    @patch.object(t.requests, "post")
    @patch.object(t.time, "sleep")
    def test_usage_and_limit_stop(self, sleep, post):
        good = Mock(status_code=200)
        good.json.return_value = {"model": "actual-model", "usage": {"prompt_tokens": 123,
            "completion_tokens": 45, "prompt_tokens_details": {"cached_tokens": 64}},
            "choices": [{"message": {"content": '{"pismo":"ok"}'}}]}
        ocr = Mock(status_code=200)
        ocr.json.return_value = {"model": "actual-ocr", "usage_info": {"pages_processed": 3},
                                 "pages": [{"markdown": "text"}]}
        post.side_effect = [good, ocr, Mock(status_code=429)]
        meter = t.Meter()
        self.assertEqual(meter.chat("test"), {"pismo": "ok"})
        with patch.object(t.http, "get_bytes", return_value=b"%PDF-1.0"):
            self.assertEqual(meter.scan("https://bip.warszawa.pl/test"), "text")
        with self.assertRaisesRegex(t.ApiStop, "HTTP 429"):
            meter.chat("test")
        self.assertEqual(meter.by_model["actual-model"]["prompt_tokens"], 123)
        self.assertEqual(meter.by_model["actual-model"]["cached_tokens"], 64)
        self.assertEqual(meter.by_model["actual-ocr"]["ocr_pages"], 3)
        self.assertEqual(post.call_count, 3)


if __name__ == "__main__":
    unittest.main()
