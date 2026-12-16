"""Traductions anglaises des libellés du plugin Orientation 3D (libellés écrits en français)."""

EN = {
    "Orientation 3D": "3D orientation",
    "Orientation 3D (IMU)": "3D orientation (IMU)",
    "Orientation 3D (IMU)…": "3D orientation (IMU)…",
    "1. Capteurs et axes": "1. Sensors and axes",
    "Position de référence du logger (montage) : Outils ▸ Calibration IMU, cadre 4 ; elle est déjà dans les "
    "voies « … cal ». Ici, on ne tourne que le modèle 3D (clic droit ▸ Orienter).":
        "Reference position of the logger (mounting): Tools ▸ IMU calibration, box 4; it is already in the "
        "“… cal” channels. Here, only the 3D model is turned (right-click ▸ Orient).",
    "Position de référence : Outils ▸ Calibration IMU": "Reference position: Tools ▸ IMU calibration",
    "2. Voies d'angles (avec les autres voies)": "2. Angle channels (with the other channels)",
    "Accéléromètre": "Accelerometer",
    "Magnétomètre (cap)": "Magnetometer (heading)",
    "Signe de l'axe (− : axe inversé)": "Axis sign (−: reversed axis)",
    "Voies calibrées (« … cal ») proposées d'abord. Changez l'ordre ou le signe si les axes du capteur ont été "
    "recâblés. Sans magnétomètre, pas de nord : le gyroscope donne seulement un lacet relatif.":
        "Calibrated channels (“… cal”) are proposed first. Change the order or the sign if the sensor axes were "
        "rewired. Without a magnetometer there is no north: the gyroscope only gives a relative yaw.",
    "Signes": "Signs",
    "Biologging : pitch + = nez (X) vers le haut, roll + = côté droit vers le bas":
        "Biologging: pitch + = nose (X) up, roll + = right side down",
    "SnooPy : pitch + = X vers le bas (comme clic droit ▸ Angles / activité)":
        "SnooPy: pitch + = X down (as right-click ▸ Angles / activity)",
    "Seul le signe du pitch change ; cap, inclinaison et élévations sont les mêmes. Repère du logger : X vers "
    "l'avant, Z vers le haut (accélération + 1 g à plat).":
        "Only the sign of pitch changes; heading, tilt and elevations are the same. Logger frame: X forward, "
        "Z up (acceleration + 1 g when flat).",
    "Angles d'Euler (Z-Y-X)": "Euler angles (Z-Y-X)",
    "Inclinaison": "Tilt",
    "Élévation des axes": "Axis elevation",
    "Quaternion / rotation": "Quaternion / rotation",
    "Rotation autour de l'axe X (avant), de −180 à 180°": "Rotation about the X (forward) axis, −180 to 180°",
    "Angle entre l'axe Z et la verticale (0 = à plat, 180 = à l'envers) : un seul angle, sans le problème des "
    "angles d'Euler vers ±90°":
        "Angle between the Z axis and the vertical (0 = flat, 180 = upside down): a single angle, without the "
        "Euler-angle problem near ±90°",
    "Vers où le logger penche : direction, dans son plan XY, du côté le plus bas (0° = +X vers le bas, 90° = +Y "
    "vers le bas)":
        "Where the logger leans: direction, in its XY plane, of the lowest side (0° = +X down, 90° = +Y down)",
    "Angle de l'axe avec l'horizontale (+ = vers le haut), de −90 à 90°":
        "Angle of the axis with the horizontal (+ = upwards), −90 to 90°",
    "Orientation complète du logger (corps -> monde Est, Nord, Haut), sans unité ; pour l'export vers d'autres "
    "logiciels":
        "Full orientation of the logger (body -> world East, North, Up), unitless; for export to other software",
    "Angle de la rotation depuis la position de référence (0–180°)":
        "Angle of the rotation from the reference position (0–180°)",
    "Magnétomètre (nord magnétique) ou gyroscope (lacet relatif) nécessaire":
        "Needs a magnetometer (magnetic north) or a gyroscope (relative yaw)",
    "Référence « tout à zéro » nécessaire": "Needs an “all to zero” reference",
    "Accéléromètre seul : roll, pitch, inclinaison et élévations ; pas de cap (il faut un magnétomètre pour le "
    "nord, ou un gyroscope pour un lacet relatif).":
        "Accelerometer only: roll, pitch, tilt and elevations; no heading (a magnetometer is needed for north, "
        "or a gyroscope for a relative yaw).",
    "Cap depuis le nord magnétique (magnétomètre).": "Heading from magnetic north (magnetometer).",
    "Cap magnétique compté depuis celui de la référence (−180…180°).":
        "Magnetic heading counted from that of the reference (−180…180°).",
    "Sans magnétomètre : lacet relatif du gyroscope (pas de nord ; dérive lentement), disponible quand la fusion "
    "est calculée.":
        "Without a magnetometer: relative yaw from the gyroscope (no north; drifts slowly), available once the "
        "fusion is computed.",
    "Sans magnétomètre : lacet du gyroscope compté depuis la référence (dérive lentement), disponible quand la "
    "fusion est calculée.":
        "Without a magnetometer: gyroscope yaw counted from the reference (drifts slowly), available once the "
        "fusion is computed.",
    "Mise à plat (le cap réel est gardé)": "Level (the true heading is kept)",
    "Tout à zéro (le cap de la référence devient 0)": "All to zero (the reference heading becomes 0)",
    "Définir la position au curseur comme référence": "Set the position at the cursor as reference",
    "Retirer la référence": "Remove the reference",
    "Placez le curseur sur un moment où le logger est dans la position voulue (animal immobile, à plat…). Les "
    "orientations et les angles sont ensuite calculés par rapport à elle.":
        "Put the cursor on a moment when the logger is in the wanted position (animal still, flat…). "
        "Orientations and angles are then computed relative to it.",
    "Angle entre l'axe Z et la verticale : un seul angle, sans le problème des angles d'Euler vers ±90°":
        "Angle between the Z axis and the vertical: a single angle, without the Euler-angle problem near ±90°",
    "Cap de l'axe X depuis le nord magnétique (magnétomètre requis)":
        "Heading of the X axis from magnetic north (magnetometer needed)",
    "Choisissez trois voies différentes pour l'accéléromètre.": "Choose three different channels for the accelerometer.",
    "Choisissez trois voies différentes pour le magnétomètre (ou décochez-le).":
        "Choose three different channels for the magnetometer (or uncheck it).",
    "Pas de données de l'accéléromètre à cet instant.": "No accelerometer data at this time.",
    "Pas de données à cet instant.": "No data at this time.",
    "Accéléromètre introuvable : clic droit ▸ Réglages…": "Accelerometer not found: right-click ▸ Settings…",
    "Aucun enregistrement.": "No recording.",
    "Aucune (axes du capteur)": "None (sensor axes)",
    "Référence": "Reference",
    "mise à plat": "level",
    "tout à zéro": "all to zero",
    "Réglages…": "Settings…",
    "Vue initiale": "Initial view",
    "Vue 3D indisponible (OpenGL)": "3D view unavailable (OpenGL)",
    "Modèle 3D": "3D model",
    "Modèles 3D": "3D models",
    "Modèle 3D illisible": "Unreadable 3D model",
    "Importer un modèle (STL, OBJ)…": "Import a model (STL, OBJ)…",
    "Importer un modèle 3D": "Import a 3D model",
    "Tourner autour de": "Rotate about",
    "Boîtier par défaut": "Default box",
    "Crâne de rat": "Rat skull",
    "Modèle affiché": "Displayed model",
    "Retirer le modèle (revenir au boîtier)": "Remove the model (back to the box)",
    "Orientation du modèle": "Model orientation",
    "Apparence": "Appearance",
    "Tête humaine": "Human head",
    "faces": "faces",
    "tournez-le (clic droit ▸ Modèle 3D) pour l'aligner sur les axes du logger":
        "rotate it (right-click ▸ 3D model) to align it with the logger axes",
    "aligné sur ses axes ; ajustez-le (clic droit ▸ Modèle 3D ▸ Orienter…)":
        "aligned on its axes; adjust it (right-click ▸ 3D model ▸ Orient…)",
    "Orienter…": "Orient…",
    "Aligner sur ses axes (le plus long vers l'avant, le plus court vers le haut)":
        "Align on its axes (longest forward, shortest up)",
    "Orientation du fichier": "Orientation of the file",
    "Couleur…": "Colour…",
    "Couleur du modèle 3D": "3D model colour",
    "Orienter le modèle 3D": "Orient the 3D model",
    "Axes du logger : X rouge (avant), Y vert, Z bleu (haut). Rotations ajoutées à l'orientation actuelle.":
        "Logger axes: X red (forward), Y green, Z blue (up). Rotations are added to the current orientation.",
    "Autour de": "About",
    "Gyroscope (fusion)": "Gyroscope (fusion)",
    "Fusion accéléromètre + gyroscope (+ magnétomètre) : orientation juste pendant les mouvements ; "
    "calculée une fois sur tout l'enregistrement, en tâche de fond":
        "Accelerometer + gyroscope (+ magnetometer) fusion: correct orientation during movements; "
        "computed once over the whole recording, in the background",
    "Confiance gyroscope ↔ accéléromètre : « Lisse » ignore mieux les secousses, « Réactif » corrige "
    "plus vite la dérive du gyroscope":
        "Gyroscope ↔ accelerometer trust: “Smooth” better ignores jolts, “Responsive” corrects "
        "gyroscope drift faster",
    "Réactif (suit l'accéléromètre)": "Responsive (follows the accelerometer)",
    "Équilibré": "Balanced",
    "Lisse (suit le gyroscope)": "Smooth (follows the gyroscope)",
    "Filtre": "Filter",
    "Choisissez trois voies différentes pour le gyroscope (ou décochez-le).":
        "Choose three different channels for the gyroscope (or uncheck it).",
    "fusion avec le gyroscope": "fusion with the gyroscope",
    "fusion en cours": "fusion in progress",
    "accéléromètre": "accelerometer",
    "magnétomètre": "magnetometer",
    "Fusion impossible": "Fusion failed",
    "Orientation calculée avec le gyroscope : voies d'angles mises à jour":
        "Orientation computed with the gyroscope: angle channels updated",
}
