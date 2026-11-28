"""
Card-specific widgets (icons, illustration) for Shoggoth using PySide6
"""
import logging
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QCheckBox,
    QSizePolicy, QToolTip, QToolButton
)
from PySide6.QtCore import Qt, Signal, QTimer, QPointF, QRectF, QSize
from PySide6.QtGui import (
    QIcon, QImage, QPixmap, QPainter, QPainterPath, QColor, QPen, QTransform
)

from shoggoth.renderer import _pdf_page_dims, _render_pdf_page
from shoggoth.ui.field_widgets import LabeledLineEdit
from shoggoth.files import overlay_dir
from shoggoth.i18n import tr

logger = logging.getLogger('shoggoth')


class _IconCounter(QToolButton):
    """Flat icon + count button: left-click adds one, right-click removes one.

    Handles the presses itself (no Qt "clicked"), so both buttons count and a
    fast second click - delivered as a double-click - isn't lost.
    """

    stepped = Signal(int)  # +1 / -1

    def __init__(self, icon_path, fallback_text, tooltip):
        super().__init__()
        self.setAutoRaise(True)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(16, 16))
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.PreventContextMenu)
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip(tooltip)
        if icon_path.exists():
            self.setIcon(QIcon(str(icon_path)))
        else:
            self.setToolButtonStyle(Qt.ToolButtonTextOnly)
            self._fallback_text = fallback_text
        font = self.font()
        font.setBold(True)
        self.setFont(font)
        # Fixed width sized for the widest count, so counting doesn't shift the row
        self.setText("\u22128")
        self.setFixedWidth(self.sizeHint().width())
        self.set_count(0)

    def set_count(self, count):
        text = str(count) if count >= 0 else f"\u2212{-count}"
        if self.toolButtonStyle() == Qt.ToolButtonTextOnly:
            text = f"{self._fallback_text} {text}"
        self.setText(text)

    def _step_for(self, event):
        if event.button() == Qt.LeftButton:
            return 1
        if event.button() == Qt.RightButton:
            return -1
        return 0

    def mousePressEvent(self, event):
        step = self._step_for(event)
        if step:
            event.accept()
            self.stepped.emit(step)
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)


class IconsWidget(QWidget):
    """Widget for skill icons: an icon + count per icon type, left-click to add
    one, right-click to remove one (0-6).

    Each icon has a single signed count internally. Positive counts map to the
    positive letter (W, I, C, A, Q); negative counts map to the negative letter
    (V, H, B, Z, P). Clicking only steps within 0-6 (no negative entry yet — a
    possible future addition); a negative count loaded from existing data is
    shown as-is, can be raised back towards 0 with left-clicks, and is never
    lowered further.

    If a card's icons string contains both the positive AND negative letter for
    the same icon type (e.g. "WWVV"), that is an unsupported GUI state and the
    widget is disabled — the user should edit it via JSON directly.
    """

    # (positive_letter, negative_letter, display_name)
    ICONS = [
        ('W', 'V', 'Willpower'),
        ('I', 'H', 'Intellect'),
        ('C', 'B', 'Combat'),
        ('A', 'Z', 'Agility'),
        ('Q', 'P', 'Wild'),
    ]
    # Map negative letters back to their canonical (positive) key
    NEG_TO_POS = {'V': 'W', 'H': 'I', 'B': 'C', 'Z': 'A', 'P': 'Q'}
    MAX_COUNT = 8  # safety clamp while parsing a raw icons string
    UI_MAX = 6  # clicking steps within 0-6

    iconsChanged = Signal(str)

    def __init__(self):
        super().__init__()
        # Signed counts keyed by the positive letter (W, I, C, A, Q)
        self.counts = {pos: 0 for pos, neg, _ in self.ICONS}
        self.counters = {}
        self._updating = False

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._conflict_label = QLabel(tr("ICONS_CONFLICT_WARNING"))
        self._conflict_label.setStyleSheet("color: orange;")
        self._conflict_label.setWordWrap(True)
        self._conflict_label.setVisible(False)
        layout.addWidget(self._conflict_label)

        # Container for interactive counters (disabled as a unit when conflict)
        self._rows_widget = QWidget()
        rows_layout = QHBoxLayout()
        rows_layout.setContentsMargins(0, 0, 0, 0)
        rows_layout.setSpacing(2)

        for pos, _neg, name in self.ICONS:
            icon_path = overlay_dir / 'svg' / f"skill_icon_{pos}.svg"
            counter = _IconCounter(icon_path, pos, name)
            counter.stepped.connect(lambda step, k=pos: self._on_stepped(k, step))
            self.counters[pos] = counter
            rows_layout.addWidget(counter)

        rows_layout.addStretch()
        self._rows_widget.setLayout(rows_layout)
        layout.addWidget(self._rows_widget)
        self.setLayout(layout)

    def _on_stepped(self, key, step):
        if self._updating:
            return
        v = self.counts[key]
        if step > 0:
            new = min(v + 1, self.UI_MAX)
        else:
            new = v - 1 if v > 0 else v
        if new == v:
            return
        self.counts[key] = new
        self.counters[key].set_count(new)
        self.iconsChanged.emit(self.get_icons_string())

    def get_icons_string(self):
        """Return icons as an ordered string.

        Positive counts produce the positive letter repeated (W, I, C, A, Q).
        Negative counts produce the negative letter repeated (V, H, B, Z, P).
        """
        result = ''
        for pos, neg, _ in self.ICONS:
            v = self.counts[pos]
            if v > 0:
                result += pos * v
            elif v < 0:
                result += neg * (-v)
        return result

    def set_icons_string(self, icons_str):
        """Set icons from a string.

        Disables the widget if both the positive and negative letter for any
        icon type appear in the string simultaneously (unsupported GUI state).
        """
        self._updating = True

        pos_set = {pos for pos, neg, _ in self.ICONS}

        # Count raw occurrences of each letter
        raw_pos = {pos: 0 for pos, neg, _ in self.ICONS}
        raw_neg = {pos: 0 for pos, neg, _ in self.ICONS}
        if icons_str:
            for char in icons_str.upper():
                if char in pos_set:
                    raw_pos[char] = min(raw_pos[char] + 1, self.MAX_COUNT)
                elif char in self.NEG_TO_POS:
                    key = self.NEG_TO_POS[char]
                    raw_neg[key] = min(raw_neg[key] + 1, self.MAX_COUNT)

        conflict = any(raw_pos[pos] > 0 and raw_neg[pos] > 0 for pos, neg, _ in self.ICONS)

        for pos, _neg, _ in self.ICONS:
            self.counts[pos] = raw_pos[pos] - raw_neg[pos]
            self.counters[pos].set_count(self.counts[pos])

        self._conflict_label.setVisible(conflict)
        self._rows_widget.setEnabled(not conflict)

        self._updating = False


class IllustrationPositionView(QWidget):
    """Crop-style viewport for positioning a face's illustration.

    Shows the whole artwork with the illustration region overlaid as a fixed
    frame; everything outside the region is dimmed, mimicking how the template
    window crops the art. Drag to pan, scroll to zoom (anchored at the cursor),
    double-click to reset to automatic fit.

    All values are in card coordinates (the 1500x2100-plus-bleed space that
    `illustration_region` and the pan/scale fields are defined in). Committed
    values are absolute, seeded from the same effective pan/scale the renderer
    uses, so the first interaction never makes the illustration jump.

    The view starts locked (so an incidental scroll over it moves the
    surrounding page instead of zooming the art, and a mousewheel event
    handed off to a parent still scrolls it normally). A left-click selects
    it (outlined while selected) and unlocks drag/scroll; losing focus
    re-locks it. Scrolling while locked shows a small hint instead of
    zooming/consuming the event.
    """

    pan_committed = Signal(float, float)  # absolute pan_x, pan_y
    scale_committed = Signal(float)       # absolute illustration scale
    reset_requested = Signal()

    COMMIT_INTERVAL_MS = 120  # throttle for live commits during a gesture
    MAX_DISPLAY_DIM = 1600    # artwork is pre-scaled to this for cheap repaints

    def __init__(self):
        super().__init__()
        self.setFixedHeight(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip(tr("TOOLTIP_POSITION_VIEW"))
        self.setFocusPolicy(Qt.ClickFocus)

        # Selection: locked by default; a left-click selects (outline shown)
        # and unlocks drag/scroll, losing focus re-locks it
        self._unlocked = False

        # Artwork
        self._art = None            # display QPixmap (possibly downscaled)
        self._art_mirrored = None   # lazily-built mirrored variant
        self._art_path = None
        self._art_size = None       # original pixel dimensions (QSize)

        # Face state (card coordinates)
        self._region = QRectF()
        self._card_rect = QRectF(72, 72, 1500, 2100)
        self._pan = QPointF()
        self._scale = 1.0
        self._mirror = False
        self._rotation = 0.0

        # View transform: widget = card * _view_scale + _view_offset
        self._view_scale = 1.0
        self._view_offset = QPointF()

        # Gesture state
        self._dragging = False
        self._drag_pos = QPointF()
        self._pan_dirty = False
        self._scale_dirty = False

        self._commit_timer = QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(self.COMMIT_INTERVAL_MS)
        self._commit_timer.timeout.connect(self._commit)

        # Refit the view a moment after the last wheel tick, so zooming out
        # far never leaves the artwork clipped by the viewport
        self._refit_timer = QTimer(self)
        self._refit_timer.setSingleShot(True)
        self._refit_timer.setInterval(400)
        self._refit_timer.timeout.connect(self._refit_idle)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def has_image(self):
        return self._art is not None

    def set_state(self, path, region, pan_x, pan_y, scale, mirror, rotation,
                  orientation='vertical', canvas=None, centre_unset=False):
        """Update the viewport from face data.

        `path` is a resolved image path or None. `pan_x`/`pan_y`/`scale` are
        the explicit values or None where unset; the effective values are
        derived here exactly as the renderer does.

        For other images than cards (the TTS covers): `canvas` (x, y, width,
        height) replaces the card outline, and `centre_unset` centres an
        unset pan in the region instead of aligning it to its top left.
        """
        if self._dragging:
            return

        if str(path) != str(self._art_path):
            self._art_path = path
            self._art = None
            self._art_mirrored = None
            self._art_size = None
            if path:
                if str(path).lower().endswith('.pdf'):
                    self._load_pdf_art(path)
                else:
                    pixmap = QPixmap(str(path))
                    if not pixmap.isNull():
                        self._art_size = pixmap.size()
                        if max(pixmap.width(), pixmap.height()) > self.MAX_DISPLAY_DIM:
                            pixmap = pixmap.scaled(
                                self.MAX_DISPLAY_DIM, self.MAX_DISPLAY_DIM,
                                Qt.KeepAspectRatio, Qt.SmoothTransformation
                            )
                        self._art = pixmap

        region = region or {}
        self._region = QRectF(
            region.get('x', 0), region.get('y', 0),
            region.get('width', 0), region.get('height', 0)
        )
        if canvas is not None:
            self._card_rect = QRectF(*canvas)
        elif orientation == 'horizontal':
            self._card_rect = QRectF(72, 72, 2100, 1500)
        else:
            self._card_rect = QRectF(72, 72, 1500, 2100)

        self._mirror = bool(mirror)
        self._rotation = float(rotation or 0)

        auto = self._auto_scale()
        self._scale = scale if scale else (auto or 1.0)
        default_x, default_y = self._region.x(), self._region.y()
        if centre_unset and self._art_size:
            default_x += (self._region.width() - self._art_size.width() * self._scale) / 2
            default_y += (self._region.height() - self._art_size.height() * self._scale) / 2
        self._pan = QPointF(
            default_x if pan_x is None else pan_x,
            default_y if pan_y is None else pan_y,
        )

        self._update_cursor()
        self._refit()
        self.update()

    def _update_cursor(self):
        if not self._art:
            self.setCursor(Qt.ArrowCursor)
        elif self._dragging:
            self.setCursor(Qt.ClosedHandCursor)
        elif self._unlocked:
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.setCursor(Qt.PointingHandCursor)

    def _load_pdf_art(self, path):
        """Load a PDF illustration with the renderer's reference dimensions.

        Qt's PDF image plugin rasterizes at 72 DPI, but the renderer defines a
        PDF's natural size at _PDF_DPI — using QPixmap here would make the
        widget's scale/pan disagree with the actual render.
        """
        try:
            dims = _pdf_page_dims(path)
            factor = min(1.0, self.MAX_DISPLAY_DIM / max(dims.width, dims.height))
            display_size = (
                max(1, round(dims.width * factor)),
                max(1, round(dims.height * factor)),
            )
            art = _render_pdf_page(path, display_size)
        except Exception:
            logger.exception("Failed to load PDF illustration %s", path)
            return
        image = QImage(
            art.tobytes(), art.width, art.height,
            art.width * 4, QImage.Format_RGBA8888
        )
        self._art = QPixmap.fromImage(image)
        self._art_size = QSize(dims.width, dims.height)

    # ------------------------------------------------------------------
    # Geometry helpers
    # ------------------------------------------------------------------

    def _auto_scale(self):
        """Cover-fit scale, matching the renderer's implicit scale."""
        if not self._art_size or self._region.isEmpty():
            return None
        if self._art_size.width() <= 0 or self._art_size.height() <= 0:
            return None
        return max(
            self._region.height() / self._art_size.height(),
            self._region.width() / self._art_size.width(),
        )

    def _art_rect(self):
        """The artwork's bounding rect in card coordinates."""
        if not self._art_size:
            return QRectF()
        return QRectF(
            self._pan.x(), self._pan.y(),
            self._art_size.width() * self._scale,
            self._art_size.height() * self._scale,
        )

    def _to_widget(self, rect):
        return QRectF(
            rect.x() * self._view_scale + self._view_offset.x(),
            rect.y() * self._view_scale + self._view_offset.y(),
            rect.width() * self._view_scale,
            rect.height() * self._view_scale,
        )

    def _to_card(self, pos):
        if self._view_scale <= 0:
            return QPointF()
        return (pos - self._view_offset) / self._view_scale

    def _refit(self):
        """Fit the artwork and the region into the viewport with a margin."""
        content = self._art_rect().united(self._region)
        if content.isEmpty():
            content = self._card_rect
        margin = 0.06 * max(content.width(), content.height())
        content = content.adjusted(-margin, -margin, margin, margin)

        if content.width() <= 0 or content.height() <= 0:
            return
        self._view_scale = min(
            self.width() / content.width(),
            self.height() / content.height(),
        )
        self._view_offset = QPointF(
            self.width() / 2 - content.center().x() * self._view_scale,
            self.height() / 2 - content.center().y() * self._view_scale,
        )

    def _refit_idle(self):
        if not self._dragging:
            self._refit()
            self.update()

    # ------------------------------------------------------------------
    # Committing
    # ------------------------------------------------------------------

    def _schedule_commit(self):
        if not self._commit_timer.isActive():
            self._commit_timer.start()

    def _commit(self):
        self._commit_timer.stop()
        if self._pan_dirty:
            self._pan_dirty = False
            self.pan_committed.emit(self._pan.x(), self._pan.y())
        if self._scale_dirty:
            self._scale_dirty = False
            self.scale_committed.emit(self._scale)

    # ------------------------------------------------------------------
    # Qt event overrides
    # ------------------------------------------------------------------

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refit()

    def mousePressEvent(self, event):
        if not self._art:
            return
        if not self._unlocked:
            if event.button() == Qt.LeftButton:
                self._unlocked = True
                self.setFocus(Qt.MouseFocusReason)
                self._update_cursor()
                self.update()
            return
        if event.button() in (Qt.LeftButton, Qt.MiddleButton):
            self._dragging = True
            self._drag_pos = event.position()
            self._update_cursor()

    def mouseMoveEvent(self, event):
        if not self._dragging or self._view_scale <= 0:
            return
        delta = event.position() - self._drag_pos
        self._drag_pos = event.position()
        self._pan += delta / self._view_scale
        self._pan_dirty = True
        self._schedule_commit()
        self.update()

    def mouseReleaseEvent(self, event):
        if self._dragging and event.button() in (Qt.LeftButton, Qt.MiddleButton):
            self._dragging = False
            self._commit()
            self._update_cursor()
            self._refit()
            self.update()

    def mouseDoubleClickEvent(self, event):
        if self._art and self._unlocked and event.button() == Qt.LeftButton:
            self._commit_timer.stop()
            self._pan_dirty = self._scale_dirty = False
            self.reset_requested.emit()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if not self._unlocked:
            return
        self._unlocked = False
        if self._dragging:
            self._dragging = False
            self._commit()
        self._update_cursor()
        self.update()

    def wheelEvent(self, event):
        if not self._art:
            event.ignore()
            return
        if not self._unlocked:
            event.ignore()
            QToolTip.showText(
                event.globalPosition().toPoint(),
                tr("MSG_POSITION_VIEW_LOCKED"), self
            )
            return
        event.accept()

        steps = event.angleDelta().y() / 120.0
        if not steps:
            return

        auto = self._auto_scale() or self._scale or 1.0
        new_scale = self._scale * (1.08 ** steps)
        new_scale = max(auto * 0.05, min(auto * 10.0, new_scale))
        if new_scale == self._scale or self._scale <= 0:
            return

        # Keep the artwork point under the cursor fixed while zooming
        cursor_card = self._to_card(event.position())
        ratio = new_scale / self._scale
        self._pan = cursor_card - (cursor_card - self._pan) * ratio
        self._scale = new_scale

        self._pan_dirty = self._scale_dirty = True
        self._schedule_commit()
        self._refit_timer.start()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(42, 42, 42))
        if not self._art:
            return
        painter.setRenderHints(
            QPainter.Antialiasing | QPainter.SmoothPixmapTransform
        )

        # Card boundary, for context
        painter.setPen(QPen(QColor(110, 110, 110), 1, Qt.DashLine))
        painter.drawRect(self._to_widget(self._card_rect))

        # Artwork (rotation matches PIL: counterclockwise about the art's
        # center, cropped to the unrotated canvas)
        target = self._to_widget(self._art_rect())
        pixmap = self._mirrored_art() if self._mirror else self._art
        if self._rotation:
            painter.save()
            painter.setClipRect(target)
            center = target.center()
            painter.translate(center)
            painter.rotate(-self._rotation)
            painter.translate(-center)
            painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
            painter.restore()
        else:
            painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))

        # Dim everything outside the region, then frame it
        if not self._region.isEmpty():
            region_rect = self._to_widget(self._region)
            outside = QPainterPath()
            outside.addRect(QRectF(self.rect()))
            inner = QPainterPath()
            inner.addRect(region_rect)
            painter.fillPath(outside - inner, QColor(0, 0, 0, 140))
            painter.setPen(QPen(QColor(74, 158, 255), 1.5))
            painter.drawRect(region_rect)

        # Selection outline: shown while unlocked for drag/scroll
        if self._unlocked:
            pen = QPen(QColor(74, 158, 255), 2)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))

    def _mirrored_art(self):
        if self._art_mirrored is None and self._art is not None:
            self._art_mirrored = self._art.transformed(QTransform().scale(-1, 1))
        return self._art_mirrored


class IllustrationWidget(QWidget):
    """Widget for illustration settings: the pan/zoom placement viewport to the left,
    path/artist/pan/scale/mirror fields to the right — always both visible (no fold),
    since positioning the art is a core part of building a card, not an occasional extra.
    """

    def __init__(self, project=None, face=None):
        super().__init__()
        self.project = project
        self.face = face
        self.scale_resolver = None
        self._committing = False

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        # Left: image placement viewport (~30%)
        self.position_view = IllustrationPositionView()
        self.position_view.pan_committed.connect(self._on_view_pan)
        self.position_view.scale_committed.connect(self._on_view_scale)
        self.position_view.reset_requested.connect(self._on_view_reset)
        root.addWidget(self.position_view, 3)

        # Right: path+browse / artist / pan x+pan y+scale+mirror, one per line (~70%)
        right_layout = QVBoxLayout()
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)

        path_layout = QHBoxLayout()
        self.path_input = LabeledLineEdit(tr("FIELD_IMAGE_PATH"))
        path_layout.addWidget(self.path_input)
        browse_btn = QPushButton(tr("BTN_BROWSE"))
        browse_btn.clicked.connect(self.browse_image)
        path_layout.addWidget(browse_btn)
        right_layout.addLayout(path_layout)

        self.artist_input = LabeledLineEdit(tr("FIELD_ARTIST"))
        right_layout.addWidget(self.artist_input)

        # Position
        placement_layout = QHBoxLayout()
        self.pan_y_input = LabeledLineEdit(tr("FIELD_PAN_Y"), step=1)
        self.pan_x_input = LabeledLineEdit(tr("FIELD_PAN_X"), step=1)
        placement_layout.addWidget(self.pan_y_input)
        placement_layout.addWidget(self.pan_x_input)

        # Rotation
        rotation_supported = face is None or face.get('type') != 'investigator'
        self.rotation_input = LabeledLineEdit(tr("FIELD_ROTATION"), step=0.5)
        self.rotation_input.setVisible(rotation_supported)
        placement_layout.addWidget(self.rotation_input)

        # Scale
        self.scale_input = LabeledLineEdit(tr("FIELD_SCALE"), step=0.01)
        placement_layout.addWidget(self.scale_input)

        # Scale quality warning indicator
        self.scale_warning = QLabel("?")
        self.scale_warning.setFixedSize(18, 18)
        self.scale_warning.setAlignment(Qt.AlignCenter)
        self.scale_warning.hide()
        placement_layout.addWidget(self.scale_warning)

        # Mirror
        self.mirror_checkbox = QCheckBox(tr("FIELD_MIRROR"))
        placement_layout.addWidget(self.mirror_checkbox)

        # Edges: as the template draws them, or SE mode (cut to the art area
        # with a short fade). Investigators have their own mask choice.
        from shoggoth.ui.compact_widgets import SegmentedToggle
        self.mask_toggle = SegmentedToggle([tr("OPTION_MASK_TEMPLATE"), tr("OPTION_MASK_SE")], values=[None, 'se'])
        self.mask_toggle.setToolTip(tr("TOOLTIP_MASK_SE"))
        self.mask_toggle.setVisible(rotation_supported)
        placement_layout.addWidget(self.mask_toggle)
        placement_layout.addStretch(1)

        right_layout.addLayout(placement_layout)
        right_layout.addStretch(1)

        right_widget = QWidget()
        right_widget.setLayout(right_layout)
        root.addWidget(right_widget, 7)

        self.scale_input.input.textChanged.connect(self.update_scale_warning)
        self.path_input.input.textChanged.connect(self.update_scale_warning)

        # Any field edit re-syncs the viewport (values are read from the
        # fields, not the face, so ordering against FaceEditor's own
        # textChanged handlers doesn't matter)
        self.path_input.input.textChanged.connect(self.sync_viewport)
        self.pan_x_input.input.textChanged.connect(self.sync_viewport)
        self.pan_y_input.input.textChanged.connect(self.sync_viewport)
        self.scale_input.input.textChanged.connect(self.sync_viewport)
        self.rotation_input.input.textChanged.connect(self.sync_viewport)
        self.mirror_checkbox.toggled.connect(self.sync_viewport)

        self.sync_viewport()

    def update_scale_warning(self):
        """Show/hide a colored warning indicator based on the effective illustration scale."""
        scale_text = self.scale_input.text().strip()
        scale = None
        if scale_text:
            try:
                scale = float(scale_text)
            except ValueError:
                pass
        if scale is None and self.scale_resolver is not None:
            try:
                scale = self.scale_resolver()
            except Exception:
                pass

        if scale is None or scale <= 1.0:
            self.scale_warning.hide()
        else:
            color = "#e8a000" if scale <= 2.0 else "#c83030"
            self.scale_warning.setStyleSheet(
                f"QLabel {{ background-color: {color}; color: white;"
                " border-radius: 9px; font-weight: bold; font-size: 11px; }"
            )
            self.scale_warning.setToolTip(tr("TOOLTIP_SCALE_WARNING", scale=f"{scale:.2f}"))
            self.scale_warning.show()

    def _field_float(self, field):
        """Parse a field as float, returning None when empty or invalid."""
        text = field.text().strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None

    def _resolve_image_path(self):
        """Resolve the illustration path the same way the renderer does."""
        raw = self.path_input.text().strip()
        if not raw and self.face is not None:
            raw = self.face.get('illustration') or ''
        if not raw:
            return None
        path = Path(raw)
        if not path.is_absolute():
            if self.project is None:
                return None
            return self.project.find_file(path)
        return path if path.exists() else None

    def sync_viewport(self):
        """Push the current field/face state into the positioning viewport."""
        if self._committing:
            return
        if self.face is None:
            self.position_view.setVisible(False)
            return

        self.position_view.set_state(
            path=self._resolve_image_path(),
            region=self.face.get('illustration_region'),
            pan_x=self._field_float(self.pan_x_input),
            pan_y=self._field_float(self.pan_y_input),
            scale=self._field_float(self.scale_input) or None,
            mirror=self.mirror_checkbox.isChecked(),
            rotation=self._field_float(self.rotation_input),
            orientation=self.face.get('orientation', 'vertical'),
        )
        self.position_view.setVisible(self.position_view.has_image())

    def _on_view_pan(self, pan_x, pan_y):
        """Write an absolute pan from the viewport into the fields."""
        self._committing = True
        try:
            self.pan_x_input.setText(str(int(round(pan_x))))
            self.pan_y_input.setText(str(int(round(pan_y))))
        finally:
            self._committing = False

    def _on_view_scale(self, scale):
        """Write an absolute scale from the viewport into the field."""
        self._committing = True
        try:
            self.scale_input.setText(f"{scale:.3f}")
        finally:
            self._committing = False

    def _on_view_reset(self):
        """Clear explicit pan/scale so the automatic fit applies again."""
        self._committing = True
        try:
            self.pan_x_input.setText('')
            self.pan_y_input.setText('')
            self.rotation_input.setText('')
            self.scale_input.setText('')
        finally:
            self._committing = False
        self.sync_viewport()

    def browse_image(self):
        """Browse for image file"""
        from PySide6.QtWidgets import QFileDialog
        from pathlib import Path

        current = self.path_input.text().strip()
        if current:
            p = Path(current)
            if not p.is_absolute() and self.project:
                p = self.project.folder / p
            if p.parent.exists():
                start_dir = str(p.parent)
            elif self.project:
                start_dir = str(self.project.folder)
            else:
                start_dir = str(Path.home())
        elif self.project:
            start_dir = str(self.project.folder)
        else:
            start_dir = str(Path.home())

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("DLG_SELECT_IMAGE"),
            start_dir,
            tr("FILTER_IMAGES")
        )
        if file_path:
            self.path_input.setText(file_path)
