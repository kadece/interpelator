"""Zakres płatnej pracy (OCR, model): próbka nie może przerobić całej bazy."""
from pipeline import classify, llm, run


def _doc(doc_id, data, **extra):
    base = {"id": doc_id, "data": data, "pdf_pismo_url": "http://x/%s.pdf" % doc_id, "status": "w toku"}
    base.update(extra)
    return base


def _done(doc_id, data):
    return _doc(doc_id, data, tresc="tekst", tematy_llm_proba=True, lok_wzmianki_zrodlo="llm",
                podsumowanie_pismo="ok")


def test_sample_scope_limits_paid_work_to_sample():
    documents = [_doc("a", "2025-01-01"), _doc("b", "2025-02-01"), _doc("c", "2025-03-01")]
    assert run.select_paid(documents, {"b"}) == {"b"}
    assert run.select_paid(documents, None) == {"a", "b", "c"}


def test_max_process_takes_newest_pending_and_skips_done():
    documents = [_doc("old", "2024-01-01"), _done("newest", "2025-06-01"),
                 _doc("new", "2025-05-01"), _doc("mid", "2025-01-01")]
    assert run.select_paid(documents, None, max_process=2) == {"new", "mid"}


def test_paid_plan_counts_ocr_and_model():
    documents = [_doc("a", "2025-01-01", status="udzielono", pdf_odpowiedz_url="http://x/o.pdf"),
                 _done("b", "2025-01-02"), _doc("c", "2025-01-03", pdf_pismo_url=None)]
    plan = run.paid_plan(documents, {"a", "b"})
    assert plan == {"pisma": 2, "ocr_pism": 1, "ocr_odpowiedzi": 1, "do_modelu": 1}


def test_ocr_skips_documents_outside_paid_scope(monkeypatch):
    calls = []
    monkeypatch.setattr(run.ocr, "ocr_pdf", lambda url: calls.append(url) or ("tekst", "fake", 1.0))
    catalog = {"a": _doc("a", "2025-01-01"), "b": _doc("b", "2025-01-02")}
    run._ocr_documents(catalog, {"b"})
    assert calls == ["http://x/b.pdf"]
    assert catalog["b"]["tresc"] == "tekst" and not catalog["a"].get("tresc")


def test_failed_llm_classification_is_retried_later(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    def boom(*args, **kwargs):
        raise RuntimeError("LLM HTTP 429")

    monkeypatch.setattr(llm, "chat_json", boom)
    document = {"id": "x", "temat": "Dziura w jezdni", "tresc": "Prosze o naprawe nawierzchni"}
    classify.classify(document, classify.load_taxonomy(), use_llm=True)
    assert not document.get("tematy_llm_proba")  # następny przebieg spróbuje znowu
    assert document["tematy"]  # tymczasem kategorie ze słownika


def test_summary_tolerates_nested_json(monkeypatch):
    from pipeline import summarize
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: {"pismo": {"temat": "Radny pyta o chodnik."},
                                                            "odpowiedz": ["Zarząd", "odpowiada."]})
    document = {"id": "x", "temat": "chodnik", "tresc": "..."}
    summarize.summarize(document)
    assert document["podsumowanie_pismo"] == "Radny pyta o chodnik."
    assert document["podsumowanie_odpowiedz"] == "Zarząd odpowiada."


def test_clean_summary_strips_signature_and_title():
    from pipeline.summarize import clean_summary
    assert clean_summary("UD-XI-WOR.0003.115.2026 14.10.2026 Nasadzenia drzew przy ul. Kolorowej 17 "
                         "Radny pyta o stan drzew.") == "Radny pyta o stan drzew."
    assert clean_summary("14.10.2026 UD-XI-WOR.0003.114.2026 zapytanie połączenie do metra Karolin "
                         "Radny pyta o analizę.") == "Radny pyta o analizę."
    assert clean_summary("Radna pyta o oświetlenie. Zarząd odpowiada.") == "Radna pyta o oświetlenie. Zarząd odpowiada."
    assert clean_summary("27.10.2026 Urząd Dzielnicy informuje, że...") == "Urząd Dzielnicy informuje, że..."


def test_detail_page_not_refetched_just_for_missing_ocr():
    answered = {"status": "udzielono", "pdf_pismo_url": "p", "pdf_odpowiedz_url": "o"}
    assert run._detail_needed(answered, False) is False          # OCR weźmie linki z bazy
    assert run._detail_needed({"status": "w toku"}, False) is True  # odpowiedź może nadpłynąć
    assert run._detail_needed({"status": "udzielono", "pdf_pismo_url": "p"}, False) is True
    assert run._detail_needed(None, False) is True


def test_refetch_keeps_llm_categories():
    llm_doc = {"id": "a", "tematy": ["drogi i chodniki"], "tematy_zrodlo": "llm", "tematy_llm_proba": True, "tresc": "x"}
    assert run.needs_classify(llm_doc, {"a"}, paid=False) is False
    assert run.needs_classify(llm_doc, {"a"}, paid=True) is False
    plain = {"id": "b", "tematy": ["inne"], "tematy_zrodlo": "slownik", "tresc": "x"}
    assert run.needs_classify(plain, {"b"}, paid=False) is True
    assert run.needs_classify(plain, set(), paid=True) is True      # raz z modelem
    assert run.needs_classify({"id": "c"}, set(), paid=False) is True


def test_new_pdf_resets_llm_category_flag():
    existing = {"pdf_pismo_url": "old", "tresc": "t", "tematy_llm_proba": True}
    run._merge(existing, {"pdf_pismo_url": "new"}, "2026-12-01")
    assert existing["tresc"] is None and existing["tematy_llm_proba"] is False
