# BluOS-volum

Husker volumnivå per inngang på en DALI Sound Hub (eller annen BluOS-spiller), og setter det tilbake når du bytter inngang. Eksempel: HDMI på 20 og BluOS/Spotify på 12, uten at du må skru hver gang.

### ⬇️ [Last ned BluOS-volum.exe](https://github.com/emilmsh/bluos-volum/releases/latest/download/BluOS-volum.exe)

Windows 10/11 · trenger ikke Python · installerer seg selv · finner spilleren selv · [alle versjoner](https://github.com/emilmsh/bluos-volum/releases)<br>
Windows kan advare første gang fordi exe-en ikke er signert: «Mer info» → «Kjør likevel».

> **English:** Per-input volume memory for DALI Sound Hub and other BluOS players. Remembers the last volume used on each input (HDMI, BluOS/Spotify, optical …) and restores it when you switch, using the local BluOS API. No firmware changes, no cloud. **[Download BluOS-volum.exe](https://github.com/emilmsh/bluos-volum/releases/latest/download/BluOS-volum.exe)** (Windows 10/11). The UI is in Norwegian. **Want it for another player or platform? [Open a request](../../issues/new/choose).**

Bruker BluOS sitt lokale HTTP-API (port 11000). Ingen endring av firmware, og ingen sky. Ikke tilknyttet DALI eller Lenbrook/Bluesound.

## Slik virker det

- Lytter på spilleren via long-polling av `/SyncStatus`, så inngangsbytter og volumendringer oppdages med en gang.
- Når du endrer volum, huskes nivået for inngangen som er aktiv.
- Når du bytter inngang, settes det huskede nivået (målt til rundt 10–12 ms etter at spilleren melder byttet).
- Du kan også bytte inngang fra appen ved å klikke på inngangen. Da settes volumet **før** byttet, så det ikke blir noe kort høyt «blipp». (DALI Sound Hub: /ExternalSource?id=+ / id=-, ett steg om gangen, som BluOS Controller gjør.)
- DALI Sound Hub setter selv tilbake forrige volum ca. 8 sekunder etter et bytte. Det oppdages og rettes (også om volumet sendes på nytt underveis).
- Valgfritt tak per inngang: ved bytte TIL inngangen settes volumet aldri høyere enn taket (standard: BluOS 25).
- Finner spilleren automatisk på de lokale nettene maskinen er koblet til, og finner den igjen hvis den får ny IP-adresse.

Alle volumtall er i DALI-skalaen 0–50, altså det som vises på anlegget. API-et bruker 0–100 internt (`skala: 2`).

## Windows-appen

Last ned **BluOS-volum.exe** fra [Releases](../../releases) og start den. Første gang installerer den seg selv i `%LOCALAPPDATA%\Programs\BluOS-volum` (ingen administratorrettigheter trengs), legger seg i Start-menyen som «BluOS-volum» og åpner et eget vindu med status, volum per inngang, tak og logg. Du kan slette den nedlastede filen etterpå.

**Oppdatere:** last ned nyeste exe og start den. Den avslutter versjonen som kjører og tar plassen dens. Innstillinger og huskede nivåer beholdes.

- Lukker du vinduet, fortsetter appen i systemstatusfeltet ved klokka.
- Ikonet der er grønt når tjenesten styrer volumet, og gult når den bare lytter eller ikke har kontakt med anlegget.
- Hold musa over ikonet for å se inngang og volum, og klikk for å åpne vinduet igjen.
- Menyen på ikonet har valg for automatikk av/på, «Start når jeg logger inn» og Avslutt.
- Starter du appen mens den allerede kjører, vises bare vinduet til den som kjører.

Vinduet bruker WebView2, som følger med Windows 10 og 11. Exe-en er ikke kodesignert, så Windows SmartScreen kan advare første gang («Mer info» → «Kjør likevel»).

### Bygge exe-en selv

```
pip install pystray pywebview pyinstaller
.\bygg_exe.ps1
```

Skriptet bygger `dist\BluOS-volum.exe` og installerer den i `%LOCALAPPDATA%\Programs\BluOS-volum`.

### Kjøre uten å bygge

```
pip install pystray pywebview
pythonw bluos_volum_app.pyw
```

## Kjøring uten app

Bare Pythons standardbibliotek (Python 3.10+):

```
python bluos_volum.py
```

UI-et åpnes på http://127.0.0.1:8765. Det kan bare nås fra maskinen tjenesten kjører på.

## Filer

| Fil | Innhold |
|---|---|
| `bluos_volum.py` | Tjenesten og den lokale web-serveren for UI-et |
| `bluos_volum_app.pyw` | Windows-appen: vindu og ikon i systemstatusfeltet |
| `ui.html` | UI-et |
| `ikon.py` | Tegner ikonene (kjør den for en forhåndsvisning) |
| `bygg_exe.ps1` | Bygger og installerer exe-en |

Innstillinger, huskede nivåer og logg lagres i `%LOCALAPPDATA%\BluOS-volum`:

| Fil | Innhold |
|---|---|
| `innstillinger.json` | IP, tak, ignorerte innganger og av/på |
| `volumer.json` | Huskede nivåer per inngang |
| `bluos_volum.log` | Logg (roteres ved 1 MB) |

## Merk

BluOS-API-et har ingen passord. Ikke åpne port 11000 mot internett.

## Støttede enheter, og ønsker om flere

| | Støttet nå | Kan bli aktuelt |
|---|---|---|
| **Spiller** | DALI Sound Hub (BluOS 4.18) | Bluesound Node/Powernode/Flex/Pulse, NAD, andre BluOS-spillere |
| **Kjører på** | Windows 10/11 | Android, Mac, Raspberry Pi, Home Assistant |

Andre BluOS-spillere virker trolig allerede, men volumskalaen (`skala` i `innstillinger.json`) og oppførselen ved inngangsbytte kan være annerledes.

Jeg utvider etter hva folk faktisk trenger. Ønsker du støtte for din spiller eller plattform, eller har du testet den på noe annet, så [legg inn et ønske](../../issues/new/choose). Skjemaet spør etter det jeg trenger for å legge den til.

## Lisens

MIT. Se [LICENSE](LICENSE).
