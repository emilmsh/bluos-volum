# BluOS-volum

Husker volumnivå per inngang på en DALI Sound Hub (eller annen BluOS-spiller), og setter det tilbake når du bytter inngang. Eksempel: HDMI på 20 og BluOS/Spotify på 12, uten at du må skru hver gang.

Bruker BluOS sitt lokale HTTP-API (port 11000). Ingen endring av firmware, og ingen sky.

## Slik virker det

- Lytter på spilleren via long-polling av `/SyncStatus`, så inngangsbytter og volumendringer oppdages med en gang.
- Når du endrer volum, huskes nivået for inngangen som er aktiv.
- Når du bytter inngang, settes det huskede nivået (målt til rundt 30–60 ms).
- DALI Sound Hub setter selv tilbake forrige volum ca. 8 sekunder etter et bytte. Det oppdages og rettes.
- Valgfritt tak per inngang: ved bytte TIL inngangen settes volumet aldri høyere enn taket (standard: BluOS 25).
- Finner spilleren igjen på samme /24-nett hvis den får ny IP-adresse.

Alle volumtall er i DALI-skalaen 0–50, altså det som vises på anlegget. API-et bruker 0–100 internt (`skala: 2`).

## Kjøring som Windows-app (anbefalt)

```
pip install pystray pywebview
pythonw bluos_volum_app.pyw
```

Appen åpner et eget vindu med status, volum per inngang, tak og logg. Lukker du vinduet, fortsetter appen i systemstatusfeltet ved klokka. Ikonet der er grønt når tjenesten styrer volumet, og gult når den bare lytter eller ikke har kontakt med anlegget. Hold musa over ikonet for å se inngang og volum, og klikk for å åpne vinduet igjen. I menyen kan du slå automatikken av og på, slå av og på «Start når jeg logger inn» (en snarvei i Windows' oppstartsmappe, som starter appen uten vindu) og avslutte.

Hvis appen allerede kjører, viser en ny start bare vinduet til den som kjører.

Vinduet bruker WebView2, som følger med Windows 11.

## Kjøring uten app

Bare Pythons standardbibliotek (Python 3.10+):

```
python bluos_volum.py
```

UI-et åpnes på http://127.0.0.1:8765 og viser status, aktiv inngang, volum, husket nivå og tak per inngang, og en logg. Det kan bare nås fra maskinen tjenesten kjører på.

## Filer

| Fil | Innhold |
|---|---|
| `bluos_volum.py` | Tjenesten og den lokale web-serveren for UI-et |
| `bluos_volum_app.pyw` | Windows-appen: vindu og ikon i systemstatusfeltet |
| `ikon.py` | Tegner ikonene (kjør den for en forhåndsvisning) |
| `ui.html` | UI-et |
| `bluos_volum.log` | Logg (roteres ved 1 MB, ikke i git) |
| `innstillinger.json` | IP, tak, ignorerte innganger og av/på (lages ved første kjøring, ikke i git) |
| `volumer.json` | Huskede nivåer per inngang (ikke i git) |

## Merk

BluOS-API-et har ingen passord. Ikke åpne port 11000 mot internett.
