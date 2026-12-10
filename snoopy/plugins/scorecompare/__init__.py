"""Plugin Comparer des scorages : concordance d'un ou plusieurs scorages (automatiques...) avec
un scorage de référence (manuel) : matrices de concordance, sensibilité, spécificité, VPP, F1,
kappa ; à la seconde ou par époque de la référence (vote majoritaire) ; sur l'enregistrement
ouvert, éventuellement réuni à d'autres .exp (pistes de même nom).

Niveau : analyse (Menu.ANALYSIS).
  compare.py : calcul et rapports Markdown / CSV (sans fenêtre ; aussi tools/scoring_report.py)
  dialog.py  : fenêtre
Ne modifie aucune piste ; le rapport est enregistré seulement à la demande (nouveau fichier).
"""
from ...plugin import Menu, Plugin, tr


class ScoreComparePlugin(Plugin):
    id = "scorecompare"
    name = "Scoring comparison"
    version = "1.0"
    author = "SnooPy"
    requires = ("autoscore",)            # métriques et conversion en époques : autoscore.job
    description = ("Concordance de scorages avec un scorage de référence : matrices, sensibilité, "
                   "spécificité, kappa ; à la seconde ou par époque.")
    translations = {"en": {
        "Comparer des scorages…": "Compare scorings…", "Comparer des scorages": "Compare scorings",
        "Il faut au moins deux hypnogrammes (pistes d'époques) : une référence et un scorage à comparer.":
            "At least two hypnograms (epoch tracks) are needed: a reference and a scoring to compare.",
        "Référence": "Reference", "Scorage de référence (en général le scorage manuel).":
            "Reference scoring (usually the manual scoring).",
        "Comptage": "Count", "À la seconde": "Per second",
        "Par époque de la référence (vote majoritaire)": "Per reference epoch (majority vote)",
        "À la seconde : chaque seconde scorée des deux côtés. Par époque : l'état comparé de chaque époque de la référence est celui de la majorité de ses secondes.":
            "Per second: every second scored on both sides. Per epoch: the compared state of each reference "
            "epoch is that of the majority of its seconds.",
        "Scorages à comparer": "Scorings to compare",
        "Autres enregistrements réunis (pistes de même nom)": "Other recordings pooled (tracks with the same name)",
        "Les .exp ajoutés sont seulement lus. Leurs pistes portant les mêmes noms que la référence et les scorages cochés sont réunies à celles de cet enregistrement.":
            "The added .exp files are only read. Their tracks with the same names as the reference and the "
            "checked scorings are pooled with those of this recording.",
        "Ajouter des .exp…": "Add .exp files…", "Ajouter des .exp": "Add .exp files",
        "Choisir la référence et les scorages, puis Calculer.": "Choose the reference and the scorings, then Compute.",
        "Enregistrer le rapport…": "Save the report…", "Enregistrer le rapport": "Save the report",
        "Rapport à la seconde et par époque : PDF, Markdown (.md), tableau CSV, ou les trois (choix du type dans la boîte d'enregistrement).":
            "Report per second and per epoch: PDF, Markdown (.md), CSV table, or all three (choose the "
            "type in the save dialog).",
        "Tableau CSV (*.csv)": "CSV table (*.csv)",
        "Cocher au moins un scorage à comparer.": "Check at least one scoring to compare.",
        "pas de piste": "no track", "pistes absentes": "missing tracks",
        "Concordance des scorages": "Scoring concordance", "Rapport enregistré": "Report saved",
    }}

    def activate(self, app):
        app.add_action(Menu.ANALYSIS, "Comparer des scorages…", self.run, needs="recording")

    def run(self, app):
        from .compare import epoch_tracks
        if len(epoch_tracks(app.rec)) < 2:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(app.window, tr("Comparer des scorages"),
                                    tr("Il faut au moins deux hypnogrammes (pistes d'époques) : une référence "
                                       "et un scorage à comparer."))
            return
        from .dialog import ScoreCompareDialog
        ScoreCompareDialog(app.ctx, app.window).exec()
