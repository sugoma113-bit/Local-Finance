"""Estratti conto finti per provare l'importazione (tappa 9).

Crea un file per banca con movimenti inventati negli ultimi mesi: Poste (PDF), Trade Republic
(CSV e PDF), Revolut (CSV) e PayPal (CSV). I movimenti sono coerenti tra loro, così si vedono
all'opera trasferimenti, prelievi, abbinamento PayPal, doppioni e classificazione. Nomi, IBAN e
importi sono tutti inventati.
"""

from __future__ import annotations

import csv
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path


TITOLARE = "MARIO ROSSI"
MESI_IT = ("gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic")
MESI_NOME = ("GENNAIO", "FEBBRAIO", "MARZO", "APRILE", "MAGGIO", "GIUGNO", "LUGLIO", "AGOSTO", "SETTEMBRE",
             "OTTOBRE", "NOVEMBRE", "DICEMBRE")


@dataclass
class Mov:
    giorno: date
    importo: int          # centesimi
    testo: str
    extra: dict


def _mesi(oggi: date, quanti: int) -> list[date]:
    primo = date(oggi.year, oggi.month, 1)
    esito = []
    for k in range(quanti - 1, -1, -1):
        a, m = primo.year, primo.month - k
        while m <= 0:
            a, m = a - 1, m + 12
        esito.append(date(a, m, 1))
    return esito


def _it(c: int, euro: bool = False) -> str:
    s = f"{abs(c) / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if c < 0 else ''}{s}{' €' if euro else ''}"


def _en(c: int) -> str:
    return f"{c / 100:.2f}"


# =========================================================================== movimenti

def movimenti(oggi: date, mesi: int = 3) -> dict[str, list[Mov]]:
    """I movimenti di ogni banca, in ordine di data, fino a «oggi» compreso."""
    caso = random.Random(42)
    poste, tr, revolut, paypal = [], [], [], []
    for inizio in _mesi(oggi, mesi):
        def g(giorno):
            return inizio.replace(day=min(giorno, 28))
        nome_mese = MESI_NOME[inizio.month - 1]
        ore = f"{caso.randint(8, 21):02d}.{caso.randint(0, 59):02d}"
        poste += [
            Mov(g(2), 145000, f"ACCREDITO BONIFICO SEPA SEE TRN BPFRIT3F58101 DA ACME SRL PER STIPENDIO {nome_mese}", {}),
            Mov(g(3), -15000, "BONIFICO SEPA A FAVORE DI TRADE REPUBLIC BANK GMBH PIANO DI ACCUMULO", {}),
            Mov(g(4), -caso.randint(6500, 9500), "ADDEBITO DIRETTO PREAUTORIZZATO ENI PLENITUDE CID.IT77001000000", {}),
            Mov(g(5), -caso.randint(3500, 7500),
                f"PAGAMENTO POS ESERCENTE {g(5):%d/%m/%Y} {ore} CONAD SUPERSTORE MESSINA ITA 601234", {}),
            Mov(g(8), -1099, f"PAGAMENTO ON LINE {g(8):%d/%m/%Y} 00.15 PAYPAL *SPOTIFY 35314369001 LUX 600111", {}),
            Mov(g(10), -10000, f"PRELIEVO SU ATM POSTE {g(10):%d/%m/%Y} 15.56 ATM 937 GIARDINI NAXOS", {}),
            Mov(g(12), -caso.choice((250, 430, 680)),
                f"PAGAMENTO PEDAGGI AUTOSTRADALI {g(12):%d/%m/%Y} 17.39 CAS GIARDINI ITA 603885", {}),
            Mov(g(15), -10000, "BONIFICO SEPA A FAVORE DI REVOLUT BANK UAB RICARICA", {}),
            Mov(g(18), -caso.randint(800, 2500),
                f"PAGAMENTO POS ESERCENTE {g(18):%d/%m/%Y} 10.34 FARMACIA CENTRALE TAORMINA ITA 605432", {}),
            Mov(g(22), -340, f"PAGAMENTO POS ESERCENTE {g(22):%d/%m/%Y} 08.31 BAR DEL CORSO GIARDINI ITA 602291", {}),
            Mov(g(25), -caso.randint(2500, 5500),
                f"PAGAMENTO POS ESERCENTE {g(25):%d/%m/%Y} 19.02 LIDL ITALIA GIARDINI NAXOS ITA 604987", {}),
            Mov(g(26), -caso.randint(1500, 4000),
                f"PAGAMENTO ON LINE {g(26):%d/%m/%Y} 21.10 SAPORI DI MARE 3236141 ITA 607997", {}),
        ]
        tr += [
            Mov(g(4), 15000, "Incoming transfer from Mario Rossi",
                {"category": "CASH", "type": "TRANSFER_INBOUND", "counterparty_name": "Mario Rossi"}),
            Mov(g(5), -15000, "Savings plan execution",
                {"category": "TRADING", "type": "BUY", "asset_class": "FUND", "name": "Vanguard FTSE All-World",
                 "symbol": "IE00BK5BQT80", "shares": f"{15000 / caso.randint(11800, 12600):.6f}"}),
            Mov(g(9), -caso.randint(700, 1400), "Card transaction",
                {"category": "CASH", "type": "CARD_TRANSACTION", "counterparty_name": "MCDONALDS TAORMINA",
                 "mcc_code": "5814"}),
            Mov(g(16), -caso.randint(1800, 3200), "Card transaction",
                {"category": "CASH", "type": "CARD_TRANSACTION", "counterparty_name": "ESSELUNGA MESSINA",
                 "mcc_code": "5411"}),
            Mov(g(28), caso.randint(150, 260), "Interest payment", {"category": "CASH", "type": "INTEREST_PAYMENT"}),
        ]
        revolut += [
            Mov(g(15), 10000, "Top-up by *5093", {"Type": "TOPUP"}),
            Mov(g(17), -caso.randint(3500, 6500), "Ryanair", {"Type": "CARD_PAYMENT"}),
            Mov(g(19), -caso.randint(900, 1600), "Uber", {"Type": "CARD_PAYMENT"}),
            Mov(g(21), -5000, "Cash withdrawal at Banca Popolare", {"Type": "ATM"}),
            Mov(g(23), -1299, "Netflix", {"Type": "CARD_PAYMENT"}),
        ]
        paypal += [
            Mov(g(8), 1099, "Deposito generico con carta", {"Tipo": "Deposito generico con carta", "Nome": ""}),
            Mov(g(8), -1099, "Spotify Premium", {"Tipo": "Pagamento preautorizzato utenza", "Nome": "Spotify AB"}),
        ]
        if inizio.month % 2 == 0:
            ebay = caso.randint(1500, 4500)
            poste.append(Mov(g(20), -ebay, f"PAGAMENTO ON LINE {g(20):%d/%m/%Y} 14.57 PAYPAL *EBAY 35314369001 LUX 605236",
                             {}))
            paypal += [
                Mov(g(20), ebay, "Deposito generico con carta", {"Tipo": "Deposito generico con carta", "Nome": ""}),
                Mov(g(20), -ebay, "Cover per smartphone", {"Tipo": "Pagamento Checkout Express", "Nome": "Venditore eBay"}),
            ]
    esito = {}
    for nome, righe in (("poste", poste), ("tr", tr), ("revolut", revolut), ("paypal", paypal)):
        esito[nome] = sorted((m for m in righe if m.giorno <= oggi), key=lambda m: m.giorno)
    return esito


# ================================================================================ file CSV

def scrivi_tr_csv(percorso: Path, righe: list[Mov]) -> None:
    colonne = ["datetime", "date", "account_type", "category", "type", "asset_class", "name", "symbol", "shares",
               "price", "amount", "fee", "tax", "currency", "original_amount", "original_currency", "fx_rate",
               "description", "transaction_id", "counterparty_name", "counterparty_iban", "payment_reference",
               "mcc_code"]
    with percorso.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(colonne)
        for i, m in enumerate(righe):
            e = m.extra
            prezzo = ""
            if e.get("shares"):
                prezzo = f"{abs(m.importo) / 100 / float(e['shares']):.2f}"
            w.writerow([f"{m.giorno.isoformat()}T10:{i % 60:02d}:00.000Z", m.giorno.isoformat(), "DEFAULT",
                        e.get("category", "CASH"), e.get("type", ""), e.get("asset_class", ""), e.get("name", ""),
                        e.get("symbol", ""), e.get("shares", ""), prezzo, f"{m.importo / 100:.6f}", "", "", "EUR",
                        "", "", "", m.testo, f"00000000-0000-4000-8000-{i:012d}", e.get("counterparty_name", ""),
                        "IT60X0542811101000000123456" if e.get("type") == "TRANSFER_INBOUND" else "", "",
                        e.get("mcc_code", "")])


def scrivi_revolut_csv(percorso: Path, righe: list[Mov], saldo_iniziale: int = 25000) -> None:
    saldo = saldo_iniziale
    with percorso.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Type", "Product", "Started Date", "Completed Date", "Description", "Amount", "Fee", "Currency",
                    "State", "Balance"])
        for m in righe:
            saldo += m.importo
            quando = f"{m.giorno.isoformat()} 12:00:00"
            w.writerow([m.extra["Type"], "Current", quando, quando, m.testo, _en(m.importo), "0.00", "EUR", "COMPLETED",
                        _en(saldo)])
        if righe:   # un pagamento ancora in sospeso: va saltato
            ultimo = righe[-1].giorno
            w.writerow(["CARD_PAYMENT", "Current", f"{ultimo.isoformat()} 23:00:00", "", "Amazon", "-19.99", "0.00",
                        "EUR", "PENDING", ""])


def scrivi_paypal_csv(percorso: Path, righe: list[Mov]) -> None:
    saldo = 0
    with percorso.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Data", "Ora", "Fuso orario", "Nome", "Tipo", "Stato", "Valuta", "Lordo", "Tariffa", "Netto",
                    "Indirizzo email mittente", "Indirizzo email destinatario", "Codice transazione", "Titolo oggetto",
                    "Saldo", "Impatto sul saldo"])
        for i, m in enumerate(righe):
            saldo += m.importo
            w.writerow([f"{m.giorno:%d/%m/%Y}", f"10:{i % 60:02d}:00", "CET", m.extra["Nome"], m.extra["Tipo"],
                        "Completata", "EUR", _it(m.importo), "0,00", _it(m.importo), "",
                        "", f"{i:04d}PP{m.giorno:%y%m%d}X", m.testo if m.extra["Nome"] else "", _it(saldo),
                        "Accredito" if m.importo > 0 else "Addebito"])
            if m.extra["Nome"] == "Spotify AB":   # autorizzazione: va ignorata
                w.writerow([f"{m.giorno:%d/%m/%Y}", "09:00:00", "CET", "Spotify AB", "Autorizzazione generica",
                            "In sospeso", "EUR", _it(m.importo), "0,00", _it(m.importo), "", "", f"A{i:05d}", "",
                            _it(saldo), "Promemoria"])


# ================================================================================ file PDF

_LARGHEZZE = dict(zip(
    " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~",
    (278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, *([556] * 10), 278, 278, 584,
     584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722,
     667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556,
     222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584)))


class _Pdf:
    """PDF minimo scritto a mano (font Helvetica standard, testo estraibile ovunque), coordinate in millimetri.

    Non usa Qt: così il testo dei file di prova si legge allo stesso modo su Windows, macOS e Linux."""

    MM = 72 / 25.4
    ALTEZZA = 842

    def __init__(self, percorso: Path):
        self.percorso = Path(percorso)
        self.pagine: list[list[str]] = [[]]

    @staticmethod
    def _larghezza(testo: str, dimensione: float) -> float:
        return sum(_LARGHEZZE.get(c, 556) for c in testo) * dimensione / 1000

    @staticmethod
    def _stringa(testo: str) -> str:
        dati = testo.encode("cp1252", errors="replace").decode("latin-1")
        return dati.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    def testo(self, x_mm: float, y_mm: float, testo: str, dimensione: float = 8, grassetto: bool = False,
              destra: bool = False) -> None:
        x = x_mm * self.MM
        if destra:
            x -= self._larghezza(testo, dimensione)
        y = self.ALTEZZA - y_mm * self.MM
        font = "F2" if grassetto else "F1"
        self.pagine[-1].append(f"BT /{font} {dimensione:.1f} Tf {x:.2f} {y:.2f} Td ({self._stringa(testo)}) Tj ET")

    def linea(self, y_mm: float, x0: float = 15, x1: float = 195) -> None:
        y = self.ALTEZZA - y_mm * self.MM
        self.pagine[-1].append(f"0.5 w {x0 * self.MM:.2f} {y:.2f} m {x1 * self.MM:.2f} {y:.2f} l S")

    def nuova_pagina(self) -> None:
        self.pagine.append([])

    def chiudi(self) -> None:
        oggetti: list[bytes] = []
        n_pagine = len(self.pagine)
        # 1 catalogo, 2 pagine, 3-4 font, poi per ogni pagina: pagina + contenuto
        figli = " ".join(f"{5 + 2 * i} 0 R" for i in range(n_pagine))
        oggetti.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        oggetti.append(f"<< /Type /Pages /Kids [{figli}] /Count {n_pagine} >>".encode())
        for nome in ("Helvetica", "Helvetica-Bold"):
            oggetti.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{nome} /Encoding /WinAnsiEncoding >>".encode())
        for i, comandi in enumerate(self.pagine):
            flusso = "\n".join(comandi).encode("latin-1")
            oggetti.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {6 + 2 * i} 0 R "
                           "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>".encode())
            oggetti.append(b"<< /Length " + str(len(flusso)).encode() + b" >>\nstream\n" + flusso + b"\nendstream")
        uscita = bytearray(b"%PDF-1.4\n")
        posizioni = []
        for k, o in enumerate(oggetti, start=1):
            posizioni.append(len(uscita))
            uscita += f"{k} 0 obj\n".encode() + o + b"\nendobj\n"
        inizio_xref = len(uscita)
        uscita += f"xref\n0 {len(oggetti) + 1}\n0000000000 65535 f \n".encode()
        for pos in posizioni:
            uscita += f"{pos:010d} 00000 n \n".encode()
        uscita += f"trailer\n<< /Size {len(oggetti) + 1} /Root 1 0 R >>\nstartxref\n{inizio_xref}\n%%EOF\n".encode()
        self.percorso.write_bytes(bytes(uscita))


def scrivi_poste_pdf(percorso: Path, righe: list[Mov], saldo_iniziale: int = 41230,
                     saldo_finale: int | None = None) -> None:
    pdf = _Pdf(percorso)
    fine = righe[-1].giorno if righe else date.today()

    def intestazione(prima: bool) -> float:
        pdf.testo(15, 20, "Postepay", 16, True)
        if prima:
            pdf.testo(120, 20, f"RENDICONTO AL {fine:%d/%m/%Y}", 9, True)
            pdf.testo(120, 26, "Postepay Evolution n.************0000", 8)
            pdf.testo(120, 31, f"Intestato a: {TITOLARE} (DATI INVENTATI)", 8)
            pdf.testo(15, 40, "CODICE IBAN IT00X0000000000000000000000", 8)
        y = 52
        pdf.testo(15, y, "DATA", 8, True)
        pdf.testo(38, y, "VALUTA", 8, True)
        pdf.testo(83, y, "ADDEBITI", 8, True, destra=True)
        pdf.testo(110, y, "ACCREDITI", 8, True, destra=True)
        pdf.testo(114, y, "DESCRIZIONE OPERAZIONI", 8, True)
        pdf.linea(y + 1.5)
        return y + 6

    y = intestazione(True)
    voci = [Mov(righe[0].giorno if righe else fine, saldo_iniziale, "SALDO INIZIALE", {"saldo": True})] + list(righe)
    totale = saldo_iniziale + sum(m.importo for m in righe) if saldo_finale is None else saldo_finale
    voci.append(Mov(fine, totale, "SALDO FINALE", {"saldo": True}))
    for m in voci:
        parti = _a_capo(m.testo, 44)
        if y + 4 * len(parti) > 275:
            pdf.testo(15, 285, "Il rendiconto si intende approvato se non contestato entro 60 giorni.", 6)
            pdf.nuova_pagina()
            y = intestazione(False)
        pdf.testo(15, y, f"{m.giorno:%d/%m/%Y}", 8)
        if not m.extra.get("saldo"):
            pdf.testo(38, y, f"{m.giorno:%d/%m/%Y}", 8)
        colonna = 83 if m.importo < 0 else 110
        pdf.testo(colonna, y, _it(abs(m.importo)), 8, destra=True)
        for i, parte in enumerate(parti):
            pdf.testo(114, y + 3.6 * i, parte, 7.5)
        y += 3.6 * len(parti) + 1.8
    pdf.testo(15, 285, "PostePay S.p.A. - Documento di prova con dati inventati.", 6)
    pdf.chiudi()


def scrivi_tr_pdf(percorso: Path, righe: list[Mov], saldo_iniziale: int = 52340) -> None:
    """Estratto nello stile di Trade Republic: riepilogo, transazioni con saldo e panoramica finale."""
    cassa = [m for m in righe if m.extra.get("category") == "CASH" or m.extra.get("category") == "TRADING"]
    entrate = sum(m.importo for m in cassa if m.importo > 0)
    uscite = -sum(m.importo for m in cassa if m.importo < 0)
    finale = saldo_iniziale + entrate - uscite
    pdf = _Pdf(percorso)
    pdf.testo(15, 18, "TRADE REPUBLIC BANK GMBH · documento di prova con dati inventati", 7)
    pdf.testo(15, 28, "ESTRATTO CONTO RIASSUNTIVO", 12, True)
    pdf.testo(15, 38, "PRODOTTO", 6.5, True)
    pdf.testo(75, 38, "SALDO INIZIALE", 6.5, True)
    pdf.testo(110, 38, "IN ENTRATA", 6.5, True)
    pdf.testo(140, 38, "IN USCITA", 6.5, True)
    pdf.testo(195, 38, "SALDO FINALE", 6.5, True, destra=True)
    pdf.linea(39.5)
    pdf.testo(15, 45, "Conto corrente", 8)
    pdf.testo(75, 45, _it(saldo_iniziale, True), 8)
    pdf.testo(110, 45, _it(entrate, True), 8)
    pdf.testo(140, 45, _it(uscite, True), 8)
    pdf.testo(195, 45, _it(finale, True), 8, destra=True)

    def tabella(y: float) -> float:
        pdf.testo(15, y, "TRANSAZIONI SUL CONTO", 12, True)
        y += 10
        pdf.testo(150, y - 3, "IN", 6, True)
        pdf.testo(167, y - 3, "IN", 6, True)
        pdf.testo(15, y, "DATA", 6.5, True)
        pdf.testo(32, y, "TIPO", 6.5, True)
        pdf.testo(62, y, "DESCRIZIONE", 6.5, True)
        pdf.testo(159, y, "ENTRATA", 6, True, destra=True)
        pdf.testo(176, y, "USCITA", 6, True, destra=True)
        pdf.testo(195, y, "SALDO", 6.5, True, destra=True)
        pdf.linea(y + 1.5)
        return y + 8

    y = tabella(62)
    saldo = saldo_iniziale
    for m in cassa:
        if y > 265:
            pdf.nuova_pagina()
            y = tabella(20)
        saldo += m.importo
        tipo = {"CARD_TRANSACTION": ["Transazione con", "carta"], "TRANSFER_INBOUND": ["Bonifico"],
                "INTEREST_PAYMENT": ["Interessi"], "BUY": ["Commercio"]}.get(m.extra.get("type"), ["Altro"])
        descr = m.extra.get("counterparty_name") or m.extra.get("name") or m.testo
        if m.extra.get("type") == "CARD_TRANSACTION":
            descr = descr + "null"            # come negli estratti veri, a volte compare «null»
        pdf.testo(15, y, f"{m.giorno.day:02d} {MESI_IT[m.giorno.month - 1]}", 7.5)
        pdf.testo(15, y + 3.4, f"{m.giorno.year}", 7.5)
        for i, t in enumerate(tipo):
            pdf.testo(32, y + 3.4 * i, t, 7.5)
        pdf.testo(62, y, descr, 7.5)
        colonna = 159 if m.importo > 0 else 176
        pdf.testo(colonna, y, _it(abs(m.importo), True), 7.5, destra=True)
        pdf.testo(195, y, _it(saldo, True), 7.5, destra=True)
        y += 11
    if y > 240:
        pdf.nuova_pagina()
        y = 20
    pdf.testo(15, y + 8, "PANORAMICA DEL SALDO", 12, True)
    pdf.testo(15, y + 16, "CONTI FIDUCIARI", 6.5, True)
    pdf.testo(195, y + 16, "SALDO", 6.5, True, destra=True)
    pdf.testo(15, y + 22, "Banca fiduciaria di prova", 8)
    pdf.testo(195, y + 22, _it(finale, True), 8, destra=True)
    pdf.chiudi()


def _a_capo(testo: str, larghezza: int) -> list[str]:
    parole, righe, corrente = testo.split(), [], ""
    for p in parole:
        if len(corrente) + len(p) + 1 > larghezza and corrente:
            righe.append(corrente)
            corrente = p
        else:
            corrente = f"{corrente} {p}".strip()
    if corrente:
        righe.append(corrente)
    return righe or [""]


# ============================================================================== tutti insieme

def fine_periodo(oggi: date) -> date:
    """Ultimo giorno coperto dagli estratti di prova: oggi se il mese è già completo (tutti i movimenti
    cadono entro il 28), altrimenti la fine del mese scorso. Così ci sono sempre mesi interi, anche
    nei primi giorni del mese."""
    return oggi if oggi.day >= 28 else date(oggi.year, oggi.month, 1) - timedelta(days=1)


def crea_esempi(cartella: str | Path, oggi: date | None = None, mesi: int = 3) -> list[Path]:
    """Scrive i file di prova nella cartella e restituisce i percorsi."""
    oggi = oggi or fine_periodo(date.today())  # con una data precisa (test) si usa quella
    cartella = Path(cartella)
    cartella.mkdir(parents=True, exist_ok=True)
    m = movimenti(oggi, mesi)
    file = {
        "Poste - rendiconto di prova.pdf": lambda p: scrivi_poste_pdf(p, m["poste"]),
        "Trade Republic - esportazione di prova.csv": lambda p: scrivi_tr_csv(p, m["tr"]),
        "Trade Republic - estratto di prova (ultimo mese).pdf":
            lambda p: scrivi_tr_pdf(p, [x for x in m["tr"] if x.giorno >= oggi - timedelta(days=31)]),
        "Revolut - estratto di prova.csv": lambda p: scrivi_revolut_csv(p, m["revolut"]),
        "PayPal - attivita di prova.csv": lambda p: scrivi_paypal_csv(p, m["paypal"]),
    }
    esito = []
    for nome, scrivi in file.items():
        p = cartella / nome
        scrivi(p)
        esito.append(p)
    (cartella / "LEGGIMI.txt").write_text(
        "Estratti conto di PROVA, con dati inventati, per provare «Importa estratto…» nel Bilancio.\n"
        "Ordine consigliato: Poste, Trade Republic (CSV), Revolut, PayPal; poi il PDF di Trade Republic per\n"
        "vedere come l'app riconosce i movimenti già importati.\n", encoding="utf-8")
    return esito


__all__ = ["crea_esempi", "fine_periodo", "movimenti"]
