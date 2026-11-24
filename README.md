# Local Finance

App per Windows di analisi finanziaria personale: gira sul tuo computer, con i tuoi dati salvati in locale.
Uso personale, nessun abbonamento a pagamento.

> **Avviso.** Local Finance è uno strumento di studio. Numeri, segnali e consigli non sono consulenza finanziaria.

## Installazione

1. Scarica `LocalFinance-Setup-<versione>.exe` dalla pagina **Releases**.
2. Avvialo. Se Windows mostra «Windows ha protetto il PC», clicca **Ulteriori informazioni → Esegui comunque**
   (il programma non è firmato digitalmente, per questo compare l'avviso).
3. Scegli la cartella con **Sfoglia** (predefinita: `%LOCALAPPDATA%\Programs\Local Finance`).
   Non servono permessi di amministratore.

La disinstallazione (da *Impostazioni → App* di Windows) toglie il programma e **non tocca i tuoi dati**.

## Stato del lavoro

| Tappa | Contenuto | Stato |
|---|---|---|
| 1 | Scheletro dell'app, temi scuri, menu, installatore | ✅ |
| 2 | Archivio e Impostazioni (cartelle, esportazione, copia di sicurezza, chiavi) | in arrivo |
| 3 | Fonti dati (BCE, FRED, SEC, Tiingo, Stooq…) | in arrivo |
| 4 | Analisi | in arrivo |
| 5 | Motore dei segnali | in arrivo |
| 6 | Portafoglio e Panoramica | in arrivo |
| 7 | Pianifica e Mercati | in arrivo |
| 8 | Primo avvio e Aiuto | in arrivo |
| 9 | Collaudo 1.0 | in arrivo |
| 10 | Assistente IA locale (Ollama) | in arrivo |

## Per chi sviluppa

```
pip install -e ".[test]"
python -m pytest -q          # test (l'interfaccia si prova anche senza schermo)
python -m localfinance       # avvia l'app
```

Il file `Setup.exe` viene costruito da GitHub Actions (`.github/workflows/build.yml`): test su Linux e Windows,
eseguibile con PyInstaller, installatore con Inno Setup, poi installazione silenziosa, avvio di prova con schermate
di tutte le sezioni nei due temi e disinstallazione.

## Riconoscimenti

- Icone: [Tabler Icons](https://tabler.io/icons), licenza MIT.
- Interfaccia: [Qt for Python (PySide6)](https://www.qt.io/qt-for-python), licenza LGPL v3.
- Installatore: [Inno Setup](https://jrsoftware.org/isinfo.php).
