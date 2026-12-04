import time
from fonti import esma
for testo, tipo in (("Vanguard FTSE", "etf"), ("MSCI World", "etf"), ("Ferrari", "azioni"), ("IE00BK5BQT80", "tutti"),
                    ("iShares Core S&P 500", "etf"), ("Eni", "azioni"), ("Stellantis", "tutti")):
    t = time.time()
    try:
        r, note = esma.cerca_con_note(testo, tipo)
        print(f"\n### {testo} [{tipo}] {len(r)} in {time.time()-t:.1f}s note={note}")
        for s in r[:6]:
            print(" ", s.isin, s.tipo, s.cfi, s.valuta, s.inizio, "|", s.nome, "|", ", ".join(s.sedi_leggibili))
    except Exception as e:
        print(f"\n### {testo} ERRORE {e} in {time.time()-t:.1f}s")
