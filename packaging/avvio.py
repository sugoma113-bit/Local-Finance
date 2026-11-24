"""Punto di ingresso per l'eseguibile."""
import sys

from localfinance.app import main

if __name__ == "__main__":
    sys.exit(main(sys.argv))
