"""Glossario: i termini usati nell'app spiegati in parole semplici."""

from __future__ import annotations

import unicodedata

TERMINI = {
    "Azione": "Una quota di proprietà di una società. Il suo prezzo sale e scende in base a risultati, aspettative e umore del mercato.",
    "ETF": "Fondo quotato in borsa che replica un indice (per esempio le azioni mondiali). Con un solo acquisto si comprano centinaia di titoli.",
    "PAC (piano di accumulo)": "Investire una cifra fissa a intervalli regolari, a prescindere dal prezzo. Riduce il rischio di entrare tutto nel momento sbagliato.",
    "Rendimento annuo composto": "Il rendimento medio annuo che, ripetuto ogni anno, porta dal valore iniziale a quello finale. Tiene conto dell'effetto «interessi sugli interessi».",
    "Volatilità": "Misura di quanto oscilla il prezzo. Una volatilità annua del 20% significa che in un anno «normale» il prezzo può scostarsi di circa ±20% dalla sua tendenza.",
    "Drawdown (calo dal picco)": "La discesa percentuale dal massimo raggiunto in precedenza. Il massimo drawdown è il peggior calo dal picco al minimo successivo.",
    "Stop-loss": "Livello di prezzo sotto il quale si decide di vendere per limitare la perdita. Con un salto di prezzo (gap) la vendita può avvenire più in basso del livello fissato.",
    "Stop che segue il prezzo": "Stop-loss calcolato dal massimo raggiunto dopo l'acquisto invece che dal prezzo di carico: sale insieme al prezzo e non scende mai.",
    "Prezzo di carico": "Il prezzo medio a cui hai comprato uno strumento.",
    "Controvalore": "Quantità posseduta moltiplicata per il prezzo attuale.",
    "Indice di Sharpe": "Rendimento in più rispetto a un investimento senza rischio, diviso per la volatilità. Più è alto, più il rendimento ha «ripagato» il rischio. Sopra 1 è considerato buono.",
    "Indice di Sortino": "Come lo Sharpe, ma conta solo le oscillazioni verso il basso, cioè quelle che fanno davvero male.",
    "Tasso privo di rischio": "Il rendimento che si otterrebbe senza correre rischi (qui l'€STR della BCE). Serve da termine di paragone.",
    "Media mobile": "Media dei prezzi degli ultimi N giorni. Smussa le oscillazioni e mostra la tendenza: prezzo sopra la media a 200 giorni indica una tendenza di fondo positiva.",
    "Incrocio delle medie": "Quando la media a 50 giorni supera quella a 200 giorni («incrocio rialzista») o scende sotto («incrocio ribassista»). Segnala un cambio di tendenza, spesso in ritardo.",
    "RSI": "Indicatore tra 0 e 100 che misura la forza degli ultimi movimenti. Sopra 70 si parla di «ipercomprato» (salita rapida), sotto 30 di «ipervenduto». Non dice quando il prezzo invertirà.",
    "MACD": "Differenza tra due medie mobili esponenziali (12 e 26 giorni), confrontata con la sua media a 9 giorni. Indica se lo slancio del prezzo sta aumentando o diminuendo.",
    "Bande di Bollinger": "Fascia attorno alla media a 20 giorni, larga due deviazioni standard. Un prezzo fuori dalla fascia indica un movimento insolitamente ampio.",
    "Supporto e resistenza": "Livelli di prezzo su cui in passato il prezzo ha invertito più volte: il supporto sta sotto il prezzo attuale, la resistenza sopra.",
    "Momentum": "Tendenza dei titoli saliti di recente a continuare a salire (e viceversa). Qui è misurato come rendimento degli ultimi 12 mesi escluso l'ultimo.",
    "Correlazione": "Quanto due strumenti si muovono insieme: +1 sempre nella stessa direzione, 0 in modo indipendente, -1 in direzioni opposte. Strumenti poco correlati diversificano meglio.",
    "Diversificazione": "Distribuire il capitale su strumenti che non si muovono tutti insieme, così le perdite di uno possono essere compensate dagli altri.",
    "Concentrazione": "Quanto il portafoglio dipende da poche posizioni. Le «posizioni equivalenti» dicono a quante posizioni di pari peso corrisponde.",
    "Contributo al rischio": "Quota delle oscillazioni complessive del portafoglio dovuta a una posizione. Può essere molto diversa dal suo peso.",
    "Rischio di cambio": "Se uno strumento è in un'altra valuta, il suo valore in euro dipende anche dal cambio: un euro più forte riduce il valore degli investimenti in dollari.",
    "Simulazione Monte Carlo": "Metodo che genera migliaia di futuri possibili a partire dai dati storici e da una componente casuale. Mostra un ventaglio di esiti, non una previsione.",
    "Mediana": "Il valore centrale: metà degli scenari finisce sopra e metà sotto.",
    "Percentile": "Il 10° percentile è il valore sotto cui finisce il 10% degli scenari; il 90° quello sotto cui finisce il 90%.",
    "Backtest": "Verifica di una regola sui dati del passato. Utile per capire, ma il passato non si ripete uguale e provare tante regole porta facilmente a risultati illusori.",
    "Dimensionamento della posizione": "Calcolo di quante azioni comprare partendo da quanto si è disposti a perdere se scatta lo stop.",
    "Rapporto rischio/rendimento": "Guadagno possibile fino all'obiettivo diviso per la perdita possibile fino allo stop. Con rapporto 2 basta avere ragione una volta su tre per andare in pari.",
    "Ricavi": "Le vendite della società in un periodo, prima di togliere i costi.",
    "Utile netto": "Quello che resta dei ricavi dopo tutti i costi, gli interessi e le tasse.",
    "Margine": "Utile diviso per i ricavi. Il margine netto dice quanti centesimi di utile restano per ogni euro venduto.",
    "Utile per azione (EPS)": "Utile netto diviso per il numero di azioni. «Diluito» significa calcolato contando anche le azioni che potrebbero essere emesse.",
    "Flusso di cassa libero": "Cassa generata dall'attività meno gli investimenti necessari. È il denaro realmente disponibile per dividendi, riacquisti o riduzione del debito.",
    "ROE": "Utile netto diviso per il patrimonio netto: quanto rende il capitale degli azionisti.",
    "Rapporto prezzo/utili (P/E)": "Prezzo dell'azione diviso per l'utile per azione. Un valore alto indica che il mercato si aspetta una forte crescita (o che il titolo è caro).",
    "Capitalizzazione": "Valore di mercato della società: prezzo dell'azione per numero di azioni.",
    "Punteggio di Piotroski": "Nove controlli sui bilanci (redditività, debito, efficienza). Più criteri sono soddisfatti, più la società appare solida. Non dice se il prezzo è conveniente.",
    "Inflazione": "Aumento generale dei prezzi. Riduce il potere d'acquisto: un rendimento del 3% con inflazione al 2% vale in realtà circa l'1%.",
    "Tasso BCE sui depositi": "Tasso di riferimento della Banca centrale europea. Quando sale, il denaro costa di più e le obbligazioni esistenti perdono valore; quando scende accade il contrario.",
    "Curva dei rendimenti": "Confronto tra i rendimenti dei titoli di Stato a breve e a lungo termine. Se il breve rende più del lungo si dice «invertita», segnale storicamente associato a rallentamenti.",
    "Spread": "Differenza di rendimento tra due titoli, per esempio tra BTP italiani e titoli più sicuri: misura il rischio percepito.",
    "Rendimento ponderato per il tempo": "Rendimento che non dipende da quando e quanto hai versato: misura solo come sono andati gli investimenti. È quello giusto per confrontarsi con un indice.",
    "Rendimento netto": "Il rendimento dopo commissioni, imposta di bollo e tasse sul guadagno. In Italia le tasse sono il 26% sui guadagni di azioni ed ETF e il 12,5% sui titoli di Stato; le regole usate dall'app sono in Impostazioni → Tasse e commissioni.",
    "Imposta di bollo": "Imposta annuale dello 0,20% sul valore degli investimenti (azioni, ETF, obbligazioni) tenuti presso un intermediario. Si paga anche se non si vende.",
    "Dividendo": "Parte degli utili che una società distribuisce agli azionisti, di solito in denaro. Negli ETF «ad accumulazione» viene reinvestito invece di essere pagato.",
    "Candela": "Disegno di una giornata di prezzi: il corpo va dall'apertura alla chiusura, le linee sottili arrivano al massimo e al minimo. Verde se la chiusura è sopra l'apertura.",
    "Heikin-Ashi": "Candele «mediate» con il giorno precedente: smussano le oscillazioni e rendono più leggibile la tendenza, ma non mostrano i prezzi reali.",
    "€STR": "Tasso a cui le banche dell'area euro si prestano denaro per un giorno, pubblicato dalla BCE. L'app lo usa come tasso privo di rischio.",
    "Cambio BCE": "Il cambio di riferimento pubblicato ogni giorno lavorativo dalla Banca centrale europea, usato per convertire in euro i valori in altre valute.",
    "Patrimonio netto": "Tutto quello che hai (conti più investimenti) meno i debiti. Nella Panoramica è la somma dei conti del Bilancio e del portafoglio.",
    "Estratto conto": "Il documento della banca con tutti i movimenti di un periodo e i saldi. L'app lo importa e controlla che i saldi tornino.",
    "Trasferimento tra conti": "Spostamento di denaro tra due conti tuoi: non è né un'entrata né una spesa, quindi non entra nel bilancio del mese.",
    "Budget": "Limite di spesa mensile che fissi per una categoria. Nel Bilancio vedi quanto ne hai già usato.",
    "Abbonamento": "Pagamento che si ripete a scadenza fissa (mensile, annuale). L'app li riconosce dagli estratti e ricorda rinnovi e fine delle prove gratuite.",
    "Plusvalenza": "Guadagno realizzato vendendo a un prezzo più alto di quello d'acquisto. In Italia è di norma tassata al 26% (12,5% per i titoli di Stato): verifica sempre le regole in vigore per il tuo caso.",
}


def _semplice(testo: str) -> str:
    t = unicodedata.normalize("NFKD", str(testo or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(t.replace("(", " ").replace(")", " ").replace("/", " ").replace("-", " ").split())


def cerca(termine: str) -> list[tuple[str, str]]:
    """Voci del glossario che corrispondono al termine cercato, le migliori per prime."""
    chiave = _semplice(termine)
    if not chiave:
        return []
    esatte, nel_titolo, nel_testo = [], [], []
    parole = chiave.split()
    for titolo, definizione in TERMINI.items():
        t = _semplice(titolo)
        parole_titolo = t.split()
        if chiave == t or all(p in parole_titolo for p in parole):
            esatte.append((titolo, definizione))
        elif len(chiave) >= 3 and chiave in t:
            nel_titolo.append((titolo, definizione))
        elif len(chiave) >= 4 and chiave in _semplice(definizione):
            nel_testo.append((titolo, definizione))
    return esatte + nel_titolo + nel_testo
