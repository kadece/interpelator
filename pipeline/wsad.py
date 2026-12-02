"""Tryb wsadowy Mistrala (Batch API): OCR i model o połowę taniej, wyniki do doby później.

Do dużych partii (dokładanie starszych lat). Automat tygodniowy zostaje w trybie zwykłym.

    python -m pipeline.wsad plan                 # bez kosztów: co poszłoby do OCR i do modelu
    python -m pipeline.wsad wyslij [--max N]     # wysyła paczkę (najpierw OCR, potem model)
    python -m pipeline.wsad stan                 # stan wysłanych paczek
    python -m pipeline.wsad odbierz              # gotowe wyniki -> baza, miejsca, strona

Cykl dla nowych pism: wyslij (OCR) -> odbierz -> wyslij (model) -> odbierz.
Pismo z wysłanej, nieodebranej paczki nie trafia do płatnego etapu zwykłego przebiegu
(run.select_paid), więc automat nie zapłaci za nie drugi raz.

Stan paczek: data/wsad.json. Odpowiedzi .docx z BIP czytamy od razu, za darmo (bez paczki).
"""
import argparse
import base64
import datetime as dt
import json
import os

import requests

from . import build, classify, config, gazetteer, geo, http, kluby, llm, ocr, run, summarize

STATE_PATH = config.DATA_DIR / "wsad.json"
TERMINAL = {"SUCCESS", "FAILED", "TIMEOUT_EXCEEDED", "CANCELLED"}
MAX_FILE_BYTES = 90 * 1024 * 1024   # jedna paczka OCR (PDF-y w base64) - z zapasem
TIMEOUT_HOURS = 72


# ------------------------------------------------------------------- stan ---

def load_state() -> dict:
    if not STATE_PATH.exists():
        return {"paczki": []}
    with open(STATE_PATH, encoding="utf-8") as handle:
        return json.load(handle)


def save_state(state: dict) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=1)


def pending_ids() -> set:
    """Pisma w wysłanych, jeszcze nieodebranych paczkach."""
    return {doc_id for job in load_state().get("paczki", []) if not job.get("odebrano")
            for doc_id in job.get("pisma", [])}


# -------------------------------------------------------------------- API ---

def _headers() -> dict:
    key = os.environ.get("MISTRAL_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Brak MISTRAL_API_KEY w secrets.env")
    return {"Authorization": "Bearer " + key}


def _api(method: str, path: str, **kwargs):
    response = requests.request(method, config.MISTRAL_API_BASE + path, headers=_headers(),
                                timeout=kwargs.pop("timeout", 300), **kwargs)
    if response.status_code >= 300:
        raise RuntimeError("Mistral %s %s: HTTP %d %s" % (method, path, response.status_code, response.text[:300]))
    return response


def _submit(lines: list, endpoint: str, model: str, stage: str) -> str:
    payload = ("\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n").encode("utf-8")
    name = "%s-%s.jsonl" % (stage, dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    uploaded = _api("POST", "/files", files={"file": (name, payload, "application/jsonl")},
                    data={"purpose": "batch"}, timeout=900).json()
    job = _api("POST", "/batch/jobs", json={
        "input_files": [uploaded["id"]], "endpoint": endpoint, "model": model,
        "timeout_hours": TIMEOUT_HOURS, "metadata": {"projekt": "interpelator", "etap": stage},
    }).json()
    return job["id"]


# ----------------------------------------------------------------- wybór ---

def _sorted_newest(documents: list) -> list:
    return sorted(documents, key=lambda d: (kluby.iso_date(d.get("data")) or "", d.get("id") or ""), reverse=True)


def _needs_model(document: dict) -> list:
    """Które pytania do modelu są jeszcze potrzebne (pismo musi mieć już tekst)."""
    if not document.get("tresc") or run._needs_ocr_pismo(document) or run._needs_ocr_odpowiedz(document):
        return []
    tasks = []
    if not document.get("tematy_llm_proba"):
        tasks.append("tematy")
    if document.get("lok_wzmianki_zrodlo") != "llm" and document.get("lokalizacja_status") != "reczna":
        tasks.append("miejsca")
    if document.get("podsumowanie_pismo") is None or (
            document.get("status") == "udzielono" and document.get("tresc_odpowiedzi")
            and not document.get("podsumowanie_odpowiedz")):
        tasks.append("streszczenie")
    return tasks


def plan(documents: list, busy: set) -> dict:
    free = [d for d in documents if d["id"] not in busy]
    ocr_docs = [d for d in free if run._needs_ocr_pismo(d) or run._needs_ocr_odpowiedz(d)]
    model_docs = [d for d in free if _needs_model(d)]
    return {
        "ocr_pism": len(ocr_docs),
        "pdf_pism": sum(1 for d in ocr_docs if run._needs_ocr_pismo(d) and not d.get("docx_pismo_url")),
        "pdf_odpowiedzi": sum(1 for d in ocr_docs if run._needs_ocr_odpowiedz(d) and not d.get("docx_odpowiedz_url")),
        "docx_za_darmo": sum(1 for d in ocr_docs if (run._needs_ocr_pismo(d) and d.get("docx_pismo_url"))
                             or (run._needs_ocr_odpowiedz(d) and d.get("docx_odpowiedz_url"))),
        "model_pism": len(model_docs),
        "model_pytan": sum(len(_needs_model(d)) for d in model_docs),
        "w_paczkach": len(busy),
    }


# ---------------------------------------------------------------- wysyłka ---

def _docx_first(document: dict) -> None:
    """Wersje tekstowe .docx z BIP - od razu i za darmo."""
    for need, docx_key, text_key, engine_key, quality_key in (
            (run._needs_ocr_pismo, "docx_pismo_url", "tresc", "ocr_engine", "ocr_quality"),
            (run._needs_ocr_odpowiedz, "docx_odpowiedz_url", "tresc_odpowiedzi", "ocr_odpowiedz_engine",
             "ocr_odpowiedz_quality")):
        if need(document) and document.get(docx_key):
            try:
                text, engine, quality = ocr.text_from_docx(document[docx_key])
            except Exception as error:  # noqa: BLE001 - uszkodzony docx -> OCR w paczce
                print("  ! docx %s: %s" % (document["id"], str(error)[:100]))
                continue
            if text and len(text) >= 200:
                document[text_key], document[engine_key], document[quality_key] = text, engine, quality


def _ocr_line(custom_id: str, pdf_url: str) -> dict:
    data = base64.b64encode(http.get_bytes(pdf_url)).decode("ascii")
    return {"custom_id": custom_id,
            "body": {"document": {"type": "document_url", "document_url": "data:application/pdf;base64," + data}}}


def _chat_line(custom_id: str, prompt: str) -> dict:
    return {"custom_id": custom_id, "body": {
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1, "response_format": {"type": "json_object"}}}


def send(documents: list, catalog: dict, max_docs: int, stage: str = None) -> list:
    """Wysyła paczkę: OCR, jeśli są pisma bez tekstu, inaczej pytania do modelu. Zwraca nowe zadania."""
    state = load_state()
    busy = pending_ids()
    newest = [d for d in _sorted_newest(documents) if d["id"] not in busy]
    ocr_docs = [d for d in newest if run._needs_ocr_pismo(d) or run._needs_ocr_odpowiedz(d)]
    stage = stage or ("ocr" if ocr_docs else "model")
    created = []

    if stage == "ocr":
        chosen = ocr_docs[:max_docs]
        for index, document in enumerate(chosen, 1):
            _docx_first(document)
            if index % 20 == 0:
                run.save_documents(list(catalog.values()))
        run.save_documents(list(catalog.values()))
        batch, ids, size = [], [], 0

        def flush():
            if not batch:
                return
            job_id = _submit(batch, "/v1/ocr", config.OCR_MODEL, "ocr")
            job = {"id": job_id, "etap": "ocr", "wyslano": dt.datetime.now().isoformat(timespec="seconds"),
                   "pisma": sorted(set(ids)), "zapytan": len(batch)}
            state["paczki"].append(job)
            save_state(state)
            created.append(job)
            print("Wyslano paczke OCR %s: %d PDF-ow, %d pism" % (job_id, len(batch), len(job["pisma"])))
            batch.clear(), ids.clear()

        for document in chosen:
            for need, url_key, part in ((run._needs_ocr_pismo, "pdf_pismo_url", "pismo"),
                                        (run._needs_ocr_odpowiedz, "pdf_odpowiedz_url", "odpowiedz")):
                if not need(document):
                    continue
                try:
                    line = _ocr_line("%s|%s" % (document["id"], part), document[url_key])
                except RuntimeError as error:
                    print("  ! PDF %s: %s" % (document["id"], str(error)[:100]))
                    continue
                line_size = len(line["body"]["document"]["document_url"]) + 200
                if size + line_size > MAX_FILE_BYTES:
                    flush()
                    size = 0
                batch.append(line)
                ids.append(document["id"])
                size += line_size
        flush()
        return created

    taxonomy = classify.load_taxonomy()
    allowed = classify.allowed_topics(taxonomy)
    lines, ids = [], []
    for document in [d for d in newest if _needs_model(d)][:max_docs]:
        for task in _needs_model(document):
            prompt = (classify.topics_prompt(document, allowed) if task == "tematy"
                      else geo.mentions_prompt(document) if task == "miejsca"
                      else summarize.summary_prompt(document))
            lines.append(_chat_line("%s|%s" % (document["id"], task), prompt))
        ids.append(document["id"])
    if not lines:
        print("Nic do wyslania.")
        return created
    job_id = _submit(lines, "/v1/chat/completions", config.SUMMARY_MODEL, "model")
    job = {"id": job_id, "etap": "model", "wyslano": dt.datetime.now().isoformat(timespec="seconds"),
           "pisma": sorted(ids), "zapytan": len(lines)}
    state["paczki"].append(job)
    save_state(state)
    print("Wyslano paczke modelu %s: %d pytan, %d pism" % (job_id, len(lines), len(ids)))
    return [job]


# ----------------------------------------------------------------- odbiór ---

def apply_result(catalog: dict, line: dict, taxonomy: dict) -> bool:
    """Wpisuje jeden wynik z pliku wyjściowego paczki do bazy. False = błąd (pismo wróci do kolejki)."""
    doc_id, _, part = (line.get("custom_id") or "").partition("|")
    document = catalog.get(doc_id)
    response = line.get("response") or {}
    if document is None or line.get("error") or response.get("status_code") != 200:
        return False
    body = response.get("body") or {}
    if part in ("pismo", "odpowiedz"):
        text = "\n\n".join(page.get("markdown", "") for page in body.get("pages") or []).strip()
        if not text:
            return False
        if part == "pismo":
            document["tresc"], document["ocr_engine"] = text, "mistral-ocr-wsad"
            document["ocr_quality"] = ocr.ocr_quality(text)
        else:
            document["tresc_odpowiedzi"], document["ocr_odpowiedz_engine"] = text, "mistral-ocr-wsad"
            document["ocr_odpowiedz_quality"] = ocr.ocr_quality(text)
        return True
    try:
        parsed = llm._extract_json(body["choices"][0]["message"]["content"])
    except (KeyError, IndexError, ValueError, TypeError):
        return False
    if part == "tematy":
        classify.apply_topics(document, parsed, taxonomy)
    elif part == "miejsca":
        geo.apply_mentions(document, parsed)
    elif part == "streszczenie":
        summarize.apply_summary(document, parsed)
    else:
        return False
    return True


def collect(catalog: dict) -> int:
    """Pobiera wyniki gotowych paczek. Zwraca liczbę wpisanych wyników."""
    state = load_state()
    taxonomy = classify.load_taxonomy()
    applied = 0
    for job in state.get("paczki", []):
        if job.get("odebrano"):
            continue
        info = _api("GET", "/batch/jobs/" + job["id"]).json()
        job["status"] = info.get("status")
        print("Paczka %s (%s): %s, gotowe %s/%s, bledy %s" % (
            job["id"], job["etap"], info.get("status"), info.get("completed_requests"),
            info.get("total_requests"), info.get("failed_requests")))
        if info.get("status") not in TERMINAL:
            continue
        ok = bad = 0
        if info.get("output_file"):
            content = _api("GET", "/files/%s/content" % info["output_file"], timeout=900).text
            for raw in content.splitlines():
                if raw.strip():
                    if apply_result(catalog, json.loads(raw), taxonomy):
                        ok += 1
                    else:
                        bad += 1
        job.update({"odebrano": dt.datetime.now().isoformat(timespec="seconds"), "wyniki_ok": ok,
                    "wyniki_bledne": bad + (info.get("failed_requests") or 0)})
        applied += ok
        print("  wpisano %d wynikow, nieudanych %d (wroca do kolejki)" % (ok, job["wyniki_bledne"]))
        save_state(state)
        run.save_documents(list(catalog.values()))
    save_state(state)
    return applied


def finish(catalog: dict) -> None:
    """Po odbiorze: kluby, punkty na mapie (bez modelu), poprawki ręczne, strona, raport."""
    documents = list(catalog.values())
    clubs_cfg, radni_cfg = kluby.load_clubs(), kluby.load_radni()
    for document in documents:
        kluby.assign(document, clubs_cfg, radni_cfg)
    gaz_data = gazetteer.load()
    if gaz_data:
        gaz = geo.Gazetteer(gaz_data, geo.load_places_cfg())
        for document in documents:
            geo.locate(document, gaz, use_llm=False)
    classify.apply_overrides(documents, classify.load_overrides())
    run.save_documents(documents)
    build.build_site(documents, clubs_cfg, gaz_data)
    run.write_review(documents, dt.date.today().isoformat())
    print("Strona przebudowana (%d pism)" % len(documents))


def main() -> None:
    parser = argparse.ArgumentParser(description="Tryb wsadowy Mistrala (o polowe taniej, wyniki do doby)")
    parser.add_argument("polecenie", choices=["plan", "wyslij", "stan", "odbierz"])
    parser.add_argument("--max", type=int, default=300, help="najwyzej tyle pism w paczce (najnowsze najpierw)")
    parser.add_argument("--etap", choices=["ocr", "model"], help="wymus etap (domyslnie: OCR, gdy sa pisma bez tekstu)")
    args = parser.parse_args()
    config.load_secrets()
    catalog = {d["id"]: d for d in run.load_documents()}

    if args.polecenie == "plan":
        result = plan(list(catalog.values()), pending_ids())
        print("PLAN (bez kosztow): OCR - pism %(ocr_pism)d (PDF pism %(pdf_pism)d, PDF odpowiedzi %(pdf_odpowiedzi)d, "
              ".docx za darmo %(docx_za_darmo)d); model - pism %(model_pism)d, pytan %(model_pytan)d; "
              "w nieodebranych paczkach: %(w_paczkach)d pism" % result)
    elif args.polecenie == "wyslij":
        send(list(catalog.values()), catalog, args.max, args.etap)
    elif args.polecenie == "stan":
        for job in load_state().get("paczki", []):
            print("%s %-5s wyslano %s, pism %d, zapytan %d, %s" % (
                job["id"], job["etap"], job["wyslano"], len(job["pisma"]), job["zapytan"],
                "odebrano %s (ok %s, bledy %s)" % (job["odebrano"], job.get("wyniki_ok"), job.get("wyniki_bledne"))
                if job.get("odebrano") else "czeka"))
    elif args.polecenie == "odbierz":
        if collect(catalog):
            finish(catalog)


if __name__ == "__main__":
    main()
