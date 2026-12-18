"""Lot T5, redressement de la lecture : le calcul et le vrai shader.

« Quand on fait play pause, ça zoome et dézoome » (17/12/2026, vraies vidéos
de Madagascar) : en lecture la vidéo brute était posée sur le cadre de
l'image d'arrêt redressée ; avec la distorsion des caméras du terrain, un
même point bougeait de 5 à 8 % de la largeur de la vue. La lecture est
maintenant redressée par la carte graphique avec le calcul de l'image
d'arrêt. Ces tests vérifient ce calcul contre les cartes d'OpenCV, puis le
shader livré, rendu par la carte graphique, contre `cv2.remap`.

Le moteur (`aquameasure`) et les modules QML ne se chargent pas dans le même
processus de test : les contrôles d'écran sont dans `test_lot_t5`.

Lancement : python -m unittest tests.test_lot_t5_redressement
(depuis interface, dépôt dans PYTHONPATH).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[2] / "src" / "interface"
for candidate in (APP_ROOT, APP_ROOT.parent):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

# PySide6 d'abord (par le service), puis le moteur : l'ordre inverse échoue.
from src.backend import measure_service as ms  # noqa: E402
import aquameasure as am  # noqa: E402

SHADER = APP_ROOT / "qml" / "components" / "shaders" / "rectify.frag.qsb"
SHADER_SOURCE = SHADER.with_suffix("")

# Tolérance du cadrage lecture / pause demandée par le commanditaire.
MAX_SHIFT_RATIO = 0.01


def _terrain_rig(scale: float = 1.0):
    """Caméras du type du terrain (4/3, grand angle), tous coefficients actifs."""
    mtx1 = np.array([[1747.5, 0, 964.7], [0, 1747.5, 733.4], [0, 0, 1]]) * scale
    mtx2 = np.array([[1752.1, 0, 951.2], [0, 1752.1, 716.9], [0, 0, 1]]) * scale
    mtx1[2, 2] = mtx2[2, 2] = 1.0
    dist1 = np.array([-0.2025, 0.1165, 0.0011, -0.0007, 0.021])
    dist2 = np.array([-0.2101, 0.1302, -0.0006, 0.0009, 0.015])
    R, _ = cv2.Rodrigues(np.array([0.012, 0.171, -0.006]))
    T = np.array([[-602.6], [4.1], [38.9]])
    return mtx1, dist1, mtx2, dist2, R, T


def _display_cache(rig, size):
    return am._ensure_stereo_display_cache(*rig, size, {})


# ── 1. Le calcul de la lecture redressée est celui de l'image d'arrêt ──────
class PlaybackWarpTest(unittest.TestCase):
    SIZE = (1920, 1440)

    @classmethod
    def setUpClass(cls):
        cls.rig = _terrain_rig()
        cls.cache = _display_cache(cls.rig, cls.SIZE)

    def _warp(self, side: int):
        mtx, dist = self.rig[2 * side], self.rig[2 * side + 1]
        return ms.playback_warp(mtx, dist, self.cache[f"R{side + 1}"],
                                self.cache[f"disp_P{side + 1}"], self.SIZE)

    def test_meme_pixel_brut_que_les_cartes_de_l_image_d_arret(self):
        w, h = self.SIZE
        ys, xs = np.mgrid[0:h:16, 0:w:16]
        for side in (0, 1):
            warp = self._warp(side)
            self.assertEqual(len(warp), ms.WARP_LENGTH)
            rx, ry = ms.warp_raw_pixel(warp, xs, ys)
            mx = self.cache[f"disp_map{side + 1}x"][ys, xs]
            my = self.cache[f"disp_map{side + 1}y"][ys, xs]
            err = float(np.hypot(rx - mx, ry - my).max())
            # Bien en dessous du pour cent demandé : un vingtième de pixel.
            self.assertLess(err, 0.05, f"côté {side} : {err:.4f} px")
            self.assertLess(err / w, MAX_SHIFT_RATIO)

    def test_avant_la_correction_l_ecart_depassait_un_pour_cent(self):
        """Le défaut mesuré : la vidéo brute posée sur le cadre de la vue."""
        w, h = self.SIZE
        frames = ms.display_frame_rects(self.cache, self.SIZE)
        ys, xs = np.mgrid[0:h:16, 0:w:16]
        ax, ay, bx, by = self.cache["disp_affine1"]
        mx = self.cache["disp_map1x"][ys, xs]
        my = self.cache["disp_map1y"][ys, xs]
        seen = (mx >= 0) & (mx <= w - 1) & (my >= 0) & (my <= h - 1)
        fx, fy, fw, fh = frames[0]
        pause = np.stack([(xs - bx) / ax, (ys - by) / ay])
        play = np.stack([fx + mx * fw / w, fy + my * fh / h])
        shift = np.hypot(*(play - pause))[seen] / fw
        self.assertGreater(float(np.median(shift)), 3 * MAX_SHIFT_RATIO)

    def test_modele_de_distorsion_hors_du_calcul_garde_l_ancienne_lecture(self):
        mtx, dist = self.rig[0], np.zeros(14)
        dist[:5] = self.rig[1]
        dist[9] = 0.001  # prisme mince : le calcul ne le porte pas
        self.assertIsNone(ms.playback_warp(
            mtx, dist, self.cache["R1"], self.cache["disp_P1"], self.SIZE))
        dist[9] = 0.0
        self.assertIsNotNone(ms.playback_warp(
            mtx, dist, self.cache["R1"], self.cache["disp_P1"], self.SIZE))

    def test_le_shader_compile_est_celui_de_sa_source(self):
        """Le .qsb livré se recompile à l'identique depuis rectify.frag."""
        import PySide6

        qsb = Path(PySide6.__file__).parent / "qsb.exe"
        if not qsb.is_file():
            qsb = Path(PySide6.__file__).parent / "qsb"
        self.assertTrue(qsb.is_file(), "outil qsb de PySide6 introuvable")
        with tempfile.TemporaryDirectory(prefix="lot_t5_qsb_") as tmp:
            out = Path(tmp) / "rectify.frag.qsb"
            subprocess.run([str(qsb), "--qt6", "-o", str(out), str(SHADER_SOURCE)],
                           check=True, capture_output=True)
            self.assertEqual(out.read_bytes(), SHADER.read_bytes())


# ── 1 bis. Le vrai shader, rendu par la carte graphique ────────────────────
_RENDER_SCRIPT = r"""
import json, os, sys
os.environ.pop("QT_QPA_PLATFORM", None)
os.environ.pop("QT_QUICK_BACKEND", None)
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 - type rendu par create()
from PySide6.QtTest import QTest
spec = json.load(open(sys.argv[1], encoding="utf-8"))
app = QGuiApplication([])
engine = QQmlEngine()
w = spec["warp"]
vec = lambda a, b, c, d: "Qt.vector4d(%r, %r, %r, %r)" % (a, b, c, d)
qml = '''
import QtQuick
import QtQuick.Window
Window { width: %d; height: %d; color: "black"; flags: Qt.FramelessWindowHint
    Image { id: raw; source: "%s"; visible: false; smooth: true; cache: false }
    ShaderEffect {
        anchors.fill: parent
        property var source: raw
        property point frameSize: Qt.point(%r, %r)
        property vector4d intrinsics: %s
        property vector4d distA: %s
        property vector4d distB: %s
        property vector4d row0: %s
        property vector4d row1: %s
        property vector4d row2: %s
        property vector4d colR: %s
        property vector4d colG: %s
        property vector4d colB: %s
        fragmentShader: "%s"
    }
}''' % (spec["w"], spec["h"], QUrl.fromLocalFile(spec["raw"]).toString(), w[0], w[1],
        vec(*w[2:6]), vec(*w[6:10]), vec(*w[10:14]), vec(*w[14:17], 0.0),
        vec(*w[17:20], 0.0), vec(*w[20:23], 0.0), vec(*w[23:26], 0.0), vec(*w[26:29], 0.0),
        vec(*w[29:32], 0.0), QUrl.fromLocalFile(spec["shader"]).toString())
component = QQmlComponent(engine)
component.setData(qml.encode("utf-8"), QUrl("inline:rectify.qml"))
for _ in range(500):
    if not component.isLoading():
        break
    QTest.qWait(10)
window = component.create()
if window is None:
    print(component.status(), component.errorString()); sys.exit(3)
window.show()
QTest.qWait(600)
api = int(window.rendererInterface().graphicsApi().value)
shot = window.grabWindow()
shot.save(spec["out"])
print(json.dumps({"api": api, "w": shot.width(), "h": shot.height()}))
"""


def _blob_centres(image: np.ndarray) -> np.ndarray:
    """Centres des pastilles claires d'une image, triés (ligne puis colonne)."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY)
    count, _, stats, centres = cv2.connectedComponentsWithStats(mask)
    keep = [centres[i] for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= 12]
    return np.array(sorted(keep, key=lambda c: (round(c[1] / 12), c[0])))


class PlaybackShaderRenderTest(unittest.TestCase):
    """Lecture (shader réel, carte graphique) et pause (cv2.remap) : même
    cadrage. C'est l'invariant « aucun saut visible » sur l'écran lui-même."""

    SIZE = (640, 480)
    SOFTWARE_API = 1  # QSGRendererInterface.Software

    def _render(self, tmp: Path, warp, raw: np.ndarray) -> np.ndarray:
        raw_path = tmp / "brut.png"
        cv2.imwrite(str(raw_path), raw)
        spec = {"w": self.SIZE[0], "h": self.SIZE[1], "raw": str(raw_path),
                "shader": str(SHADER), "warp": list(warp), "out": str(tmp / "lecture.png")}
        (tmp / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        (tmp / "rendu.py").write_text(_RENDER_SCRIPT, encoding="utf-8")
        env = dict(os.environ)
        env.pop("QT_QPA_PLATFORM", None)
        env.pop("QT_QUICK_BACKEND", None)
        done = subprocess.run([sys.executable, str(tmp / "rendu.py"), str(tmp / "spec.json")],
                              capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        info = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertNotEqual(info["api"], self.SOFTWARE_API, "rendu logiciel : le shader ne tourne pas")
        shot = cv2.imread(spec["out"])
        self.assertIsNotNone(shot)
        return cv2.resize(shot, self.SIZE, interpolation=cv2.INTER_AREA)

    def test_lecture_redressee_et_image_d_arret_ont_le_meme_cadrage(self):
        w, h = self.SIZE
        rig = _terrain_rig(scale=w / 1920.0)
        cache = _display_cache(rig, self.SIZE)
        warp = ms.playback_warp(rig[0], rig[1], cache["R1"], cache["disp_P1"], self.SIZE)
        raw = np.full((h, w, 3), (70, 45, 20), np.uint8)
        for cy in range(40, h - 20, 50):
            for cx in range(40, w - 20, 50):
                cv2.circle(raw, (cx, cy), 5, (255, 255, 255), -1, cv2.LINE_AA)
        pause = cv2.remap(raw, cache["disp_map1x"], cache["disp_map1y"], cv2.INTER_LINEAR)
        with tempfile.TemporaryDirectory(prefix="lot_t5_rendu_") as tmp:
            play = self._render(Path(tmp), warp, raw)
            a, b = _blob_centres(pause), _blob_centres(play)
            self.assertGreater(len(a), 60, "pastilles de l'image d'arrêt")
            self.assertEqual(len(a), len(b), "mêmes pastilles en lecture et en pause")
            shift = np.hypot(*(a - b).T)
            self.assertLess(float(shift.max()) / w, MAX_SHIFT_RATIO,
                            f"décalage maximal {shift.max():.2f} px sur {w}")
            # Bien mieux que le pour cent : moins d'un pixel.
            self.assertLess(float(shift.max()), 1.0)

            # Teinte : avec la matrice des couleurs, la lecture rend le RVB
            # que l'image d'arrêt montre pour la même vidéo.
            color = np.array(ms.playback_color(1440)).reshape(3, 3)
            self.assertFalse(np.allclose(color, np.eye(3)), "haute définition : couleurs reprises")
            np.testing.assert_allclose(color.sum(axis=1), 1.0, atol=1e-9, err_msg="le gris reste gris")
            self.assertEqual(ms.playback_color(480), ms.IDENTITY_COLOR)
            flat = np.full((h, w, 3), (144, 146, 32), np.uint8)  # BGR : l'eau de la prise
            tinted = self._render(Path(tmp), ms.playback_warp(
                rig[0], rig[1], cache["R1"], cache["disp_P1"], self.SIZE,
                tuple(color.ravel())), flat)
            seen = tinted[h // 2 - 20:h // 2 + 20, w // 2 - 20:w // 2 + 20].reshape(-1, 3).mean(axis=0)[::-1]
            wanted = color @ np.array([32.0, 146.0, 144.0])
            self.assertLess(float(np.abs(seen - wanted).max()), 2.0, f"{seen} contre {wanted}")
            self.assertGreater(float(np.abs(wanted - [32.0, 146.0, 144.0]).max()), 4.0)

            # L'ancienne lecture (vidéo brute posée sur le cadre) échoue à ce
            # même contrôle : il garde bien ce qu'il dit garder.
            fx, fy, fw, fh = ms.display_frame_rects(cache, self.SIZE)[0]
            ax, ay, bx, by = cache["disp_affine1"]
            posed = cv2.warpAffine(raw, np.array(
                [[ax * fw / w, 0, ax * fx + bx], [0, ay * fh / h, ay * fy + by]]), self.SIZE)
            old = _blob_centres(posed)
            far = [float(np.hypot(*(old - p).T).min()) for p in a]
            self.assertGreater(float(np.median(far)) / w, MAX_SHIFT_RATIO)


if __name__ == "__main__":
    unittest.main()
