"""Plugin CSV signals: imports the columns of a time-stamped CSV / text file as a NEW
acquisition group of the open .exp, or creates a NEW .exp from it (no recording needed).

Levels: Menu.FILE_IMPORT (create) and Menu.FILE_ADD (add) of File ▸ Import signals.
  reader.py : inspection (header, delimiter, time column, rate) and block conversion to .bin
              (no GUI, tested alone)
  dialog.py : import window
The CSV is never modified; it is converted once to float32 .bin in Signals/ of the .exp.
"""
from ...plugin import Menu, Plugin


class CsvSignalsPlugin(Plugin):
    id = "csvsignals"
    name = "CSV signals import"
    version = "1.1"
    author = "SnooPy"
    description = ("Importe les colonnes d'un fichier CSV / texte horodaté comme nouveau groupe d'acquisition "
                   "de l'enregistrement ouvert, ou crée un nouvel enregistrement .exp (en-tête, séparateur, colonne de temps et voies au choix).")
    translations = {"en": {
        "Fichier CSV horodaté (nouveau groupe)…": "Time-stamped CSV file (new group)…",
        "Importer un fichier CSV (nouveau groupe)": "Import a CSV file (new group)",
        "Fichier CSV → nouvel enregistrement (.exp)…": "CSV file → new recording (.exp)…",
        "Créer un enregistrement (.exp) à partir d'un CSV": "Create a recording (.exp) from a CSV",
        "Enregistrement à créer (.exp)": "Recording to create (.exp)",
        "Parcourir…": "Browse…",
        "Créer": "Create",
        "Heure locale de ce poste": "Local time of this computer",
        "Ce fichier .exp existe déjà : choisissez un autre nom (il n'est jamais remplacé).":
            "This .exp file already exists: choose another name (it is never replaced).",
        "Choisissez un fichier .exp dans un dossier existant.": "Choose a .exp file in an existing folder.",
        "Virgule ( , )": "Comma ( , )",
        "Point-virgule ( ; )": "Semicolon ( ; )",
        "Tabulation": "Tab",
        "Espace": "Space",
        "Point ( 1.5 )": "Point ( 1.5 )",
        "Virgule ( 1,5 )": "Comma ( 1,5 )",
        "Date et heure (texte)": "Date and time (text)",
        "Secondes depuis un début": "Seconds from a start",
        "Heure seule, sans date (texte)": "Time of day, no date (text)",
        "Format de l'heure": "Time format",
        "Comment l'heure est écrite : yyyy année, MM mois, dd jour, HH heure, mm minute, ss seconde, zzz décimales "
        "de seconde, AP pour AM / PM. Ex. : dd.MM.yyyy HH:mm:ss":
            "How the time is written: yyyy year, MM month, dd day, HH hour, mm minute, ss second, zzz decimals of the "
            "second, AP for AM / PM. E.g. dd.MM.yyyy HH:mm:ss",
        "Date (première ligne)": "Date (first line)",
        "Date de la première ligne ; le passage de minuit est reconnu":
            "Date of the first line; midnight crossings are recognised",
        "d'après le nom du fichier": "from the file name",
        "pas de date dans le nom du fichier : à vérifier": "no date in the file name: to check",
        "Valeur des cases vides": "Value of the empty cells",
        "aucune donnée (NaN)": "no data (NaN)",
        "Valeur écrite à la place des cases vides ou non numériques (« - », « NA »…) des voies importées ; laisser "
        "vide : pas de donnée à ces instants":
            "Value written in place of the empty or non-numeric cells (“-”, “NA”…) of the imported channels; leave "
            "empty: no data at these times",
        "La valeur des cases vides doit être un nombre.": "The value of the empty cells must be a number.",
        "format de l'heure incomplet : il faut au moins HH, et la date entière ou pas de date":
            "incomplete time format: at least HH is needed, and the whole date or no date",
        "le format de l'heure ne correspond pas à « Temps » (avec ou sans date)":
            "the time format does not match “Time” (with or without date)",
        "la colonne de temps ne contient pas d’heure lisible": "the time column holds no readable time",
        "aucun recouvrement avec l’enregistrement (vérifiez la date et le fuseau)":
            "no overlap with the recording (check the date and the time zone)",
        "Aucune (fréquence fixe)": "None (fixed rate)",
        "Comme l'enregistrement": "Same as the recording",
        "Lignes à sauter au début du fichier ; la dernière donne les noms des colonnes":
            "Lines to skip at the start of the file; the last one gives the column names",
        "Estimer": "Estimate",
        "Fréquence = 1 / pas médian des premiers horodatages": "Rate = 1 / median step of the first timestamps",
        "automatique": "automatic",
        "Un trou plus long dans les horodatages commence un nouveau fichier (automatique : 1 s ou 5 pas)":
            "A longer gap in the timestamps starts a new file (automatic: 1 s or 5 steps)",
        "Importer": "Import",
        "Colonne": "Column",
        "Nom de la voie": "Channel name",
        "Unité": "Unit",
        "Lignes d'en-tête": "Header lines",
        "Séparateur": "Delimiter",
        "Décimales": "Decimal mark",
        "Temps": "Time",
        "Colonne de temps": "Time column",
        "Début (t = 0)": "Start (t = 0)",
        "Fuseau des heures du fichier": "Time zone of the file's times",
        "Fréquence du groupe": "Group sampling rate",
        "Nouveau fichier après un trou de": "New file after a gap of",
        "Nom du groupe": "Group name",
        "Converti une fois en .bin (float32) dans Signals/, à côté du .exp ; le fichier CSV n'est pas modifié ni lié à "
        "l'enregistrement.":
            "Converted once to .bin (float32) in Signals/, next to the .exp; the CSV file is neither modified nor linked to "
            "the recording.",
        "Rééchantillonner sur une grille régulière (les heures d'origine ne sont pas gardées)":
            "Resample on a regular grid (the original times are not kept)",
        "Garder les instants d'origine : valeurs non modifiées + fichier de temps (s depuis le début), lus sur une "
        "grille régulière":
            "Keep the original instants: values unchanged + time file (s since the start), read on a regular grid",
        "Pas de colonne de temps : fréquence fixe, grille régulière.": "No time column: fixed rate, regular grid.",
        "Régularité des horodatages inconnue (colonne de temps illisible).":
            "Timestamp regularity unknown (unreadable time column).",
        "stable": "stable",
        "fréquence variable": "variable rate",
        "irrégulier": "irregular",
        "Horodatage": "Timestamps",
        "pas médian": "median step",
        "fin": "end",
        "irrégularité d’un pas à l’autre": "step-to-step jitter",
        "pas de": "steps from",
        "à": "to",
        "trou(s) vu(s) dans les blocs analysés": "gap(s) seen in the analysed blocks",
        "Conseil : rééchantillonner suffit (horloge régulière).": "Advice: resampling is enough (regular clock).",
        "Paquets horodatés : seuls les débuts de paquets sont fiables (échantillons répartis régulièrement entre "
        "eux ; les faux trous disparaissent)":
            "Timestamped packets: only the packet starts are reliable (samples spread evenly between them; the "
            "false gaps disappear)",
        "Enregistreur qui écrit des paquets d'échantillons datés au début du paquet (souvent à la seconde), avec un "
        "pas écrit faux à l'intérieur : les paquets semblent plus courts que l'intervalle entre eux":
            "Logger writing packets of samples stamped at the packet start (often to the second), with a wrong step "
            "written inside: the packets look shorter than the interval between them",
        "Débuts arrondis à la seconde inférieure": "Starts rounded down to the second",
        "Débuts arrondis à la seconde la plus proche": "Starts rounded to the nearest second",
        "Débuts de paquets à la seconde ronde : un arrondi inférieur décale tout de 0,5 s en moyenne (corrigé). "
        "Incertain : vérifier avec la synchronisation":
            "Packet starts on whole seconds: rounding down shifts everything by 0.5 s on average (corrected). "
            "Uncertain: check with the synchronisation",
        "paquets horodatés": "timestamped packets",
        "Paquets horodatés : fréquence réelle calculée à l'import d'après tous les débuts de paquets":
            "Timestamped packets: real rate computed at import from all the packet starts",
        "échantillons datés au début de chaque paquet": "samples stamped at the start of each packet",
        "un paquet toutes les": "one packet every",
        "pas écrit dans le paquet": "step written in the packet",
        "fréquence réelle": "real rate",
        "les trous entre paquets sont des artefacts de datation": "the gaps between packets are dating artefacts",
        "Conseil : « Paquets horodatés » (coché), fréquence réelle, rééchantillonner.":
            "Advice: “Timestamped packets” (ticked), real rate, resample.",
        "paquets": "packets",
        "vrai(s) trou(s)": "real gap(s)",
        "Conseil : garder les instants d'origine (fichier de temps).":
            "Advice: keep the original instants (time file).",
        "Voies à importer": "Channels to import",
        "Données du fichier": "File data",
        "aucun recouvrement avec l’enregistrement (vérifiez le fuseau)":
            "no overlap with the recording (check the time zone)",
        "recouvre l’enregistrement": "overlaps the recording",
        "la colonne de temps ne contient pas de date-heure lisible": "the time column holds no readable date-time",
        "Choisissez au moins une voie à importer.": "Choose at least one channel to import.",
        "Nom de groupe vide ou déjà pris.": "Group name empty or already used.",
        "La colonne de temps ne contient pas de date-heure lisible.": "The time column holds no readable date-time.",
        "Conversion du fichier CSV…": "Converting the CSV file…",
        "Échec de la conversion": "Conversion failed",
        "Aucune donnée lue.": "No data read.",
        "voie(s)": "channel(s)",
        "fichier(s) .bin": ".bin file(s)",
        "lignes lues": "lines read",
        "lignes ignorées (heure illisible ou non croissante)": "lines skipped (unreadable or non-increasing time)",
        "Texte / CSV (*.csv *.txt *.tsv *.dat);;Tous (*.*)": "Text / CSV (*.csv *.txt *.tsv *.dat);;All (*.*)",
    }}

    def activate(self, app):
        app.add_action(Menu.FILE_ADD, "Fichier CSV horodaté (nouveau groupe)…", self.run, needs="recording")
        app.add_action(Menu.FILE_IMPORT, "Fichier CSV → nouvel enregistrement (.exp)…", self.create)

    def run(self, app):
        from .dialog import import_csv
        import_csv(app)

    def create(self, app):
        from .dialog import import_csv
        import_csv(app, new=True)
