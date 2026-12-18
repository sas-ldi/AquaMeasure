"""Image déposée comme pictogramme d'un type d'événement.

L'image choisie (PNG, JPEG, SVG…) est copiée dans le dossier de données,
réduite et découpée en rond : la pastille d'un type a la même forme partout,
qu'elle porte un pictogramme intégré ou une image.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter, QPainterPath


def import_icon_image(source: str | Path, dest_dir: str | Path, size: int) -> str:
    """Copie réduite (carré de `size` px, découpe ronde) ; retourne le nom du
    fichier créé dans `dest_dir`. ValueError si l'image est illisible."""
    reader = QImageReader(str(source))
    reader.setAutoTransform(True)
    native = reader.size()
    if native.isValid() and not native.isEmpty():
        # Lue directement à la taille utile : un SVG reste net, une photo de
        # plusieurs mégapixels ne monte pas en mémoire.
        reader.setScaledSize(native.scaled(QSize(size, size), Qt.KeepAspectRatioByExpanding))
    image = reader.read()
    if image.isNull():
        raise ValueError("Image illisible : choisissez un fichier PNG, JPEG ou SVG.")
    image = image.scaled(QSize(size, size), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)

    out = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    disc = QPainterPath()
    disc.addEllipse(QRectF(0, 0, size, size))
    painter.setClipPath(disc)
    painter.drawImage((size - image.width()) // 2, (size - image.height()) // 2, image)
    painter.end()

    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex[:12]}.png"
    if not out.save(str(dest / name), "PNG"):
        raise ValueError("L'image n'a pas pu être copiée dans le dossier de données.")
    return name
