"""Classificazione automatica dei movimenti importati (tappa 9).

Ordine delle regole, dalla più forte:
1. regole imparate da te: ogni volta che correggi la categoria di un movimento importato l'app
   ricorda l'esercente e la usa le volte successive;
2. dizionario di parole note (supermercati, bollette, trasporti…);
3. codice dell'esercente delle carte (MCC), quando il file lo riporta;
4. indicazioni della banca (interessi, operazioni di borsa).
Quello che resta senza categoria finisce in «Da controllare».

Una regola di spesa applicata a un importo positivo vale come rimborso in quella categoria;
una regola di entrata non si applica mai a un'uscita.
"""

from __future__ import annotations

import re

import pandas as pd

from . import db
from .estratti import Riga, normalizza

# Parole chiave → nome della categoria (le categorie predefinite del Bilancio).
DIZIONARIO: dict[str, tuple[str, ...]] = {
    "Alimentari": ("ESSELUNGA", "CONAD", "COOP", "CARREFOUR", "LIDL", "EUROSPIN", "PENNY MARKET", "MD SPA",
                   "DESPAR", "INTERSPAR", "EUROSPAR", "ALDI", "PAM ", "PANORAMA", "IPERCOOP", "IPER ", "TIGROS",
                   "BENNET", "FAMILA", "DECO ", "SIGMA", "CRAI", "TODIS", "SUPERMERCAT", "MINIMARKET", "ALIMENTARI",
                   "MACELLERIA", "PANIFICIO", "FRUTTA", "ORTOFRUTTA", "PESCHERIA", "SALUMERIA", "NATURASI",
                   "GROS ", "U2 ", "SISA", "DESPAR", "PICK UP"),
    "Ristoranti e bar": ("MC DONALD", "MCDONALD", "BURGER KING", "KFC", "ROADHOUSE", "OLD WILD WEST",
                         "AUTOGRILL", "STARBUCKS", "CAFFE", "CAFE ", "PIZZERIA", "RISTORANTE", "TRATTORIA",
                         "OSTERIA", "SUSHI", "JUST EAT", "JUSTEAT", "DELIVEROO", "GLOVO", "UBER EATS",
                         "PASTICCERIA", "GELATERIA", "BAR ", "PUB ", "PANINOTECA", "ROSTICCERIA", "BIRRERIA",
                         "TAVOLA CALDA", "POKE", "KEBAB"),
    "Carburante": ("Q8", "TAMOIL", "ESSO", "SHELL", "AGIP", "ENILIVE", "ENI STATION", "IP STATION", "API IP",
                   "CARBURANT", "DISTRIBUTORE", "STAZIONE DI SERVIZIO", "ERG "),
    "Bollette": ("PLENITUDE", "ENEL ENERGIA", "SERVIZIO ELETTRICO", "A2A", "HERA ", "IREN", "EDISON", "ACEA",
                 "TIM ", "TELECOM", "VODAFONE", "WINDTRE", "WIND TRE", "ILIAD", "FASTWEB", "POSTEMOBILE",
                 "HO MOBILE", "HO. MOBILE", "KENA", "SORGENIA", "OCTOPUS", "ACQUEDOTTO", "TARI ", "BOLLETT"),
    "Trasporti": ("TRENITALIA", "ITALO ", "ITALOTRENO", "PEDAGG", "AUTOSTRAD", "TELEPASS", "UBER ", "FREE NOW",
                  "FREENOW", "ATAC", "FLIXBUS", "TAXI", "PARCHEGG", "EASYPARK", "MYCICERO", "TRENORD",
                  "ITABUS", "INTERBUS", "LIME ", "BOLT ", "TIER ", "DOTT ", "SAIS", "AMTS", "ANM "),
    "Viaggi": ("RYANAIR", "EASYJET", "WIZZ", "ITA AIRWAYS", "VOLOTEA", "VUELING", "BOOKING.COM", "BOOKING COM",
               "AIRBNB", "EXPEDIA", "HOTEL", "TRIVAGO", "B&B", "OSTELLO", "HOSTEL", "LUFTHANSA", "AEROPORT"),
    "Abbonamenti": ("NETFLIX", "SPOTIFY", "DISNEY", "AMAZON PRIME", "PRIME VIDEO", "AMZN DIGITAL", "DAZN",
                    "YOUTUBE", "APPLE.COM/BILL", "APPLE COM BILL", "ICLOUD", "GOOGLE ONE", "GOOGLE STORAGE",
                    "NOW TV", "NOWTV", "SKY ITALIA", "CHATGPT", "OPENAI", "ANTHROPIC", "CLAUDE.AI",
                    "MICROSOFT 365", "OFFICE 365", "AUDIBLE", "KINDLE UNLIMITED", "PARAMOUNT", "CRUNCHYROLL",
                    "DROPBOX", "CANVA", "DUOLINGO"),
    "Shopping": ("AMAZON", "AMZN", "ZALANDO", "SHEIN", "TEMU", "ALIEXPRESS", "DECATHLON", "H&M", "ZARA",
                 "PRIMARK", "MEDIAWORLD", "UNIEURO", "EURONICS", "EBAY", "VINTED", "OVS", "TEZENIS", "CALZEDONIA",
                 "DOUGLAS", "SEPHORA", "ACQUA E SAPONE", "TIGOTA", "FOOT LOCKER", "NIKE", "ADIDAS", "SUBITO"),
    "Casa": ("IKEA", "LEROY MERLIN", "BRICO", "OBI ", "AFFITTO", "CONDOMINIO", "MAISONS DU MONDE", "TECNOMAT",
             "FERRAMENTA", "KASANOVA", "JYSK"),
    "Salute": ("FARMACIA", "PARAFARMACIA", "OSPEDALE", "ASL ", "ASP ", "DENTIST", "MEDIC", "OTTIC",
               "LABORATORIO ANALISI", "POLIAMBULATORIO", "VETERINAR", "FISIOTERAP", "PALESTRA", "MCFIT",
               "VIRGIN ACTIVE"),
    "Svago": ("STEAM", "PLAYSTATION", "NINTENDO", "XBOX", "CINEMA", "UCI ", "THE SPACE", "TICKETONE",
              "TICKETMASTER", "TEATRO", "MUSEO", "POKERSTARS", "SNAI", "SISAL", "LOTTOMATICA", "BET365",
              "GOLDBET", "EPIC GAMES", "TWITCH", "CONCERT", "DISCOTECA", "LIDO", "PARCO"),
    "Istruzione": ("UNIVERSITA", "UNINA", "TASSE UNIVERSIT", "LIBRERIA", "FELTRINELLI", "MONDADORI", "UDEMY",
                   "COURSERA", "GIUNTI", "CARTOLERIA", "CORSO DI"),
    "Regali": ("REGALO", "FIORAIO", "FIORI ", "INTERFLORA"),
    "Altre uscite": ("IMPOSTA BOLLO", "IMPOSTA DI BOLLO", "COMMISSIONE", "COMMISSIONI", "CANONE", "SPESE TENUTA",
                     "BOLLO AUTO", "MULTA", "F24", "PAGOPA", "AGENZIA ENTRATE"),
    "Stipendio": ("STIPENDIO", "EMOLUMENTI", "CEDOLINO", "SALARIO", "SALARY", "PAYROLL", "RETRIBUZIONE",
                  "MENSILITA"),
    "Altre entrate": ("INTERESS", "INTEREST", "CASHBACK", "RIMBORSO", "BONUS", "PREMIO"),
    "Investimenti": ("BYBIT", "BINANCE", "COINBASE", "KRAKEN", "DEGIRO", "DIRECTA", "SCALABLE", "ETORO",
                     "PIANO DI ACCUMULO", "SAVINGS PLAN", "ACQUISTO TITOLI", "VENDITA TITOLI", "SAVEBACK"),
}

MCC: dict[str, str] = {
    **dict.fromkeys(("5411", "5412", "5422", "5441", "5451", "5462", "5499"), "Alimentari"),
    **dict.fromkeys(("5811", "5812", "5813", "5814"), "Ristoranti e bar"),
    **dict.fromkeys(("5541", "5542", "5983"), "Carburante"),
    **dict.fromkeys(("4111", "4112", "4121", "4131", "4784", "4789", "7523", "7512"), "Trasporti"),
    **dict.fromkeys(("4511", "4722", "7011", "7012", "3000", "3001"), "Viaggi"),
    **dict.fromkeys(("5912", "8011", "8021", "8043", "8062", "8099", "5976", "7997"), "Salute"),
    **dict.fromkeys(("4814", "4899", "4900"), "Bollette"),
    **dict.fromkeys(("5311", "5651", "5691", "5699", "5732", "5734", "5945", "5999", "5661", "5941", "5977"),
                    "Shopping"),
    **dict.fromkeys(("7832", "7922", "7991", "7994", "7995", "5815", "5816", "5817", "5818"), "Svago"),
    **dict.fromkeys(("8220", "8299", "5942", "5943"), "Istruzione"),
    **dict.fromkeys(("5200", "5211", "5251", "5712", "5719"), "Casa"),
    "5992": "Regali",
}


def _schema(parola: str) -> re.Pattern:
    """Inizio di parola; le parole corte (o con spazio finale) devono essere intere."""
    k = parola.strip()
    fine = r"(?![A-Z0-9])" if (len(k) <= 4 or parola.endswith(" ")) else ""
    return re.compile(r"(?<![A-Z0-9])" + re.escape(k) + fine)


_REGOLE_FISSE: list[tuple[re.Pattern, str]] = [
    (_schema(p), cat) for cat, parole in DIZIONARIO.items() for p in parole
]


def chiave(testo: str) -> str:
    """L'esercente o la controparte in forma stabile, per ricordare la categoria scelta.

    «PAGAMENTO POS 03/01/2024 MC DONALD'S ROMA ITA 606256» → «MC DONALD'S ROMA»."""
    t = normalizza(testo)
    t = re.sub(r"\b[A-Z]*\d[\w/.*-]*\b", " ", t)           # codici, date, numeri
    t = re.sub(r"[^A-Z&' ]", " ", t)
    parole = [p for p in t.split() if len(p) > 1]
    return " ".join(parole[:4])


def regole_utente(percorso=None) -> list[tuple[str, str]]:
    """(testo normalizzato, codice categoria), dalle più lunghe (più precise) alle più corte."""
    with db.connessione(percorso) as c:
        righe = c.execute("SELECT r.testo, r.categoria FROM regole_categorie r JOIN categorie c ON c.uuid = r.categoria "
                          "WHERE r.eliminato IS NULL AND c.eliminato IS NULL").fetchall()
    return sorted(((normalizza(t), cat) for t, cat in righe if t), key=lambda x: -len(x[0]))


def impara(testo: str, categoria: str, percorso=None) -> str | None:
    """Ricorda che questo esercente va in questa categoria. Restituisce la chiave salvata."""
    k = chiave(testo)
    if not k or not categoria:
        return None
    ora = db.adesso()
    with db.connessione(percorso) as c:
        esistente = c.execute("SELECT uuid FROM regole_categorie WHERE testo = ? AND eliminato IS NULL", (k,)).fetchone()
        if esistente:
            c.execute("UPDATE regole_categorie SET categoria = ?, modificato = ? WHERE uuid = ?",
                      (categoria, ora, esistente[0]))
        else:
            c.execute("INSERT INTO regole_categorie (uuid, testo, categoria, origine, creato, modificato) "
                      "VALUES (?,?,?,'utente',?,?)", (db.nuovo_uuid(), k, categoria, ora, ora))
    return k


def dimentica(testo: str, percorso=None) -> None:
    with db.connessione(percorso) as c:
        c.execute("UPDATE regole_categorie SET eliminato = ?, modificato = ? WHERE testo = ? AND eliminato IS NULL",
                  (db.adesso(), db.adesso(), normalizza(testo)))


def elenco_regole(percorso=None) -> pd.DataFrame:
    with db.connessione(percorso) as c:
        return pd.read_sql_query(
            "SELECT r.uuid, r.testo, r.categoria, c.nome AS nome_categoria FROM regole_categorie r "
            "JOIN categorie c ON c.uuid = r.categoria WHERE r.eliminato IS NULL ORDER BY r.testo", c)


class Classificatore:
    """Prepara regole e categorie una volta sola, poi classifica molte righe."""

    def __init__(self, percorso=None):
        with db.connessione(percorso) as c:
            righe = c.execute("SELECT uuid, nome, tipo FROM categorie WHERE eliminato IS NULL").fetchall()
        self.per_nome = {nome: (u, tipo) for u, nome, tipo in righe}
        self.tipo = {u: tipo for u, _, tipo in righe}
        self.utente = regole_utente(percorso)

    def _ammessa(self, codice: str | None, importo: int) -> str | None:
        if codice is None:
            return None
        if self.tipo.get(codice) == "entrata" and importo < 0:
            return None
        return codice

    def _per_nome(self, nome: str, importo: int) -> str | None:
        v = self.per_nome.get(nome)
        return self._ammessa(v[0], importo) if v else None

    def categoria(self, riga: Riga) -> tuple[str | None, str]:
        """(codice categoria o None, motivo) per una riga dell'estratto."""
        testo = normalizza(riga.testo)
        k = chiave(riga.nome)
        for regola, cat in self.utente:
            if regola and (regola == k or regola in testo):
                c = self._ammessa(cat, riga.importo)
                if c:
                    return c, "regola tua"
        if riga.investimento:
            c = self._per_nome("Investimenti", riga.importo)
            if c:
                return c, "operazione di borsa"
        for schema, nome in _REGOLE_FISSE:
            if schema.search(testo):
                c = self._per_nome(nome, riga.importo)
                if c:
                    return c, "parola nota"
        if riga.mcc in MCC:
            c = self._per_nome(MCC[riga.mcc], riga.importo)
            if c:
                return c, "codice esercente"
        tipo = normalizza(riga.tipo)
        if "INTEREST" in tipo or "INTERESS" in tipo:
            return self._per_nome("Altre entrate", riga.importo), "interessi"
        if "DIVIDEND" in tipo:
            return self._per_nome("Altre entrate", riga.importo), "dividendo"
        return None, ""


__all__ = ["Classificatore", "DIZIONARIO", "MCC", "chiave", "dimentica", "elenco_regole", "impara", "regole_utente"]
