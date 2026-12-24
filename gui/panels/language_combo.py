"""Searchable list of the languages Whisper understands."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QCompleter

from core.whisper_options import COMMON_LANGUAGES, LANGUAGES, language_label, resolve_language


class LanguageCombo(QComboBox):
    """Shows names, and reads and writes Whisper codes ('auto' for detection)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMinimumContentsLength(16)
        self.setToolTip("Pick the language spoken in the stream, or type to search.")
        for code in ["auto", *COMMON_LANGUAGES]:
            self.addItem(language_label(code), code)
        self.insertSeparator(self.count())
        for code in sorted(set(LANGUAGES) - set(COMMON_LANGUAGES), key=LANGUAGES.get):
            self.addItem(language_label(code), code)

        completer = QCompleter(self.model(), self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.setCompleter(completer)
        self.lineEdit().editingFinished.connect(self._commit_text)

    def language(self):
        """The chosen code. Text that matches no language keeps the last valid choice."""
        return resolve_language(self.currentText()) or self.itemData(self.currentIndex()) or "auto"

    def set_language(self, value):
        """Accepts the codes saved by earlier versions as well as names."""
        index = self.findData(resolve_language(value) or "auto")
        self.setCurrentIndex(index)
        self.setEditText(self.itemText(index))

    def _commit_text(self):
        text = self.currentText().strip()
        if text and resolve_language(text) is None:
            # Enter on a partly typed name picks the only language it can mean.
            matches = [i for i in range(self.count())
                       if self.itemData(i) and text.lower() in self.itemText(i).lower()]
            if len(matches) == 1:
                self.set_language(self.itemData(matches[0]))
                return
        self.set_language(self.language())
