# Własna domena dla mapy (GitHub Pages)

Strona jest statyczna i używa ścieżek względnych (`dane.json`, `mapa.js`). Działa więc tak samo pod `https://kadece.github.io/interpelacje-warszawa/`, jak pod własną domeną. Na stronie trzeba zmienić tylko adres w `config/strona.yml`.

## 0. Decyzja: subdomena czy osobna domena

| wariant | przykład | DNS | koszt |
|---|---|---|---|
| **subdomena domeny, którą już masz** (zalecane na start) | `mapa.twojadomena.pl` | 1 rekord CNAME | 0 zł |
| osobna domena | `interpelacje-warszawa.pl` | 4× A + 4× AAAA (+ `www` CNAME) | .pl: ok. 10–60 zł za 1. rok, potem ok. 50–100 zł/rok |

Każde repozytorium GitHub Pages ma jedną własną domenę. Mapa Ursusa i mapa Warszawy mogą więc dostać dwie subdomeny tej samej domeny, np. `ursus.twojadomena.pl` i `warszawa.twojadomena.pl`.

W domenach .pl dane osoby fizycznej nie są publiczne w WHOIS.

## 1. Zabezpieczenie domeny w GitHubie (przed przejęciem)

1. GitHub → zdjęcie profilu → **Settings → Pages → Add a domain**, wpisz domenę (np. `twojadomena.pl`).
2. GitHub poda rekord TXT: nazwa `_github-pages-challenge-kadece.twojadomena.pl`, wartość: kod.
3. Dodaj go w panelu DNS u rejestratora i kliknij **Verify**.

Weryfikacja domeny głównej obejmuje też jej subdomeny. Dzięki temu nikt inny nie podepnie swojej strony pod Twoją domenę, gdy repozytorium zmieni nazwę albo zniknie.

## 2. Rekordy DNS

**Subdomena** (np. `mapa.twojadomena.pl`):

```
mapa    CNAME   kadece.github.io.
```

**Domena główna** (np. `interpelacje-warszawa.pl`):

```
@       A       185.199.108.153
@       A       185.199.109.153
@       A       185.199.110.153
@       A       185.199.111.153
@       AAAA    2606:50c0:8000::153
@       AAAA    2606:50c0:8001::153
@       AAAA    2606:50c0:8002::153
@       AAAA    2606:50c0:8003::153
www     CNAME   kadece.github.io.
```

Nie dodawaj rekordu z gwiazdką (`*`), bo otwiera drogę do przejęcia subdomen.

## 3. Repozytorium

1. W `config/strona.yml` wpisz:
   ```yaml
   adres: "https://mapa.twojadomena.pl"
   domena: "mapa.twojadomena.pl"
   ```
2. Przebuduj stronę i wypchnij zmiany:
   ```powershell
   .venv\Scripts\python -m pipeline.run --build-only
   git add config docs; git commit -m "Własna domena"; git push
   ```
   Budowa zapisuje `docs/CNAME`, z którego GitHub Pages czyta domenę. Plik powstaje przy każdej budowie, więc automat go nie skasuje.
3. Repo → **Settings → Pages**: pole *Custom domain* powinno pokazać domenę. Jeśli jest puste, wpisz ją ręcznie i zapisz. GitHub uruchomi wtedy sprawdzanie DNS.

## 4. HTTPS

DNS rozchodzi się od kilku minut do 24 godzin. Gdy GitHub potwierdzi rekordy („DNS check successful”), sam wystawi certyfikat Let's Encrypt, co zwykle trwa do godziny. Potem zaznacz **Enforce HTTPS**.

## 5. Sprawdzenie

```powershell
Resolve-DnsName mapa.twojadomena.pl          # powinno wskazać kadece.github.io / 185.199.x.153
curl.exe -I https://mapa.twojadomena.pl/      # HTTP/2 200
curl.exe -I https://kadece.github.io/interpelacje-warszawa/   # 301 -> nowa domena
```

Stary adres `kadece.github.io/interpelacje-warszawa/` przekierowuje na nową domenę automatycznie, więc udostępnione wcześniej linki działają.

## Uwagi

- Jeśli konto `kadece` ma stronę użytkownika (repo `kadece.github.io`) z własną domeną, strony projektów bez własnej domeny pokazują się pod nią jako podkatalogi. Nie przeszkadza to, ale warto wiedzieć, skąd się biorą takie adresy.
- Zmiana domeny w przyszłości: wpis w `config/strona.yml`, budowa i push, potem nowe rekordy DNS. Stare rekordy usuń dopiero po przełączeniu.
