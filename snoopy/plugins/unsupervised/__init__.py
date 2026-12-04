"""Plugin Scorage non supervisé (Outils ▸ Scorage non supervisé) : états découverts sans scorage
manuel ni seuil, sur toutes les voies utiles (plusieurs EEG, EMG, accéléromètre, magnétomètre,
pouls (PPG), température, position…) ; rongeur ou humain.

  features.py : mesures par rôle de voie (spectre, forme du spectre, dynamique de l'EEG, cohérence
                entre voies, EMG, mouvement, posture, rotation, pouls, autres voies)
  model.py    : équilibre des modalités, ACP par bloc, UMAP, mélange de gaussiennes (BIC),
                hypnodensité (distance de Mahalanobis aux centroïdes), lissage HMM
  job.py      : rôles des voies, calcul complet, pistes de sortie
  dialog.py   : fenêtre
Écrit de NOUVELLES pistes « Unsupervised hypnogram » + hypnodensité ; rien n'est écrasé.
Approche inspirée de Nyx (BoccaraLab, LGPL-3.0), réécrite : pas de seuil EMG, mesures multimodales.
"""
from ...plugin import Menu, Plugin, tr


class UnsupervisedPlugin(Plugin):
    id = "unsupervised"
    name = "Unsupervised scoring"
    version = "1.0"
    author = "SnooPy"
    description = ("Scorage non supervisé, sans seuil : mesures multimodales (EEG, EMG, accéléromètre, "
                   "pouls…), UMAP, clustering, hypnodensité ; nouvelle piste d'hypnogramme.")
    requires = ("autoscore",)
    translations = {"en": {
        "Scorage non supervisé": "Unsupervised scoring", "Scorage non supervisé…": "Unsupervised scoring…",
        "Voies (rôle de chaque voie ; plusieurs EEG, EMG, PPG, autres possibles)":
            "Channels (role of each channel; several EEG, EMG, PPG, others allowed)",
        "Sélectionner plusieurs lignes (Maj / Ctrl + clic) puis choisir le rôle sur l'une d'elles : "
        "il s'applique à toutes.":
            "Select several rows (Shift / Ctrl + click), then pick the role on one of them: "
            "it applies to all of them.",
        "Voie": "Channel", "Fréq. (Hz)": "Rate (Hz)", "Rôle": "Role", "—": "—",
        "PPG (pouls)": "PPG (pulse)", "Autre (température, position…)": "Other (temperature, position…)",
        "Acc X": "Acc X", "Acc Y": "Acc Y", "Acc Z": "Acc Z", "Mag X": "Mag X", "Mag Y": "Mag Y", "Mag Z": "Mag Z",
        "Cohérence EEG": "EEG coherence", "Mouvement": "Movement", "Posture": "Posture",
        "Rotation (magnétomètre)": "Rotation (magnetometer)", "Pouls": "Pulse", "Autres voies": "Other channels",
        "Réglages": "Settings", "Préréglage": "Preset", "Rongeur": "Rodent", "Humain": "Human",
        "Fenêtre / pas": "Window / step", "Réduction": "Reduction", "ACP seule": "PCA only",
        "umap-learn absent : mettre à jour l'environnement (environment.yml)":
            "umap-learn missing: update the environment (environment.yml)",
        "Nombre de clusters automatique (BIC)": "Automatic number of clusters (BIC)", "Clusters": "Clusters",
        "fixe": "fixed", "auto": "auto", "Lissage HMM": "HMM smoothing",
        "Lissage temporel (HMM, transitions apprises sur l'enregistrement) ; 0 = aucun":
            "Temporal smoothing (HMM, transitions learnt on the recording); 0 = none",
        "Contexte temporel (moyennes sur ±5 s et ±30 s)": "Temporal context (means over ±5 s and ±30 s)",
        "Poids": "Weights",
        "Poids de chaque modalité (toutes ses voies réunies) ; 0 = ignorée":
            "Weight of each modality (all its channels together); 0 = ignored",
        "Retirer l'activité soutenue du clustering": "Remove sustained activity from the clustering",
        "Piste d'activité": "Activity track", "Élargir chaque mouvement de": "Widen each movement by",
        "Période active d'au moins": "Active period of at least", "État des périodes actives": "State of active periods",
        "Aucune piste d'événements : Outils ▸ Détection de l'activité":
            "No event track: Tools ▸ Activity detection",
        "Aucun seuil : mesures continues, réduction (UMAP), mélange de gaussiennes ; "
        "hypnodensité = distance de Mahalanobis aux centroïdes.":
            "No threshold: continuous measures, reduction (UMAP), Gaussian mixture; "
            "hypnodensity = Mahalanobis distance to the centroids.",
        "Calculer": "Compute", "Arrêter": "Stop", "Calcul en cours…": "Computing…", "Annulé.": "Cancelled.",
        "Choisir le rôle d'au moins une voie.": "Choose the role of at least one channel.",
        "choisis par le BIC parmi": "chosen by BIC among", "activité soutenue": "sustained activity",
        "Nuage UMAP (2D) coloré par cluster ; clic : aller à cet instant":
            "UMAP cloud (2D) colored by cluster; click: go to that time",
        "Clusters : nommer chaque cluster (même nom = regroupés dans un même état)":
            "Clusters: name each cluster (same name = merged into one state)",
        "Cluster": "Cluster", "% du temps": "% of time", "Épisode moyen": "Mean episode", "État": "State",
        "Nom de la piste": "Track name", "Créer la piste": "Create the track",
        "Pistes ajoutées à l'enregistrement ouvert": "Tracks added to the open recording",
        "Nuage UMAP (2D) ; clic : aller à cet instant": "UMAP cloud (2D); click: go to that time",
        "Couleur des points : clusters, ou états d'un hypnogramme existant "
        "(aide à choisir le nombre de clusters et à les nommer)":
            "Point colors: clusters, or states of an existing hypnogram "
            "(helps choose the number of clusters and name them)",
        "Couleurs": "Colors", "Hypnogramme": "Hypnogram", "non scoré": "not scored",
        "Hypnogramme (majoritaire)": "Hypnogram (majority)",
        "Enregistrer…": "Save…", "Charger…": "Load…",
        "Enregistrer le résultat (nuage, clusters, noms, réglages) dans un fichier .npz":
            "Save the result (cloud, clusters, names, settings) to a .npz file",
        "Recharger un résultat enregistré (sans recalculer)": "Reload a saved result (no recomputation)",
        "Enregistrer le résultat": "Save the result", "Charger un résultat": "Load a result",
        "Résultat non supervisé": "Unsupervised result", "Résultat enregistré": "Result saved",
        "Résultat chargé": "Result loaded",
        "Ce résultat a été calculé sur un autre enregistrement": "This result was computed on another recording",
        "Le charger quand même ?": "Load it anyway?",
        "États (après regroupement) : médianes": "States (after merging): medians",
        "Médianes par état, après regroupement des clusters (même nom = même état), activité soutenue comprise":
            "Medians per state, after merging clusters (same name = same state), sustained activity included",
        "Tonus (EMG RMS)": "Muscle tone (EMG RMS)", "Pouls (bpm)": "Heart rate (bpm)",
        "Régularité du pouls": "Pulse regularity", "Mouvement (VeDBA)": "Movement (VeDBA)",
        "Posture : élévation (pitch, °)": "Posture: elevation (pitch, °)",
        "Posture : inclinaison latérale (roll / bank, °)": "Posture: bank (roll, °)",
        "Contexte temporel (moyennes glissantes, durées ci-dessous)":
            "Temporal context (moving averages, durations below)",
        "Contexte : court / long (±)": "Context: short / long (±)",
        "Continuité d'un état (pondération)": "State continuity (weighting)",
        "Pouls attendu (bpm)": "Expected pulse (bpm)", "Fenêtre du pouls": "Pulse window",
        "UMAP : voisins / distance min.": "UMAP: neighbors / min. distance",
        "Contexte court : moyenne sur ± cette durée autour de chaque pas ; 0 = aucun":
            "Short context: mean over ± this duration around each step; 0 = none",
        "Contexte long : moyenne sur ± cette durée ; 0 = aucun": "Long context: mean over ± this duration; 0 = none",
        "Durée sur laquelle une mesure doit rester cohérente pour compter pleinement (autocorrélation à ce "
        "décalage) ; ordre de grandeur de l'épisode le plus court ; 0 = pas de pondération":
            "Duration over which a measure must stay consistent to count fully (autocorrelation at this lag); "
            "about the shortest episode; 0 = no weighting",
        "Pouls le plus lent attendu (battements par minute)": "Slowest expected pulse (beats per minute)",
        "Pouls le plus rapide attendu (battements par minute)": "Fastest expected pulse (beats per minute)",
        "Fenêtre d'estimation du pouls : au moins 4–5 battements au pouls le plus lent":
            "Pulse estimation window: at least 4–5 beats at the slowest pulse",
        "UMAP : nombre de voisins (structure locale ↔ globale)": "UMAP: number of neighbors (local ↔ global structure)",
        "UMAP : distance minimale entre points du nuage (0 = groupes serrés)":
            "UMAP: minimum distance between cloud points (0 = tight groups)",
        "Passe-haut EMG (tonus)": "EMG high-pass (tone)", "Fréquence commune": "Common rate",
        "Passe-haut de l'EMG avant le calcul du tonus (RMS) et des bouffées":
            "EMG high-pass before computing tone (RMS) and bursts",
        "Rééchantillonner toutes les voies (plus rapide, perd les hautes fréquences)":
            "Resample all channels (faster, loses high frequencies)",
        "Tout calculer": "Compute all", "1 · Mesures": "1 · Measures", "2 · Réduction": "2 · Reduction",
        "3 · Clustering": "3 · Clustering", "Mesures": "Measures", "Réduction": "Reduction",
        "Clustering": "Clustering", "à refaire": "to redo", "mesures": "measures", "réduction": "reduction",
        "clustering": "clustering", "Déjà à jour.": "Already up to date.", "pas": "steps",
        "Mesures calculées": "Measures computed", "Étape suivante : 2 · Réduction.": "Next step: 2 · Reduction.",
        "Étape suivante : 3 · Clustering.": "Next step: 3 · Clustering.",
        "Refait seulement les étapes dont les réglages ont changé": "Redoes only the steps whose settings changed",
        "Mesures de chaque pas sur les voies choisies (le plus long). "
        "À refaire seulement si les rôles, la fenêtre, le pas ou le préréglage changent.":
            "Measures of each step on the chosen channels (the longest part). "
            "Needed again only if the roles, window, step or preset change.",
        "ACP ou UMAP sur les mesures déjà calculées (poids, contexte, activité soutenue) ; "
        "affiche le nuage avant clustering":
            "PCA or UMAP on the measures already computed (weights, context, sustained activity); "
            "shows the cloud before clustering",
        "Clusters (nombre fixé ou BIC), hypnodensité, lissage HMM, sur la réduction déjà calculée":
            "Clusters (fixed number or BIC), hypnodensity, HMM smoothing, on the reduction already computed",
        "Avant clustering : choisir un hypnogramme ou une variable dans « Couleurs »":
            "Before clustering: choose a hypnogram or a variable in “Colors”",
        "Spectre EEG": "EEG spectrum", "par": "by", "États (regroupés)": "States (merged)",
        "Spectre EEG moyen, ou distribution d'une mesure (violon, boîte, tous les points) par groupe":
            "Mean EEG spectrum, or distribution of a measure (violin, box, all points) per group",
        "Groupes : clusters, états après regroupement, ou états d'un hypnogramme existant":
            "Groups: clusters, states after merging, or states of an existing hypnogram",
        "Variable": "Variable", "5e – 95e centile": "5th – 95th percentile",
        "EEG : puissance (log)": "EEG: power (log)", "EEG : SEF90 (Hz)": "EEG: SEF90 (Hz)",
        "EEG : pente 1/f": "EEG: 1/f slope", "EEG : entropie spectrale": "EEG: spectral entropy",
    }}

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Scorage non supervisé…", self.run, needs="recording")
        self._dlg = None

    def run(self, app):
        try:
            import sklearn  # noqa: F401
        except ImportError:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(app.window, tr("Scorage non supervisé"),
                                tr("Le module scikit-learn est nécessaire (environnement à mettre à jour)."))
            return
        from .dialog import UnsupervisedDialog
        if self._dlg is None or self._dlg.ctx.rec is not app.rec:      # même enregistrement : résultat gardé
            self._dlg = UnsupervisedDialog(app, app.window)
        self._dlg.show()
        self._dlg.raise_()
