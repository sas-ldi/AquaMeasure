"""La mire ChArUco se voit-elle dans une vidéo ? Indice pour la fenêtre Importer.

Troisième juge (30/11/2026) : dans une session sans mire, la fenêtre propose
comme mire la paire au format différent des autres. Avec deux paires à deux
formats, chacune diffère de l'autre : la règle ne peut pas trancher. Ce qui
distingue vraiment la vidéo de la mire, c'est la mire elle-même : on lit
quelques images réparties sur la vidéo, réduites, et on y cherche les
marqueurs ArUco de la mire (dictionnaire de la mire de l'application).

Lecture hors du fil de l'interface (appelant), quelques secondes au plus par
vidéo ; le résultat est mis en cache par chemin, taille et date du fichier.
"""

from __future__ import annotations

import os
import threading

# Images lues par vidéo, réparties de 2 % à 98 % de sa durée : la mire n'est
# filmée que quelques dizaines de secondes, souvent au début ou à la fin.
SAMPLE_COUNT = 16
# Largeur de lecture : assez pour des marqueurs de 29 mm à 1-2 m de la caméra.
SAMPLE_WIDTH = 960
# Marqueurs vus sur une même image pour dire « la mire est là » : une mire
# de 5 × 7 cases en porte 17 ; quelques-uns suffisent, un seul serait du bruit.
MIN_MARKERS = 4
# Dictionnaire par défaut des mires de l'application (5X5_100).
DEFAULT_DICT = "DICT_5X5_100"

_cache: dict[tuple, int] = {}
_lock = threading.Lock()


def _key(path: str) -> tuple | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (os.path.normcase(os.path.abspath(path)), st.st_size, int(st.st_mtime))


def cached(path: str) -> int | None:
    """Résultat déjà connu pour ce fichier, sinon None."""
    key = _key(path)
    if key is None:
        return None
    with _lock:
        return _cache.get(key)


def board_samples(path: str, dict_name: str = DEFAULT_DICT) -> int:
    """Nombre d'images échantillonnées où la mire se voit (0 : jamais).

    Toutes les images sont lues : sur les vidéos du 09/07/2026, la vidéo
    gauche d'une prise montre la mire sur une image (7 marqueurs), la droite
    jamais, alors que les deux vidéos de la mire la montrent sur 3 et 4
    images. La fenêtre compare donc les deux caméras d'une paire.
    """
    key = _key(path)
    if key is None:
        return 0
    with _lock:
        if key in _cache:
            return _cache[key]
    import cv2

    aruco = cv2.aruco
    dictionary = aruco.getPredefinedDictionary(getattr(aruco, dict_name, aruco.DICT_5X5_100))
    detector = aruco.ArucoDetector(dictionary, aruco.DetectorParameters())
    cap = cv2.VideoCapture(path)
    found = 0
    try:
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if count > 0:
            for i in range(SAMPLE_COUNT):
                frame_no = int(count * (0.02 + 0.96 * i / max(1, SAMPLE_COUNT - 1)))
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue
                h, w = frame.shape[:2]
                if w > SAMPLE_WIDTH:
                    frame = cv2.resize(frame, (SAMPLE_WIDTH, int(h * SAMPLE_WIDTH / w)),
                                       interpolation=cv2.INTER_AREA)
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                _corners, ids, _rejected = detector.detectMarkers(gray)
                if ids is not None and len(ids) >= MIN_MARKERS:
                    found += 1
    finally:
        cap.release()
    with _lock:
        _cache[key] = found
    return found
