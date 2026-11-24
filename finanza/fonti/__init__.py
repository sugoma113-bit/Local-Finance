"""Connettori alle fonti di dati esterne.

Ogni modulo parla con una sola fonte e non salva nulla: il salvataggio nella
cache locale avviene altrove. La rete viene usata solo quando l'utente preme
un pulsante di download o aggiornamento.

Fonti ufficiali:
- bce     Banca centrale europea (ECB Data Portal): tassi, inflazione, cambi. Senza chiave.
- sec     SEC EDGAR: bilanci delle società quotate negli Stati Uniti. Senza chiave,
          ma la SEC richiede un contatto (e-mail) nell'intestazione delle richieste.
- fred    Federal Reserve di St. Louis: dati macro USA. Chiave gratuita.
- tiingo  Prezzi di fine giornata di azioni ed ETF USA. API con licenza, chiave gratuita.
"""
