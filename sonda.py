import time, urllib.request
from fonti import esma
SERIE = [("FM", "B.U2.EUR.4F.KR.DFR.LEV"), ("FM", "D.U2.EUR.4F.KR.DFR.LEV"), ("EST", "B.EU000A2X2A25.WT"),
         ("FM", "M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA"), ("HICP", "M.U2.N.000000.4D0.ANR"), ("ICP", "M.U2.N.000000.4.ANR"),
         ("YC", "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y"), ("IRS", "M.IT.L.L40.CI.0000.EUR.N.Z"), ("EXR", "D.USD.EUR.SP00.A")]
for flusso, chiave in SERIE:
    url = f"https://data-api.ecb.europa.eu/service/data/{flusso}/{chiave}?lastNObservations=2&format=csvdata"
    t = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sonda"}), timeout=40) as r:
            righe = r.read().decode().splitlines()
        print(f"BCE {flusso}/{chiave}: {len(righe)-1} righe in {time.time()-t:.1f}s; ultima: {righe[-1][-80:]}")
    except Exception as e:
        print(f"BCE {flusso}/{chiave}: ERRORE {e}")
for testo, tipo in (("Vanguard FTSE All-World", "etf"), ("Eni", "azioni"), ("iShares Core MSCI World", "etf")):
    t = time.time()
    r, note = esma.cerca_con_note(testo, tipo)
    print(f"\n### {testo} [{tipo}] {len(r)} in {time.time()-t:.1f}s note={note}")
    for s in r[:4]:
        print(" ", s.isin, s.cfi, "|", s.nome, "|", ", ".join(s.sedi_leggibili))
