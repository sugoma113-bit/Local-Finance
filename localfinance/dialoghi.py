"""Finestre di dialogo usate dalle Impostazioni (file, cartelle, password, conferme, colori).

Sono raccolte in una classe così i test possono sostituirle con risposte preparate.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

LUNGHEZZA_MINIMA_PASSWORD = 6


def cartella_documenti() -> Path:
    p = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    return Path(p) if p else Path.home()


class DialogoNuovaPassword(QDialog):
    """Chiede se proteggere la copia con una password (scritta due volte)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Copia di sicurezza")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        self.proteggi = QCheckBox("Proteggi la copia con una password")
        lay.addWidget(self.proteggi)
        form = QFormLayout()
        self.campo1 = QLineEdit()
        self.campo1.setEchoMode(QLineEdit.EchoMode.Password)
        self.campo2 = QLineEdit()
        self.campo2.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Password", self.campo1)
        form.addRow("Ripeti la password", self.campo2)
        lay.addLayout(form)
        nota = QLabel("Se dimentichi la password, la copia non si potrà più aprire: nessuno può recuperarla.")
        nota.setObjectName("notaAttenzione")
        nota.setWordWrap(True)
        lay.addWidget(nota)
        self.errore = QLabel()
        self.errore.setObjectName("notaErrore")
        lay.addWidget(self.errore)
        pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        pulsanti.button(QDialogButtonBox.StandardButton.Ok).setText("Crea la copia")
        pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        pulsanti.accepted.connect(self._conferma)
        pulsanti.rejected.connect(self.reject)
        lay.addWidget(pulsanti)
        self.proteggi.toggled.connect(self._aggiorna)
        self._aggiorna(False)

    def _aggiorna(self, attivo: bool) -> None:
        for c in (self.campo1, self.campo2):
            c.setEnabled(attivo)

    def _conferma(self) -> None:
        if self.proteggi.isChecked():
            if len(self.campo1.text()) < LUNGHEZZA_MINIMA_PASSWORD:
                self.errore.setText(f"La password deve avere almeno {LUNGHEZZA_MINIMA_PASSWORD} caratteri.")
                return
            if self.campo1.text() != self.campo2.text():
                self.errore.setText("Le due password non coincidono.")
                return
        self.accept()

    def password(self) -> str | None:
        return self.campo1.text() if self.proteggi.isChecked() else None


class Dialoghi:
    def __init__(self, preferenze):
        self.preferenze = preferenze

    def _iniziale(self) -> Path:
        for p in (self.preferenze.ultima_cartella, cartella_documenti()):
            if p and Path(p).is_dir():
                return Path(p)
        return Path.home()

    def salva_con_nome(self, parent, titolo: str, nome: str, filtro: str) -> Path | None:
        """Con una cartella predefinita impostata si salva lì senza chiedere; altrimenti «Salva con nome»."""
        fissa = self.preferenze.cartella_esportazioni
        if fissa and Path(fissa).is_dir():
            return Path(fissa) / nome
        scelto, _ = QFileDialog.getSaveFileName(parent, titolo, str(self._iniziale() / nome), filtro)
        if not scelto:
            return None
        p = Path(scelto)
        self.preferenze.ultima_cartella = p.parent
        return p

    def apri_file(self, parent, titolo: str, filtro: str) -> Path | None:
        scelto, _ = QFileDialog.getOpenFileName(parent, titolo, str(self._iniziale()), filtro)
        return Path(scelto) if scelto else None

    def scegli_cartella(self, parent, titolo: str, iniziale: Path | None = None) -> Path | None:
        scelta = QFileDialog.getExistingDirectory(parent, titolo, str(iniziale or self._iniziale()))
        return Path(scelta) if scelta else None

    def nuova_password(self, parent) -> tuple[bool, str | None]:
        d = DialogoNuovaPassword(parent)
        ok = d.exec() == QDialog.DialogCode.Accepted
        return ok, d.password() if ok else None

    def chiedi_password(self, parent, testo: str) -> str | None:
        d = QDialog(parent)
        d.setWindowTitle("Password della copia")
        lay = QVBoxLayout(d)
        etichetta = QLabel(testo)
        etichetta.setWordWrap(True)
        lay.addWidget(etichetta)
        campo = QLineEdit()
        campo.setEchoMode(QLineEdit.EchoMode.Password)
        lay.addWidget(campo)
        pulsanti = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        pulsanti.button(QDialogButtonBox.StandardButton.Cancel).setText("Annulla")
        pulsanti.accepted.connect(d.accept)
        pulsanti.rejected.connect(d.reject)
        lay.addWidget(pulsanti)
        return campo.text() if d.exec() == QDialog.DialogCode.Accepted and campo.text() else None

    def conferma(self, parent, titolo: str, testo: str, si: str = "Continua") -> bool:
        m = QMessageBox(QMessageBox.Icon.Question, titolo, testo, parent=parent)
        bsi = m.addButton(si, QMessageBox.ButtonRole.AcceptRole)
        m.addButton("Annulla", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        return m.clickedButton() is bsi

    def informa(self, parent, titolo: str, testo: str) -> None:
        QMessageBox.information(parent, titolo, testo)

    def errore(self, parent, titolo: str, testo: str) -> None:
        QMessageBox.warning(parent, titolo, testo)

    def chiedi_testo(self, parent, titolo: str, etichetta: str, iniziale: str = "") -> str | None:
        from PySide6.QtWidgets import QInputDialog

        testo, ok = QInputDialog.getText(parent, titolo, etichetta, QLineEdit.EchoMode.Normal, iniziale)
        return testo.strip() if ok and testo.strip() else None

    def scegli_colore(self, parent, iniziale: str) -> str | None:
        c = QColorDialog.getColor(QColor(iniziale), parent, "Scegli il colore principale")
        return c.name().upper() if c.isValid() else None
