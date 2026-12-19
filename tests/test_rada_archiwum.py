import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from pipeline import run


class Archive(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("pipeline.wsad.pending_ids", return_value={"busy"}))
        self.enterContext(patch("pipeline.ocr.check_local"))
        self.cloud = self.enterContext(patch("pipeline.ocr._ocr_mistral"))
        self.doc = dict(id="old", data="07.05.2024", pdf_pismo_url="p",
                        status="udzielono", pdf_odpowiedz_url="a")

    def test_drain_skips_failed_and_busy(self):
        catalog = {k: dict(self.doc, id=k, pdf_pismo_url=k, status="oczekuje")
                   for k in ("a", "b", "c", "busy", "outside")}
        scope = {"a", "b", "c", "busy"}
        def read(url, docx, *, local_only):
            self.assertTrue(local_only)
            if url == "c":
                raise RuntimeError("timeout")
            return "Treść pisma " * 20, "docx", 1
        with patch("pipeline.ocr.document_text", side_effect=read) as mock:
            changed = run._drain_local(catalog, {"c"}, scope, 1, Mock(), float("inf"))
        self.assertEqual(changed, {"a", "b"})
        self.assertEqual(mock.call_count, 3)
        self.assertEqual(run.select_ocr(list(catalog.values()), scope, None, "local"), {"c"})
        self.cloud.assert_not_called()

    def test_drain_stops_inside_batch(self):
        catalog = {k: dict(self.doc, id=k, status="oczekuje") for k in ("a", "b")}
        checkpoint = Mock()
        with patch("pipeline.run.time.monotonic", side_effect=[0, 1, 5]), \
                patch("pipeline.ocr.document_text", return_value=("Tekst", "docx", 1)):
            changed = run._drain_local(catalog, set(catalog), None, 2, checkpoint, 5)
        checkpoint.assert_called_once()
        self.assertEqual(changed, {"a"})
        self.assertEqual(run.select_ocr(list(catalog.values()), None, None, "local"), {"b"})

    def test_queue(self):
        rows = [self.doc, dict(self.doc, id="busy"), dict(self.doc, id="new", data="2026-01-01")]
        self.assertEqual(run.select_ocr(rows, None, 1, "local"), {"new"})
        rows[-1].update(tresc="ok", tresc_odpowiedzi="ok")
        self.assertEqual(run.select_ocr(rows, None, 1, "local"), {"old"})
        self.assertFalse(run.select_ocr(rows, {"new"}, 1, "local"))

    def test_separate_attachments(self):
        with patch("pipeline.ocr._ocr_tesseract", side_effect=["?", "Odpowiedź urzędu " * 20]):
            run._process_ocr({"old": self.doc}, {"old"}, "local", Mock())
        self.cloud.assert_not_called()
        self.assertFalse(run.select_ocr([self.doc], None, 1, "local"))
        self.assertTrue(self.doc["ocr_review"])
        self.cloud.return_value = "Wynik"
        run._process_ocr({"old": self.doc}, {"old"}, "review", Mock())
        self.cloud.assert_called_once_with("p")
        self.assertFalse(run.select_ocr([self.doc], None, 1, "review"))
        self.assertEqual(self.doc["tresc_odpowiedzi"], "Odpowiedź urzędu " * 20)

    def test_legacy_windows_call_and_resume(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(run.config, "DATA_DIR", Path(tmp.name)))
        self.enterContext(patch("sys.argv", ["run", "--nowsze-niz-dni", "60", "--max-process", "1",
                                              "--no-geo"]))
        for name in ("config.load_secrets", "kluby.load_clubs", "kluby.load_radni", "kluby.assign",
                     "classify.load_taxonomy", "classify.classify", "classify.apply_overrides",
                     "classify.load_overrides", "build.build_site", "http.get_text", "llm.available"):
            self.enterContext(patch("pipeline." + name))
        self.enterContext(patch.object(run, "write_review", return_value=""))
        self.enterContext(patch("pipeline.parse.parse_detail", side_effect=lambda *a: dict(self.doc, numer=1)))
        entries = [dict(id="old", slug="old", url_bip="url", typ="interpelacja")]
        with patch("pipeline.fetch.fetch_all", return_value=entries) as fetch, \
                patch("pipeline.ocr._ocr_tesseract", return_value="Temat pisma " * 20) as read, \
                patch("pipeline.llm.chat_json") as chat:
            run._main()
            run._main()
            self.assertEqual(fetch.call_args.kwargs["date_from"], "2024-05-01")
            self.assertEqual(read.call_count, 2)
            chat.assert_not_called()
            self.cloud.assert_not_called()
            self.assertEqual(len(run.load_documents()), 1)
