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

## Dove stanno i dati

- **Archivio**: `%LOCALAPPDATA%\Local Finance\Dati\archivio.db` (la cartella si cambia da *Impostazioni → Cartella dei dati*).
- **Copie automatiche**: una a settimana, le ultime 5, nella sottocartella `copie-automatiche`.
- **Chiavi delle fonti**: nella cassaforte delle credenziali di Windows (*Gestione credenziali*, voce «Local Finance»), mai nei file.
- **Preferenze dell'interfaccia**: `%APPDATA%\LocalFinance\LocalFinance.ini`.

## Stato del lavoro

| Tappa | Contenuto | Stato |
|---|---|---|
| 1 | Scheletro dell'app, temi scuri, menu, installatore | ✅ |
| 2 | Archivio e Impostazioni: cartella dei dati, esportazione, copie di sicurezza (anche con password e automatiche), chiavi nella cassaforte di Windows, tema personalizzato | ✅ |
| 3 | Fonti dati: BCE, FRED, SEC, Tiingo, Stooq, con riserve (Alpha Vantage, EODHD, Yahoo facoltativo), limiti gratuiti rispettati, verifica tra fonti, ricerca per ISIN (OpenFIGI), file degli emittenti | ✅ |
| 4 | Analisi: numeri chiave, periodo libero e periodi salvati, linea, area, candele, barre OHLC, Heikin-Ashi, perdita dal massimo, rendimenti mensili, distribuzione, volumi, medie mobili, confronto, «Crea grafico» con grafici salvati | ✅ |
| 5 | Segnali: 21 segnali tecnici e di candela, cosa è successo dopo nella storia (5, 20 o 60 giorni) confrontato con un giorno qualsiasi, casi incrociati con strumenti dello stesso tipo, affidabilità, segnali sul grafico, scelta in Impostazioni | ✅ |
| 6 | Portafoglio e Panoramica: operazioni (acquisti, vendite, dividendi, già posseduti) a mano o da CSV/Excel, prezzo medio, guadagni realizzati e dividendi, cambi BCE del giorno, andamento con rendimento ponderato per il tempo e confronto, ripartizione, stop che sale col massimo, avvisi da guardare oggi, dati dimostrativi DEMO | ✅ |
| 7 | Pianifica (scenari futuri, calcolatore del piano di accumulo, tutto subito o a rate, quante azioni comprare, prova dello stop sullo storico), Mercati (tassi, inflazione, rendimenti, cambi con frasi di lettura e grafici) e avvisi personalizzati con notifica di Windows | ✅ |
| 8 | Bilancio A: conti (Trade Republic, Revolut, Poste Italiane, PayPal, Contanti), movimenti per giorno con categorie ed etichette, trasferimenti e correzioni del saldo, abbonamenti con rinnovi e prove gratuite, budget per categoria, grafico dei flussi, patrimonio netto nella Panoramica | ✅ |
| 9 | Bilancio B: importazione degli estratti conto (Trade Republic CSV e PDF, Revolut, PayPal, Poste PDF ed Excel) con controllo dei saldi e anteprima, classificazione con regole imparate e «Da controllare», doppioni, trasferimenti tra conti propri e abbinamento PayPal, pagamenti ricorrenti, promemoria (estratti mensili, spese grandi), Piano del mese con semaforo del piano di accumulo, estratti di prova | ✅ |
| 10 | Primo avvio guidato (cartella, tema, come iniziare, aggiornamenti), Aiuto completo (guida per sezione con F1, glossario, scorciatoie, novità), aggiornamenti automatici facoltativi con verifica SHA-256 e copia di sicurezza | ✅ |
| 11 | Collaudo 1.0 | in arrivo |
| 12 | Assistente IA locale (Ollama) | in arrivo |

## Per chi sviluppa

```
pip install -e ".[test]"
python -m pytest -q          # test (l'interfaccia si prova anche senza schermo)
python -m localfinance       # avvia l'app
```

Il file `Setup.exe` viene costruito da GitHub Actions (`.github/workflows/build.yml`). Per risparmiare minuti, i
test completi girano su Linux a ogni modifica di `main`; i rami `rilascio/**` e `pubblica/**` costruiscono solo il
Setup su Windows: eseguibile con PyInstaller, installatore con Inno Setup, poi installazione silenziosa, avvio di
prova con schermate di tutte le sezioni nei due temi e disinstallazione.

## Versioni di prova e versioni pubblicate

- **Versione di prova**: un ramo `rilascio/<nome>` (es. `rilascio/v0.10.0-tappa10`) pubblica il Setup come
  «pre-release» nella pagina dei rilasci. L'app non la propone come aggiornamento.
- **Versione pubblicata**: un ramo `pubblica/v<versione>` (deve coincidere con `localfinance/__init__.py`) pubblica
  Setup, impronta `.sha256` e note (prese da `localfinance/aiuto.py`) come versione definitiva nella pagina dei
  rilasci di questo repository: l'app la trova da sola (al massimo un controllo al giorno) e propone
  l'aggiornamento, con copia di sicurezza prima di installare.

Se questo repository torna privato l'app non vede più le versioni: in quel caso serve il repository pubblico dei soli
rilasci `sugoma113-bit/Local-Finance-rilasci`, che l'app controlla come riserva. Preparazione, una volta sola:
1. Crea su GitHub il repository pubblico `Local-Finance-rilasci` spuntando «Add a README file».
2. Crea un token «fine-grained» (Settings → Developer settings → Personal access tokens → Fine-grained tokens) con
   accesso al solo repository `Local-Finance-rilasci` e permesso **Contents: Read and write**.
3. In questo repository: Settings → Secrets and variables → Actions → New repository secret, nome
   `RILASCI_TOKEN`, valore il token. Da lì ogni versione pubblicata va anche nel repository dei rilasci.

## Riconoscimenti

- Icone: [Tabler Icons](https://tabler.io/icons), licenza MIT.
- Interfaccia: [Qt for Python (PySide6)](https://www.qt.io/qt-for-python), licenza LGPL v3.
- Installatore: [Inno Setup](https://jrsoftware.org/isinfo.php).
