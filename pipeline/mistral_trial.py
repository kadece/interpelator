"""Jednorazowy, mierzalny wsad dzielnicowy. Nie uruchamia lokalnego OCR ani metadanych BIP."""
import argparse
import base64
import collections
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import requests

from . import config, dzielnice as d, gazetteer, geo, http, llm, ocr, summarize

MAX_DOCUMENTS = 1000
MAX_REVIEW = 20
REPORT = Path("reports/mistral-trial.json")


def review_attachments(doc):
    return [(kind, field, prefix, doc["pdf_" + kind + "_url"])
            for kind, field, prefix in d.ATTACHMENTS
            if doc.get(prefix + "_review") and not doc.get(field)
            and (kind == "pismo" or doc.get("status") == "udzielono")
            and d.reviewable_pdf(doc, kind)]


def needs_summary(doc):
    return (not doc.get("podsumowanie_pismo")
            or bool(doc.get("tresc_odpowiedzi") and not doc.get("podsumowanie_odpowiedz")))


def needs_location(doc):
    return (doc.get("lokalizacja_status") != "reczna"
            and doc.get("lok_wzmianki_zrodlo") != "llm")


def select(documents, limit, review_limit):
    """Jedna lista unikalnych (dzielnica, id). Rezerwujemy najwyżej 20 miejsc na OCR."""
    if not 1 <= limit <= MAX_DOCUMENTS or not 0 <= review_limit <= min(limit, MAX_REVIEW):
        raise ValueError("Limit próby: 1–1000 pism, w tym 0–20 do ponownego OCR.")
    ready, review, seen = [], [], set()
    for slug, records in documents.items():
        for doc in records:
            identity = (slug, doc.get("id"))
            if not identity[1] or identity in seen:
                continue
            seen.add(identity)
            item = (slug, doc)
            if review_attachments(doc):
                review.append(item)
            elif d._pending(doc, "enrich"):
                ready.append(item)
    order = lambda item: (item[1].get("data") or "", item[0], item[1]["id"])
    review.sort(key=order, reverse=True)
    ready.sort(key=lambda item: (
        item[1].get("ocr_engine") == "tesseract" and not item[1].get("podsumowanie_pismo"),
        *order(item)), reverse=True)
    chosen_review = review[:review_limit]
    chosen = ready[:limit - len(chosen_review)] + chosen_review
    # Najpierw pisma z gotowym tekstem, potem OCR. Wspólny limit, bez ponawiania dokumentu.
    return chosen, len(ready), len(review)


class ApiStop(RuntimeError):
    """Zakończ próbę przy błędzie API; odpowiedzi i klucze nigdy nie trafiają do logu."""


class Incomplete(ValueError):
    """Stały opis brakującego pola, bez treści modelu."""


def prepare_scans(chosen):
    """Przed pierwszym wydatkiem sprawdź komplet skanów, także dla współautorów."""
    urls = dict.fromkeys(url for _, doc in chosen for *_, url in review_attachments(doc))
    for url in urls:
        if not url.startswith(config.BIP_BASE + "/"):
            raise http.DownloadError("Załącznik spoza BIP")
        ocr.review_pdf(url, cache=True)
    return len(urls)


class Meter:
    def __init__(self):
        self.by_model = {}
        self.scans = {}
        self.last = 0.0
        self.key = os.environ.get("MISTRAL_API_KEY", "").strip()
        self.model = os.environ.get("MISTRAL_MODEL", "").strip() or config.SUMMARY_MODEL
        if not self.key:
            raise ApiStop("Brak MISTRAL_API_KEY")
        self.headers = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"}

    def preflight(self):
        try:
            response = requests.get(config.MISTRAL_API_BASE + "/models", headers=self.headers,
                                    timeout=30, allow_redirects=False)
        except requests.RequestException:
            raise ApiStop("Brak połączenia z API Mistral") from None
        if response.status_code != 200:
            raise ApiStop("Sprawdzenie Mistral /models: HTTP %d" % response.status_code)
        print("Mistral /models: HTTP 200, klucz działa. Model: " + self.model, flush=True)

    def post(self, endpoint, body, timeout):
        model = body["model"]
        time.sleep(max(0.0, 1.2 - (time.monotonic() - self.last)))
        self.last = time.monotonic()
        try:
            response = requests.post(config.MISTRAL_API_BASE + endpoint, headers=self.headers,
                                     json=body, timeout=timeout, allow_redirects=False)
        except requests.RequestException:
            self._count(model, "unknown_requests", 1)
            raise ApiStop("Błąd połączenia po wysłaniu żądania; zużycie nieznane") from None
        if response.status_code != 200:
            self._count(model, "http_errors", 1)
            raise ApiStop("Mistral %s HTTP %d; wstrzymano próbę" % (endpoint, response.status_code))
        try:
            result = response.json()
        except ValueError:
            self._count(model, "unknown_requests", 1)
            raise ApiStop("Mistral: odpowiedź nie jest JSON-em") from None
        model = result.get("model") or model
        if endpoint == "/ocr":
            self._count(model, "ocr_requests", 1)
            usage = result.get("usage_info") or {}
            pages = usage.get("pages_processed")
            if isinstance(pages, int):
                self._count(model, "ocr_pages", pages)
            else:
                self._count(model, "unknown_ocr_usage", 1)
                self._count(model, "ocr_returned_pages", len(result.get("pages") or []))
                raise ApiStop("Brak liczby rozliczeniowych stron OCR")
        else:
            self._count(model, "chat_requests", 1)
            usage = result.get("usage") or {}
            if not all(isinstance(usage.get(k), int) for k in ("prompt_tokens", "completion_tokens")):
                self._count(model, "unknown_chat_usage", 1)
                raise ApiStop("Brak liczników tokenów w odpowiedzi Mistral")
            for k in ("prompt_tokens", "completion_tokens"):
                self._count(model, k, usage[k])
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            self._count(model, "cached_tokens", int(cached))
        return result

    def _count(self, model, key, value):
        counter = self.by_model.setdefault(model, {})
        counter[key] = counter.get(key, 0) + value

    def chat(self, prompt):
        data = self.post("/chat/completions", {
            "model": self.model, "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}],
        }, 150)
        try:
            parsed = llm._extract_json(data["choices"][0]["message"]["content"])
        except (ValueError, KeyError, TypeError, IndexError):
            raise ApiStop("Nieprawidłowa odpowiedź modelu") from None
        if not isinstance(parsed, dict):
            raise ApiStop("Model nie zwrócił obiektu JSON")
        return parsed

    def scan(self, pdf_url):
        payload = ocr.review_pdf(pdf_url)
        digest = hashlib.sha256(payload).digest()
        if digest in self.scans:
            if not self.scans[digest]:
                raise Incomplete("Pusty wynik OCR")
            return self.scans[digest]
        result = self.post("/ocr", {
            "model": config.OCR_MODEL,
            "document": {"type": "document_url", "document_url":
                         "data:application/pdf;base64," + base64.b64encode(payload).decode("ascii")},
        }, 300)
        text = "\n\n".join(p.get("markdown", "") for p in result.get("pages", [])).strip()
        self.scans[digest] = text
        if not text:
            raise Incomplete("Pusty wynik OCR")
        return text


def process(doc, meter, gaz):
    """Zachowuje istniejące pola. Review i analiza jednego ID mieszczą się w tej samej próbie."""
    for kind, field, prefix, url in review_attachments(doc):
        text = meter.scan(url)
        doc[field] = text
        doc[prefix + "_engine"] = "mistral-ocr"
        doc[prefix + "_quality"] = ocr.ocr_quality(text)
        doc.pop(prefix + "_review", None)
    if not doc.get("tresc") or doc.get("ocr_odpowiedz_review"):
        return
    if needs_summary(doc):
        parsed = meter.chat(summarize.summary_prompt(doc))
        summarize.apply_summary(doc, parsed)
        if not doc.get("podsumowanie_pismo"):
            raise Incomplete("Brak streszczenia pisma")
        if needs_summary(doc):
            raise Incomplete("Brak streszczenia odpowiedzi")
    if needs_location(doc):
        parsed = meter.chat(geo.mentions_prompt(doc))
        if not isinstance(parsed.get("miejsca"), list):
            raise Incomplete("Brak listy miejsc w odpowiedzi")
        temp = copy.deepcopy(doc)
        geo.apply_mentions(temp, parsed)
        geo.locate(temp, gaz, use_llm=False)
        doc.update(temp)


def snapshot(doc):
    return {
        "summary": bool(doc.get("podsumowanie_pismo")),
        "answer_summary": bool(doc.get("podsumowanie_odpowiedz")),
        "location_status": doc.get("lokalizacja_status"),
        "location_source": doc.get("lok_wzmianki_zrodlo"),
        "points": doc.get("lokalizacje") or [],
        "review": bool(review_attachments(doc)),
    }


def save_report(report, meter, all_docs, changed, *, checkpoint=False):
    for slug in sorted(changed):
        d.save_documents(slug, all_docs[slug])
    changed.clear()
    report["api"] = meter.by_model
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    pending = REPORT.with_suffix(".tmp")
    pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(REPORT)
    if checkpoint:
        subprocess.run(["git", "add", "--", "data/dzielnice", str(REPORT)], check=True)
        result = subprocess.run(["git", "diff", "--cached", "--quiet"], check=False)
        if result.returncode == 1:
            subprocess.run(["git", "commit", "-m", "Zapis wyników próby Mistrala"], check=True)
            subprocess.run(["git", "push"], check=True)
        elif result.returncode != 0:
            raise RuntimeError("Nie można sprawdzić różnic git")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--review-limit", type=int, default=20)
    parser.add_argument("--plan", action="store_true", help="bez płatnych wywołań")
    parser.add_argument("--preflight", action="store_true", help="tylko GET /models")
    parser.add_argument("--prepare-scans", action="store_true",
                        help="tylko pobierz i sprawdź skany z planu, bez klucza i bez API")
    parser.add_argument("--checkpoint", action="store_true", help="zapisuj wyniki na gałęzi próby")
    args = parser.parse_args(argv)
    all_docs = {row["slug"]: d.load_documents(row["slug"]) for row in d.load_dzielnice()}
    chosen, ready, review = select(all_docs, args.limit, args.review_limit)
    review_count = sum(bool(review_attachments(doc)) for _, doc in chosen)
    print("Plan: %d unikalnych pism, w tym %d ze słabym OCR; kolejki: tekst %d, OCR %d" %
          (len(chosen), review_count, ready, review), flush=True)
    print("W wybranej partii Ursus: %d" % sum(slug == "ursus" for slug, _ in chosen), flush=True)
    if args.prepare_scans:
        try:
            print("Sprawdzono adresów PDF: %d" % prepare_scans(chosen))
        except http.DownloadError as error:
            raise SystemExit(str(error)) from None
        return 0
    config.load_secrets()
    if args.plan:
        if args.preflight:
            Meter().preflight()
        return 0
    if not args.checkpoint or os.environ.get("TRIAL_BILLING_CHECKED") != "true":
        raise SystemExit("Próba wymaga gałęzi zapisu i potwierdzonego pomiaru limitu przed startem.")
    meter = Meter()
    meter.preflight()
    try:
        prepare_scans(chosen)
    except http.DownloadError as error:
        raise SystemExit("Przerwano przed płatnymi wywołaniami: %s" % error) from None
    gaz_data = gazetteer.load(refresh_if_stale=False)
    if not gaz_data:
        raise SystemExit("Brak słownika OSM")
    gaz = geo.Gazetteer(gaz_data, geo.load_places_cfg())
    report = {
        "started_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "limit": args.limit, "planned": len(chosen), "planned_review": review_count,
        "queue_ready_before": ready, "queue_review_before": review,
        "selected": [{"district": slug, "id": doc["id"]} for slug, doc in chosen],
        "results": [], "status": "in_progress",
    }
    summarize.PROMPT = d._district_prompt(summarize.PROMPT)
    changed = set()
    stop = False
    try:
        for i, (slug, doc) in enumerate(chosen, start=1):
            before = snapshot(doc)
            original = copy.deepcopy(doc)
            status = "complete"
            try:
                process(doc, meter, gaz)
                if d._pending(doc, "enrich") or d._pending(doc, "review"):
                    status = "incomplete"
            except ApiStop as error:
                status = str(error)
                stop = True
            except (http.DownloadError, Incomplete) as error:
                status = "incomplete: " + str(error)
            except Exception as error:
                # Załącznik/niepełna odpowiedź: zapis częściowych wyników, bez ponawiania ID.
                status = "incomplete: " + type(error).__name__
            if doc != original:
                doc["updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                changed.add(slug)
            report["results"].append({"district": slug, "id": doc["id"], "status": status,
                                      "before": before, "after": snapshot(doc)})
            print("%d/%d %s %s" % (i, len(chosen), slug, status), flush=True)
            # Ostatnia pełna partia pozostaje na GitHubie nawet przy przerwaniu runnera.
            if i % 20 == 0 or stop:
                save_report(report, meter, all_docs, changed, checkpoint=True)
            if stop:
                break
        report["status"] = "api_stopped" if stop else "finished"
    finally:
        report["attempted"] = len(report["results"])
        report["outcomes"] = dict(collections.Counter(
            x["status"] for x in report["results"]))
        report["finished_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
        save_report(report, meter, all_docs, changed, checkpoint=True)
        print(json.dumps({"attempted": report["attempted"], "outcomes": report["outcomes"],
                          "api": meter.by_model}, ensure_ascii=False), flush=True)
    return 2 if stop else 0


if __name__ == "__main__":
    raise SystemExit(main())
