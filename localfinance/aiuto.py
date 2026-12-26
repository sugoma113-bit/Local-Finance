"""Testi dell'Aiuto: guida per ogni sezione, scorciatoie e novità di ogni versione.

Tutto è scritto qui dentro, così l'Aiuto funziona anche senza internet.
"""

from __future__ import annotations

import unicodedata

# ------------------------------------------------------------------ guida
# Per ogni sezione: una frase che dice a cosa serve, poi i passi o i punti da sapere.
GUIDA: dict[str, tuple[str, list[str]]] = {
    "panoramica": (
        "La pagina da aprire ogni giorno: in tre blocchi dice quanto hai, come va il mese e cosa c'è da fare.",
        [
            "«Quanto ho?» somma portafoglio e conti del Bilancio (patrimonio netto) e mostra il rendimento del "
            "periodo scelto.",
            "«Come va il mese?» confronta entrate, uscite e budget del mese in corso e col mese prima; «Dove vanno "
            "i soldi» mostra il grafico dei flussi con le spese e le entrate principali.",
            "«Da fare» raccoglie al massimo tre avvisi: stop raggiunti o vicini, estratti da importare, "
            "spese grandi da controllare.",
            "I collegamenti nei blocchi portano alla sezione con i dettagli.",
        ],
    ),
    "analisi": (
        "Studia uno strumento: quattro numeri chiave con una frase di lettura, il grafico e, se vuoi, i dettagli.",
        [
            "Cerca tra gli strumenti salvati; se non c'è, premi Invio e l'app lo cerca nelle fonti per aggiungerlo.",
            "Scegli il periodo con i pulsanti sopra il grafico o con «Periodo libero»; i periodi si possono salvare.",
            "La rotella sopra un grafico fa scorrere la pagina; per lo zoom usa Ctrl + rotella, trascina il "
            "grafico o scegli un periodo. Doppio clic sul grafico per tornare al periodo scelto.",
            "Passa il cursore su un grafico: accanto compare il valore esatto di quel giorno (sul grafico dei "
            "prezzi anche apertura, massimo, minimo, variazione, medie e stop).",
            "Sotto il rendimento c'è il netto: tasse, commissioni e bollo per chi avesse investito la somma "
            "indicata in Impostazioni. Per i titoli di Stato spunta «Titolo di Stato».",
            "«Opzioni del grafico» apre date esatte, periodi salvati, tipo di grafico, medie, stop e volumi.",
            "«Funzioni avanzate» apre, a schede, rischio e stop, segnali, fondamentali, confronto e grafici salvati.",
            "«Crea grafico» incrocia i dati che vuoi (prezzo, medie, volumi, rendimenti) e salva il grafico.",
            "I segnali dicono cosa è successo in passato dopo casi simili: non sono previsioni.",
        ],
    ),
    "portafoglio": (
        "Le tue operazioni e posizioni: prezzo medio, guadagni, dividendi, andamento e stato dello stop.",
        [
            "Aggiungi acquisti, vendite e dividendi a mano o importali da un file CSV o Excel (c'è un modello).",
            "Il rendimento è «ponderato per il tempo»: i versamenti non lo gonfiano.",
            "Lo stop può essere fisso sotto il prezzo medio (predefinito), «che sale col massimo» oppure il prezzo "
            "esatto del tuo ordine sul broker: si sceglie per ogni titolo.",
            "«Netto delle posizioni aperte se vendessi oggi» toglie al guadagno dei titoli che hai ancora le commissioni di vendita e le tasse, titolo per titolo; vendite e dividendi già incassati non sono compresi (il broker ha già trattenuto le tasse).",
            "Gli avvisi personalizzati (prezzo, stop, segnali) arrivano come notifiche di Windows.",
            "I dati dimostrativi DEMO servono a provare l'app e si cancellano con un clic.",
        ],
    ),
    "bilancio": (
        "Il denaro di tutti i giorni: conti, entrate e uscite, abbonamenti, budget e Piano del mese.",
        [
            "La prima volta spunta i conti che usi, scrivi il saldo di oggi e premi «Crea i conti» (o Invio). "
            "Per una banca che non è in elenco usa «Aggiungi un altro conto…».",
            "Abbonamenti: scegli un esempio (Netflix, palestra…) o «+ Aggiungi abbonamento»; selezionandone uno "
            "compaiono «Pagato», «Modifica» e «Disdici» (anche con il tasto destro).",
            "Importa l'estratto conto (Trade Republic, Revolut, PayPal, Poste): prima vedi un'anteprima e "
            "controlli i saldi, poi confermi.",
            "Le categorie si imparano: correggi un movimento e l'app propone la stessa regola per i simili.",
            "I trasferimenti tra conti tuoi e i pagamenti PayPal abbinati non vengono contati due volte.",
            "«Da controllare» raccoglie i movimenti dubbi; i doppioni vengono riconosciuti e saltati.",
            "Il Piano del mese dice quanto puoi spendere senza intaccare il piano di accumulo.",
        ],
    ),
    "pianifica": (
        "Prove sul futuro e sul passato, per decidere con i numeri davanti.",
        [
            "«Futuro» simula migliaia di scenari dai dati storici: guarda il ventaglio, non un numero solo.",
            "«Piano di accumulo» calcola il piano e confronta investire tutto subito o a rate.",
            "«Quante azioni» parte da quanto sei disposto a perdere se scatta lo stop.",
            "«Prova dello stop» verifica uno stop-loss sullo storico di uno strumento.",
        ],
    ),
    "assistente": (
        "Domande sui tuoi dati a un modello che gira sul tuo PC con Ollama: nessun dato esce dal computer.",
        [
            "Serve Ollama (gratuito, ollama.com) con un modello di testo, per esempio «ollama pull qwen3:8b». "
            "L'app lo trova da sola; «Aggiorna elenco» lo cerca di nuovo.",
            "Controllo a tre ruoli: l'analista risponde usando gli strumenti dell'app (portafoglio, scenari, "
            "schede); il programma controlla che ogni numero della risposta sia nei dati; il verificatore segnala "
            "affermazioni non sostenute, consigli e ipotesi mancanti; il critico corregge la risposta solo se serve. "
            "I modelli lavorano uno dopo l'altro, mai insieme: il PC regge, ma la risposta richiede più tempo.",
            "Sotto ogni risposta: «Controllato: 5 numeri su 5 trovati nei dati» oppure «Da controllare» con i numeri "
            "non trovati, e le fonti, cioè gli strumenti dell'app usati.",
            "Non è consulenza finanziaria: l'assistente non dice cosa comprare o vendere.",
        ],
    ),
    "mercati": (
        "Tre schede: «Per te» (preferiti, i più mossi, titoli principali), la ricerca e il quadro economico.",
        [
            "«Per te»: i tuoi preferiti, i titoli più mossi di oggi o della settimana e circa 40 azioni ed ETF "
            "principali. I prezzi sono le chiusure delle borse: a borsa chiusa vedi l'ultima con la sua data; quando "
            "una borsa chiude una seduta l'app scarica da sola la nuova chiusura (controllo ogni ora, o subito con "
            "«Aggiorna dati»).",
            "Con Yahoo acceso, a borsa aperta i prezzi di portafoglio, preferiti e titoli principali si aggiornano "
            "ogni 5 minuti durante la seduta («Alle 15:42 · ritardo ~15 min»). Se le richieste del giorno non "
            "bastano per tutti, restano portafoglio e preferiti, e se serve l'intervallo si allunga. Alla chiusura "
            "torna la chiusura ufficiale. Si spegne in Impostazioni.",
            "La stellina ☆ mette un titolo tra i preferiti; un clic sulla riga lo apre in Analisi. Quando importi "
            "i movimenti di Trade Republic nel Bilancio, l'app propone di aggiungere i titoli comprati.",
            "«Cerca»: scrivi un nome anche parziale («MSCI World», «Ferrari») o un ISIN. L'Europa "
            "viene dal registro FIRDS dell'ESMA, gli Stati Uniti dall'elenco della SEC (serve il contatto SEC).",
            "Scegli un risultato per vedere la scheda: tipo, ISIN, valuta, borse dove si negozia, accumulazione o "
            "distribuzione per gli ETF.",
            "«Analizza» (o doppio clic) apre lo strumento in Analisi; se non è salvato, scegli la borsa e l'app ne "
            "scarica i prezzi.",
            "«Economia»: tassi, inflazione, rendimenti e cambi da BCE e FRED, aggiornati con «Aggiorna dati». Se "
            "qualcosa non arriva, la scheda dice quale indicatore e perché.",
        ],
    ),
    "dati": (
        "Gli strumenti salvati, da dove arrivano i loro prezzi e se le fonti funzionano.",
        [
            "Aggiungi uno strumento per ticker o ISIN; l'app sceglie la fonte migliore e tiene delle riserve.",
            "Puoi importare prezzi da un file dell'emittente.",
            "«Verifica tra fonti» confronta gli ultimi prezzi di fonti diverse.",
            "In «Mostra dettagli», «Prova le connessioni» controlla BCE, ESMA e GitHub e dice, per ognuno, se "
            "risponde o perché no (rete, certificato, servizio lento).",
            "«Controlla i miei dati» fa un giro di verifiche sull'archivio, senza rete e senza cambiare nulla: "
            "vendite oltre le quote possedute, operazioni doppie o con data futura, titoli senza prezzi o con prezzi "
            "vecchi, salti di prezzo sospetti (frazionamenti), prezzi di Londra in pence, cambi mancanti, copie di "
            "sicurezza vecchie. «Copia il rapporto» copia un testo senza importi, quantità, prezzi né nomi dei conti.",
        ],
    ),
    "impostazioni": (
        "Aspetto, cartelle, copie di sicurezza, chiavi delle fonti, segnali, notifiche e aggiornamenti.",
        [
            "Le chiavi delle fonti stanno nella cassaforte di Windows, non nei file dell'app.",
            "Le copie di sicurezza possono avere una password; ogni settimana l'app ne fa una automatica.",
            "«Tasse e commissioni»: aliquote, bollo e costi degli ordini, ognuno valido da una data. Se qualcosa "
            "cambia aggiungi una regola «da oggi»: i periodi passati restano con i valori di allora.",
            "Da qui puoi riaprire il primo avvio guidato e controllare gli aggiornamenti.",
        ],
    ),
    "aiuto": (
        "Questa pagina: guida, glossario, scorciatoie e novità, tutto disponibile anche senza internet.",
        ["Premi F1 in qualsiasi sezione per aprire qui la sua guida."],
    ),
}

SCORCIATOIE: list[tuple[str, str]] = [
    ("F1", "Apre l'Aiuto della sezione in cui ti trovi"),
    ("F5", "Aggiorna i dati (di nuovo per annullare)"),
    ("Ctrl+1 … Ctrl+9", "Va alla sezione corrispondente del menu, nell'ordine"),
    ("Tab sulla barra delle icone", "Allarga il menu mostrando i nomi"),
    ("Esc", "Richiude il menu allargato"),
]

# ------------------------------------------------------------------ novità
# Dalla più recente. La prima voce deve corrispondere alla versione dell'app (c'è un test).
NOVITA: list[tuple[str, list[str]]] = [
    ("0.17.1", [
        "Titoli di Londra in Mercati: se la fonte non dice se i prezzi sono in pence, sterline o dollari (succede "
        "con Yahoo spento) la riga mostra «valuta da confermare»; con il clic destro scegli tu la valuta, e la "
        "scelta vale anche per lo storico e per gli scaricamenti successivi.",
        "Importazione da file: nuova valuta «GBp – pence di sterlina» (i prezzi si dividono per 100); per un "
        "titolo di Londra con prezzi alti l'app la propone da sola.",
    ]),
    ("0.17.0", [
        "Dati › «Controlla i miei dati»: un collaudo dell'archivio sul tuo PC, senza rete e senza cambiare nulla. "
        "Trova vendite oltre le quote possedute, operazioni doppie o con data futura, titoli senza prezzi o fermi, "
        "salti di prezzo sospetti, prezzi di Londra in pence, cambi mancanti e copie di sicurezza vecchie. Il "
        "rapporto da copiare non contiene importi.",
        "Aggiornamenti automatici: l'app controlla al massimo una volta al giorno la pagina dei rilasci di "
        "GitHub e, se c'è una versione definitiva nuova, la propone; prima di installare fa una copia di sicurezza "
        "e controlla l'impronta del Setup.",
        "Durante la seduta non si contano più fra i titoli da aggiornare quelli di operazioni eliminate.",
    ]),
    ("0.16.0", [
        "Prezzi durante la seduta: con Yahoo acceso, a borsa aperta portafoglio, preferiti e titoli principali si "
        "aggiornano ogni 5 minuti, con l'ora e la scritta «ritardo ~15 min». Il Portafoglio mostra valore e «Oggi» "
        "con questi prezzi e controlla gli stop anche durante la seduta.",
        "Una sola richiesta ogni 20 titoli e al massimo 90 richieste al giorno: se non bastano, prima restano "
        "portafoglio e preferiti, poi l'intervallo si allunga. I prezzi della seduta non entrano nello storico: "
        "la sera arriva la chiusura ufficiale e li sostituisce.",
        "Si spegne in Impostazioni › Fonti, sotto Yahoo.",
        "Nuova sezione Assistente: domande sui tuoi dati a un modello locale (Ollama). Con il controllo a tre ruoli "
        "un verificatore ricontrolla numeri e affermazioni e un critico corregge la risposta se serve; sotto ogni "
        "risposta vedi quanti numeri sono stati trovati nei dati e quali strumenti dell'app sono le fonti.",
    ]),
    ("0.15.5", [
        "Con la finestra stretta o il testo grande i pulsanti del periodo (1G…Max) non si schiacciano più: le date "
        "«dal/al» vanno sotto. Anche i pulsanti in alto del Portafoglio vanno sotto il titolo invece di uscire.",
        "Le intestazioni delle tabelle crescono con la dimensione del testo come il contenuto.",
        "Le colonne nascoste del Portafoglio sono sempre le stesse alla stessa larghezza, all'avvio come dopo un "
        "cambio del testo.",
        "Passando sul simbolo di un titolo si legge cosa comprende il suo gruppo (per esempio «Consumi: auto, lusso, "
        "commercio e beni di uso quotidiano»). Il colore del settore c'è ora per i principali titoli del FTSE MIB "
        "e per i grandi titoli europei e americani.",
        "All'avvio con il testo «grande» salvato tutta l'interfaccia è grande (prima pulsanti e testi restavano "
        "normali).",
        "Anche il Bilancio e i pulsanti sotto le Posizioni vanno a capo con la finestra stretta; «BRK.B» e «BRK-B» "
        "sono riconosciuti come titolo americano in dollari.",
        "Le quattro schede in cima al Portafoglio diventano 2 + 2 con importi lunghi o testo grande, e i campi di "
        "Pianifica si dispongono su meno colonne invece di uscire dalla finestra.",
    ]),
    ("0.15.4", [
        "Righe dei titoli più leggibili: nome e prezzo più grandi, righe più alte, nomi lunghi accorciati con «…»; "
        "tutto cresce con «Dimensione del testo» delle Impostazioni.",
        "Ogni titolo ha un simbolo con le lettere del ticker (ENI, ENEL, ISP): tondo per le azioni, quadrato per "
        "ETF ed ETC. Il colore dice il settore delle azioni principali (Tecnologia, Finanza, Energia, Industria, "
        "Consumi, Salute) o la classe dello strumento (ETF azionario, obbligazionario, oro, cripto); il gruppo è "
        "scritto anche sotto il nome. Niente loghi: sono marchi delle società.",
        "La data della chiusura compare una volta sola in testa alla lista; i preferiti oltre 10 si aprono con "
        "«Mostra tutti».",
        "Portafoglio: simbolo colorato e nome in grassetto; se la finestra è stretta si nascondono prima Peso, Oggi "
        "e Prezzo medio, non i nomi.",
        "Corretta la classificazione degli strumenti: Netflix non risulta più un ETF né Goldman Sachs una materia "
        "prima, e BTC-EUR è riconosciuto come cripto (in Pianifica scenari prudenti come previsto).",
    ]),
    ("0.15.3", [
        "Mercati come nelle app di trading: in alto lo stato delle borse (Milano, Xetra, Parigi, Amsterdam, Londra, "
        "New York), aperta o chiusa e quando riapre, aggiornato ogni secondo e calcolato sul tuo PC.",
        "A borsa chiusa vedi l'ultima chiusura con la sua data («Chiusura del 22/12»). La chiusura del giorno arriva "
        "la sera stessa: l'app controlla ogni ora se una borsa ha chiuso una seduta nuova.",
        "Mai una pagina vuota: se manca una fonte di prezzi un riquadro spiega cosa fare, con «Attiva Yahoo Finance» "
        "(gratuito, senza chiave) o una chiave gratuita. Attivata la fonte, i prezzi arrivano subito.",
        "Se l'app parte senza connessione, riprova da sola quando la connessione torna.",
    ]),
    ("0.15.2", [
        "Estratti Revolut aperti e risalvati con Excel: l'app prova i decimali col punto e con la virgola e tiene la "
        "lettura in cui i saldi tornano. Se non torna nessuna, nessuna riga è spuntata da sola.",
        "Prezzi molto piccoli (per esempio cripto sotto 0,001) leggibili su assi, tabelle e stop.",
        "La valuta dei prezzi è la stessa in Portafoglio, Analisi, Pianifica e Rapporto: un titolo americano comprato "
        "in euro resta in dollari. I titoli di Londra in pence vengono riportati in sterline.",
        "Quantità o prezzi come «1.250» in un file di operazioni: l'app chiede quale numero intendi.",
        "Pianifica conta gli anni giusti per cripto (7 giorni su 7) e dati settimanali o mensili: per le cripto il "
        "ventaglio degli scenari diventa più largo, cioè più prudente.",
        "«Netto delle posizioni aperte se vendessi oggi»: vendite e dividendi già incassati non vengono tassati di nuovo.",
        "Saldo nel tempo ricostruito dai movimenti importati anche prima del saldo iniziale.",
        "Grafici: niente menu in inglese col tasto destro; la scala minima vale solo per i saldi in euro; ogni conto "
        "nuovo riceve un colore diverso (con il nome del colore nella scelta).",
    ]),
    ("0.15.1", [
        "Le tabelle non restano più schiacciate all'avvio: si rimisurano quando tema e dimensione del testo sono pronti.",
        "Numeri dei grafici all'italiana («20.000», «1,2 mln»), senza «1e+08».",
        "Una piccola variazione su un saldo grande non sembra più un crollo: l'asse mostra almeno il ±2,5% del livello.",
        "Conti con lo stesso colore hanno linee diverse; con un solo giorno di dati compare una frase al posto del grafico vuoto.",
    ]),
    ("0.15.0", [
        "Numeri letti sempre allo stesso modo: «1.500» negli importi è millecinquecento, «12.5» è 12,50; per "
        "prezzi e quantità come «1.250» l'app chiede quale intendi. «inf» e date impossibili non sono accettati.",
        "Estratti più robusti: Excel di Poste con importi numerici letti bene, righe eliminate da te che non "
        "tornano reimportando (puoi rimetterle spuntandole), due ordini uguali dello stesso giorno restano due, "
        "messaggi d'errore solo in italiano.",
        "Valute: un'azione in dollari comprata in euro è valutata col cambio BCE; senza cambio i titoli restano "
        "fuori dal totale (segnato «parziale»), mai contati 1 a 1.",
        "Stop come sul broker: fisso sotto il prezzo medio (predefinito), che sale col massimo, oppure il prezzo "
        "del tuo ordine.",
        "Abbonamenti: «Pagato» non registra due volte lo stesso pagamento, si può annullare, propone la data del "
        "rinnovo; i rinnovi al 31 non scivolano più al 28.",
        "Pianifica prudente: rendimento ipotetico per tipo di titolo, «come nel passato» solo con almeno 3 anni "
        "di prezzi e con un tetto del 12%, valori netti di tasse e bollo; calcolatore del piano corretto.",
        "Il tuo rendimento annuo personale nel Portafoglio; «da inizio anno» calcolato dal 31 dicembre; segnali "
        "più severi e nella pagina iniziale solo quelli con un vantaggio storico chiaro.",
    ]),
    ("0.14.2", [
        "«Cambia cartella» sposta solo i file di Local Finance: gli altri file della cartella non vengono più "
        "toccati. Se scegli una cartella che contiene già altri file, i dati vanno nella sottocartella "
        "«Local Finance».",
        "Se il file dei dati è rovinato, vuoto o sparito, all'avvio l'app propone di ripristinare la copia più "
        "recente; il file rovinato viene messo da parte, mai cancellato.",
        "Chiusura senza errori anche durante un aggiornamento; Esc durante lo scaricamento di una nuova versione "
        "la annulla davvero.",
        "Corretto il falso avviso «archivio danneggiato» con le cartelle di rete o con «%» nel nome.",
    ]),
    ("0.14.1", [
        "Connessioni sicure con i certificati di Windows: risolve «BCE non raggiungibile» sui PC con antivirus "
        "che controllano le connessioni HTTPS.",
        "Messaggi d'errore più precisi (rete, certificato, servizio lento) e «Prova le connessioni» in Dati.",
        "Apertura dell'app circa tre volte più rapida: le pagine non si ridisegnano più due volte all'avvio.",
        "Bilancio e Panoramica si aggiornano in circa metà del tempo; corretto un file lasciato aperto quando "
        "si importa un archivio non valido della versione 2.",
    ]),
    ("0.14.0", [
        "Menu riordinato: Panoramica, Portafoglio, Bilancio, Analisi, Pianifica, Mercati.",
        "Panoramica: confronto col mese prima e «Dove vanno i soldi», con il grafico dei flussi e le spese e "
        "le entrate principali del mese.",
    ]),
    ("0.13.0", [
        "Mercati → «Per te»: preferiti con la stellina, i più mossi di oggi e della settimana e i titoli "
        "principali, con le chiusure che arrivano da sole a fine seduta.",
        "Importando l'estratto di Trade Republic l'app propone di aggiungere ai preferiti i titoli comprati.",
        "Abbonamenti più semplici: esempi pronti, azioni sull'abbonamento scelto e menu del tasto destro.",
        "Analisi più ordinata: periodi e grafico in vista, «Opzioni del grafico» e «Funzioni avanzate» a schede.",
        "Corretti i nomi delle schede tagliati (per esempio «Movimenti»).",
    ]),
    ("0.12.1", [
        "Corretto un blocco dei grafici: allontanando troppo lo zoom l'asse delle date andava in errore.",
        "La rotella sopra i grafici ora fa scorrere la pagina; lo zoom si fa con Ctrl + rotella.",
        "Bilancio: Invio crea i conti, il pulsante dice quanti ne crea e c'è «Aggiungi un altro conto…».",
    ]),
    ("0.12.0", [
        "Grafici: passando il cursore compare, accanto, il valore esatto di quel giorno, con un mirino.",
        "Rendimento netto di tasse, commissioni e bollo in Analisi, e guadagno netto «se vendessi oggi» nel "
        "Portafoglio.",
        "Impostazioni → «Tasse e commissioni»: regole con data di validità, modificabili nel tempo.",
    ]),
    ("0.11.0", [
        "Mercati → «Cerca azioni ed ETF»: tutte le azioni e gli ETF delle borse europee (registro ufficiale "
        "dell'ESMA) e le società USA (elenco della SEC), per nome o ISIN, con scheda e «Analizza».",
        "Mercati → «Economia»: se gli indicatori non arrivano, la pagina dice quali e perché.",
    ]),
    ("0.10.0", [
        "Primo avvio guidato: cartella dei dati, tema, come iniziare e aggiornamenti, in cinque passi.",
        "Aiuto completo: guida per ogni sezione (anche con F1), glossario con ricerca, scorciatoie, novità.",
        "Aggiornamenti automatici facoltativi, con verifica del file e copia di sicurezza prima di installare.",
        "Nuove scorciatoie: F1, F5 e Ctrl+1 … Ctrl+9.",
    ]),
    ("0.9.0", [
        "Importazione degli estratti conto con anteprima e controllo dei saldi.",
        "Categorie imparate, «Da controllare», doppioni, trasferimenti tra conti e abbinamento PayPal.",
        "Pagamenti ricorrenti, promemoria e Piano del mese con semaforo del piano di accumulo.",
    ]),
    ("0.8.0", [
        "Bilancio: conti, movimenti con categorie ed etichette, abbonamenti, budget e grafico dei flussi.",
        "Patrimonio netto nella Panoramica.",
    ]),
    ("0.7.0", [
        "Pianifica: scenari futuri, piano di accumulo, quante azioni comprare, prova dello stop.",
        "Mercati con frasi di lettura e avvisi personalizzati con notifica di Windows.",
    ]),
    ("0.6.0", [
        "Portafoglio e Panoramica: operazioni, prezzo medio, guadagni, dividendi, rendimento e stop.",
    ]),
    ("0.5.0", ["Segnali tecnici e di candela con quello che è successo dopo nella storia."]),
    ("0.4.0", ["Analisi: numeri chiave, grafici, periodi e «Crea grafico»."]),
    ("0.3.0", ["Fonti dati ufficiali con riserve, verifica tra fonti e ricerca per ISIN."]),
    ("0.2.0", ["Impostazioni: cartella dei dati, esportazioni, copie di sicurezza, cassaforte, temi."]),
    ("0.1.0", ["Prima versione: finestra, menu a icone e temi scuri."]),
]


def _semplice(testo: str) -> str:
    t = unicodedata.normalize("NFKD", str(testo or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(t.split())


def cerca_guida(testo: str) -> list[str]:
    """Chiavi delle sezioni la cui guida contiene tutte le parole cercate."""
    parole = _semplice(testo).split()
    if not parole:
        return list(GUIDA)
    trovate = []
    for chiave, (frase, punti) in GUIDA.items():
        tutto = _semplice(" ".join([chiave, frase, *punti]))
        if all(p in tutto for p in parole):
            trovate.append(chiave)
    return trovate


def novita_dopo(versione_vista: str, attuale: str) -> list[tuple[str, list[str]]]:
    """Le novità delle versioni successive a quella vista l'ultima volta, fino all'attuale."""
    from .servizi.aggiornamenti import numeri_versione

    da, a = numeri_versione(versione_vista), numeri_versione(attuale)
    return [(v, punti) for v, punti in NOVITA if da < numeri_versione(v) <= a]
