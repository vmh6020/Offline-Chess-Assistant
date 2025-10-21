import sys
import os
import time
import threading
from dataclasses import dataclass
from typing import Optional, Tuple, List, Dict

import numpy as np
import cv2
from PyQt6 import QtCore, QtGui, QtWidgets

import mss  # fallback screen grab
import chess
import chess.engine

# Import Template Wizard dialog
from template_wizard import TemplateWizardDialog

# ========================= Helpers =========================
def resource_path(relative_path: str) -> str:
    base_path = getattr(sys, "_MEIPASS", os.path.abspath(os.path.dirname(__file__)))
    return os.path.join(base_path, relative_path)

def qimage_to_bgr(qimg: QtGui.QImage) -> np.ndarray:
    qimg = qimg.convertToFormat(QtGui.QImage.Format.Format_BGR888)
    width = qimg.width()
    height = qimg.height()
    bytes_per_line = qimg.bytesPerLine()
    ptr = qimg.bits()
    ptr.setsize(bytes_per_line * height)
    arr = np.frombuffer(ptr, np.uint8).reshape((height, bytes_per_line))
    arr = arr[:, : width * 3].reshape((height, width, 3))
    return arr

# ========================= Config =========================
@dataclass
class Config:
    stockfish_path: str = "stockfish.exe"
    engine_threads: int = 2
    engine_hash_mb: int = 128
    search_depth: int = 12
    movetime_ms: Optional[int] = None
    capture_interval_s: float = 0.4
    diff_threshold: float = 8.0
    penalty_outside: float = 0.2
    multipv: int = 3
    always_on_top: bool = True
    analysis_refresh_if_no_move_s: float = 2.0

    # Player side + gating
    my_side: str = "both"  # 'white' | 'black' | 'both'
    analysis_when_my_turn_only: bool = True

    # Auto-Resync
    auto_resync: bool = True
    resync_every_loops: int = 12
    resync_match_thresh: float = 0.78
    templates_dir: Optional[str] = None

# ========================= Template Matching (FEN from Image) =========================
PIECE_NAME_MAP = {
    "white_pawn": "P", "white_knight": "N", "white_bishop": "B",
    "white_rook": "R", "white_queen": "Q", "white_king": "K",
    "black_pawn": "p", "black_knight": "n", "black_bishop": "b",
    "black_rook": "r", "black_queen": "q", "black_king": "k",
    "wp": "P", "wn": "N", "wb": "B", "wr": "R", "wq": "Q", "wk": "K",
    "bp": "p", "bn": "n", "bb": "b", "br": "r", "bq": "q", "bk": "k",
}

def load_templates(folder: str) -> Dict[str, np.ndarray]:
    imgs = {}
    try:
        for fname in os.listdir(folder):
            f = fname.lower()
            if not (f.endswith(".png") or f.endswith(".jpg")):
                continue
            base = os.path.splitext(f)[0]
            key = None
            for k in PIECE_NAME_MAP.keys():
                if k == base:
                    key = PIECE_NAME_MAP[k]
                    break
            if key is None:
                if "white" in base and "pawn" in base: key = "P"
                elif "white" in base and "knight" in base: key = "N"
                elif "white" in base and "bishop" in base: key = "B"
                elif "white" in base and "rook" in base: key = "R"
                elif "white" in base and "queen" in base: key = "Q"
                elif "white" in base and "king" in base: key = "K"
                elif "black" in base and "pawn" in base: key = "p"
                elif "black" in base and "knight" in base: key = "n"
                elif "black" in base and "bishop" in base: key = "b"
                elif "black" in base and "rook" in base: key = "r"
                elif "black" in base and "queen" in base: key = "q"
                elif "black" in base and "king" in base: key = "k"
            if key:
                img_path = os.path.join(folder, fname)
                img = cv2.imdecode(np.fromfile(img_path, dtype=np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    imgs[key] = img
    except Exception:
        pass
    return imgs

def get_fen_from_image(board_img_bgr: np.ndarray, templates: Dict[str, np.ndarray], white_bottom=True, match_thresh=0.78) -> str:
    h, w = board_img_bgr.shape[:2]
    cell_w = max(1, w // 8)
    cell_h = max(1, h // 8)
    gray_board = cv2.cvtColor(board_img_bgr, cv2.COLOR_BGR2GRAY)

    tmpls = {}
    for key, img in templates.items():
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, (cell_w, cell_h), interpolation=cv2.INTER_AREA)
        tmpls[key] = g

    rows = []
    for r in range(8):
        row = ""
        empty = 0
        for c in range(8):
            x1, y1 = c * cell_w, r * cell_h
            x2, y2 = min(w, x1 + cell_w), min(h, y1 + cell_h)
            cell = gray_board[y1:y2, x1:x2]
            if cell.size == 0:
                empty += 1
                continue
            best_piece, best_val = None, -1.0
            for key, tmpl in tmpls.items():
                if tmpl.shape[0] > cell.shape[0] or tmpl.shape[1] > cell.shape[1]:
                    continue
                res = cv2.matchTemplate(cell, tmpl, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, _ = cv2.minMaxLoc(res)
                if max_val > best_val:
                    best_val = max_val
                    best_piece = key
            if best_piece and best_val >= match_thresh:
                if empty > 0:
                    row += str(empty)
                    empty = 0
                row += best_piece
            else:
                empty += 1
        if empty > 0:
            row += str(empty)
        rows.append(row)
    placement = "/".join(rows)
    return placement

# ========================= Chess Analyzer =========================
class ChessAnalyzer:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.board = chess.Board()
        self.lock = threading.RLock()
        try:
            self.engine = chess.engine.SimpleEngine.popen_uci(cfg.stockfish_path)
        except Exception as e:
            raise RuntimeError(f"Lỗi mở Stockfish: {e}")
        self.engine.configure({"Threads": cfg.engine_threads, "Hash": cfg.engine_hash_mb})

    def close(self):
        try:
            self.engine.quit()
        except Exception:
            pass

    def push_move(self, uci: str) -> bool:
        with self.lock:
            m = chess.Move.from_uci(uci)
            if m in self.board.legal_moves:
                self.board.push(m)
                return True
            return False

    def analyse_top(self) -> Dict:
        with self.lock:
            if self.cfg.movetime_ms is not None:
                limit = chess.engine.Limit(time=self.cfg.movetime_ms / 1000)
            else:
                limit = chess.engine.Limit(depth=self.cfg.search_depth)
            infos = self.engine.analyse(self.board, limit, multipv=self.cfg.multipv)
            if isinstance(infos, dict):
                infos = [infos]

            lines = []
            best_adv = {"depth": None, "seldepth": None, "nodes": None, "nps": None, "time": None}

            for info in infos:
                pv = info.get("pv")
                if not pv:
                    continue
                # PV (SAN)
                tmp_board = self.board.copy()
                pv_san_list = []
                for mv in pv[:20]:
                    try:
                        pv_san_list.append(tmp_board.san(mv))
                        tmp_board.push(mv)
                    except Exception:
                        pv_san_list.append(mv.uci())
                        tmp_board.push(mv)
                pv_san = " ".join(pv_san_list)

                score = info.get("score")
                depth = info.get("depth")
                seldepth = info.get("seldepth")
                nodes = info.get("nodes")
                nps = info.get("nps")
                t = info.get("time")

                if best_adv["depth"] is None or (depth or 0) > (best_adv["depth"] or 0):
                    best_adv.update({"depth": depth, "seldepth": seldepth, "nodes": nodes, "nps": nps, "time": t})

                first = pv[0]
                lines.append({
                    "uci": first.uci(),
                    "san": self.board.san(first) if first in self.board.legal_moves else first.uci(),
                    "score": self._format_score(score),
                    "pv_uci": " ".join([m.uci() for m in pv[:20]]),
                    "pv_san": pv_san,
                })

            depth_val = best_adv["depth"]
            return {
                "lines": lines,
                "depth": depth_val or "-",
                "advanced": {
                    "seldepth": best_adv["seldepth"],
                    "nodes": best_adv["nodes"],
                    "nps": best_adv["nps"],
                    "time_ms": int(1000 * best_adv["time"]) if best_adv["time"] else None
                },
                "fen": self.board.fen(),
            }

    def _format_score(self, score) -> str:
        if score is None:
            return "N/A"
        s = score.pov(self.board.turn)
        if s.is_mate():
            m = s.mate()
            return f"# {m}" if m else "#"
        cp = s.score()
        return f"{cp/100.0:+.2f}" if cp is not None else "N/A"

    def get_fen(self) -> str:
        with self.lock:
            return self.board.fen()

    def set_fen(self, fen: str):
        with self.lock:
            self.board = chess.Board(fen)

    def apply_piece_placement(self, placement: str):
        with self.lock:
            turn = 'w' if self.board.turn else 'b'
            castling = self._castling_str(self.board)
            ep = chess.square_name(self.board.ep_square) if self.board.ep_square is not None else '-'
            halfmove = self.board.halfmove_clock
            fullmove = self.board.fullmove_number
            fen = f"{placement} {turn} {castling} {ep} {halfmove} {fullmove}"
            self.board = chess.Board(fen)

    def _castling_str(self, b: chess.Board) -> str:
        s = ""
        if b.has_kingside_castling_rights(chess.WHITE): s += "K"
        if b.has_queenside_castling_rights(chess.WHITE): s += "Q"
        if b.has_kingside_castling_rights(chess.BLACK): s += "k"
        if b.has_queenside_castling_rights(chess.BLACK): s += "q"
        return s if s else "-"

# ========================= Calibration & Screen Grabbers =========================
class BoardCalibrator:
    def __init__(self):
        self.roi: Optional[Tuple[int, int, int, int]] = None
        self.white_bottom: bool = True
        self.qt_screen: Optional[QtGui.QScreen] = None
        self.screen_index: Optional[int] = None

    def set_roi(self, x1, y1, x2, y2, white_bottom=True,
                qt_screen: Optional[QtGui.QScreen]=None, screen_index: Optional[int]=None):
        x1, x2 = int(min(x1, x2)), int(max(x1, x2))
        y1, y2 = int(min(y1, y2)), int(max(y1, y2))
        self.roi = (x1, y1, x2, y2)
        self.white_bottom = bool(white_bottom)
        self.qt_screen = qt_screen
        self.screen_index = screen_index

    def is_ready(self) -> bool:
        return self.roi is not None

    def cell_bbox(self, r: int, c: int) -> Tuple[int, int, int, int]:
        x1, y1, x2, y2 = self.roi
        cw = (x2 - x1) / 8.0
        ch = (y2 - y1) / 8.0
        return (int(x1 + c * cw), int(y1 + r * ch),
                int(x1 + (c + 1) * cw), int(y1 + (r + 1) * ch))

    def square_to_rc(self, sq: chess.Square) -> Tuple[int, int]:
        f = chess.square_file(sq)
        r = chess.square_rank(sq)
        if self.white_bottom:
            rr = 7 - r
            cc = f
        else:
            rr = r
            cc = 7 - f
        return rr, cc

class ScreenGrabber:
    def __init__(self):
        self.sct = mss.mss()
        self.monitor = None

    def set_roi(self, roi: Tuple[int, int, int, int]):
        x1, y1, x2, y2 = roi
        self.monitor = {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}

    def grab(self) -> Optional[np.ndarray]:
        if not self.monitor:
            return None
        shot = self.sct.grab(self.monitor)
        img = np.array(shot)[:, :, :3]
        return img

class QtScreenGrabber:
    def __init__(self, screen: QtGui.QScreen):
        self.screen = screen
        self.roi = None

    def set_roi(self, roi: Tuple[int, int, int, int]):
        self.roi = roi

    def grab(self) -> Optional[np.ndarray]:
        if self.roi is None or self.screen is None:
            return None
        pm = self.screen.grabWindow(0)
        img = qimage_to_bgr(pm.toImage())
        geom = self.screen.geometry()
        x1, y1, x2, y2 = self.roi
        lx1 = max(0, x1 - geom.x())
        ly1 = max(0, y1 - geom.y())
        lx2 = min(geom.width(), x2 - geom.x())
        ly2 = min(geom.height(), y2 - geom.y())
        if lx1 >= lx2 or ly1 >= ly2:
            return None
        return img[ly1:ly2, lx1:lx2].copy()

# ========================= Move Detector =========================
class MoveDetector:
    def __init__(self, calibrator: BoardCalibrator, cfg: Config):
        self.calib = calibrator
        self.cfg = cfg

    def _diff_map(self, prev_img, curr_img) -> np.ndarray:
        g1 = cv2.cvtColor(prev_img, cv2.COLOR_BGR2GRAY)
        g2 = cv2.cvtColor(curr_img, cv2.COLOR_BGR2GRAY)
        g1 = cv2.GaussianBlur(g1, (3, 3), 0)
        g2 = cv2.GaussianBlur(g2, (3, 3), 0)
        diff = cv2.absdiff(g1, g2)
        return diff

    def _square_scores(self, diff: np.ndarray) -> np.ndarray:
        scores = np.zeros((8, 8), dtype=np.float32)
        for r in range(8):
            for c in range(8):
                x1, y1, x2, y2 = self.calib.cell_bbox(r, c)
                roi = diff[y1:y2, x1:x2]
                if roi.size == 0:
                    continue
                scores[r, c] = float(np.sum(roi)) / roi.size
        return scores

    def _changed_squares_for_move(self, board: chess.Board, move: chess.Move) -> List[chess.Square]:
        before = board.piece_map()
        tmp = board.copy()
        tmp.push(move)
        after = tmp.piece_map()
        touched = set(before.keys()) | set(after.keys())
        return [sq for sq in touched if before.get(sq) != after.get(sq)]

    def detect_move_uci(self, board: chess.Board, prev_img, curr_img) -> Optional[str]:
        if prev_img is None or curr_img is None:
            return None
        diff = self._diff_map(prev_img, curr_img)
        scores = self._square_scores(diff)
        if scores.max() < self.cfg.diff_threshold:
            return None

        total_diff = float(scores.sum())
        best_uci, best_score = None, -1e9

        for m in board.legal_moves:
            changed = self._changed_squares_for_move(board, m)
            explained = 0.0
            used = np.zeros_like(scores, dtype=bool)
            for sq in changed:
                r, c = self.calib.square_to_rc(sq)
                if 0 <= r < 8 and 0 <= c < 8:
                    used[r, c] = True
                    explained += scores[r, c]
            outside = total_diff - explained
            s = explained - self.cfg.penalty_outside * outside
            if s > best_score:
                best_score = s
                best_uci = m.uci()
        if best_uci is not None and best_score > 0:
            return best_uci
        return None

# ========================= Worker (QThread) =========================
class Worker(QtCore.QThread):
    result_ready = QtCore.pyqtSignal(dict)

    def __init__(self, cfg: Config, analyzer: ChessAnalyzer, calibrator: BoardCalibrator):
        super().__init__()
        self.cfg = cfg
        self.analyzer = analyzer
        self.calib = calibrator
        self.stop_flag = False
        self.prev_roi = None
        self.last_analysis_ts = 0.0
        self.loop_count = 0
        self.detector = MoveDetector(calibrator, cfg)
        self.templates = load_templates(cfg.templates_dir) if cfg.templates_dir else None
        # Grabber chọn sau khi thread start (theo calib)

    def is_my_turn(self) -> bool:
        if self.cfg.my_side == "both":
            return True
        turn = "white" if self.analyzer.board.turn else "black"
        return turn == self.cfg.my_side

    def run(self):
        if not self.calib.is_ready():
            return

        # Chọn grabber theo calibrator
        if getattr(self.calib, "qt_screen", None) is not None:
            grabber = QtScreenGrabber(self.calib.qt_screen)
        else:
            grabber = ScreenGrabber()
        grabber.set_roi(self.calib.roi)

        while not self.stop_flag:
            roi_img = grabber.grab()
            if roi_img is None:
                time.sleep(self.cfg.capture_interval_s)
                continue

            # Detect move
            uci = self.detector.detect_move_uci(self.analyzer.board, self.prev_roi, roi_img)
            self.prev_roi = roi_img
            pushed = False
            if uci:
                pushed = self.analyzer.push_move(uci)

            # Auto-resync định kỳ
            self.loop_count += 1
            resynced = False
            if self.cfg.auto_resync and self.templates and (self.loop_count % max(1, self.cfg.resync_every_loops) == 0):
                try:
                    visual = get_fen_from_image(roi_img, self.templates, white_bottom=self.calib.white_bottom, match_thresh=self.cfg.resync_match_thresh)
                    logical = self.analyzer.get_fen().split(' ')[0]
                    if visual and visual != logical:
                        self.analyzer.apply_piece_placement(visual)
                        resynced = True
                        self.prev_roi = roi_img
                except Exception:
                    pass

            # Gating phân tích theo lượt
            now = time.time()
            need_refresh = (now - self.last_analysis_ts) >= self.cfg.analysis_refresh_if_no_move_s
            should_analyse = True
            if self.cfg.analysis_when_my_turn_only and not self.is_my_turn():
                should_analyse = False

            if pushed or resynced or (should_analyse and need_refresh):
                try:
                    result = self.analyzer.analyse_top()
                except Exception as e:
                    result = {"lines": [], "depth": "-", "advanced": {}, "fen": self.analyzer.get_fen()}
                result["last_move"] = uci if pushed else None
                result["resynced"] = resynced
                result["my_turn"] = self.is_my_turn()
                self.result_ready.emit(result)
                self.last_analysis_ts = now

            time.sleep(self.cfg.capture_interval_s)

    def stop(self):
        self.stop_flag = True

# ========================= Calibrate Dialog (select screen + Qt screenshot) =========================
class ClickableLabel(QtWidgets.QLabel):
    clicked = QtCore.pyqtSignal(int, int)
    def mousePressEvent(self, ev: QtGui.QMouseEvent) -> None:
        pos = ev.position() if hasattr(ev, "position") else ev.localPos()
        self.clicked.emit(int(pos.x()), int(pos.y()))
        return super().mousePressEvent(ev)

class CalibrateDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Chọn 2 góc bàn cờ: Trên-Trái (A8) và Dưới-Phải (H1)")
        self.setModal(True)

        self.points: List[Tuple[int,int]] = []
        self.scale = 0.6
        self.scale_x = 1.0
        self.scale_y = 1.0
        self.selected_screen_idx = 0
        self.selected_screen: Optional[QtGui.QScreen] = None

        # Top controls
        top_bar = QtWidgets.QHBoxLayout()
        self.cb_screen = QtWidgets.QComboBox()
        self.btn_refresh = QtWidgets.QPushButton("Chụp lại")
        top_bar.addWidget(QtWidgets.QLabel("Màn hình:"))
        top_bar.addWidget(self.cb_screen, 1)
        top_bar.addWidget(self.btn_refresh)

        self.lbl = ClickableLabel()
        self.lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        self.lbl.setCursor(QtGui.QCursor(QtCore.Qt.CursorShape.CrossCursor))

        self.chk_white_bottom = QtWidgets.QCheckBox("White ở phía dưới")
        self.chk_white_bottom.setChecked(True)

        self.btn_ok = QtWidgets.QPushButton("OK"); self.btn_ok.setEnabled(False)
        self.btn_cancel = QtWidgets.QPushButton("Hủy")

        btns = QtWidgets.QHBoxLayout()
        btns.addWidget(self.chk_white_bottom)
        btns.addStretch(1)
        btns.addWidget(self.btn_ok)
        btns.addWidget(self.btn_cancel)

        lay = QtWidgets.QVBoxLayout(self)
        lay.addLayout(top_bar)
        lay.addWidget(self.lbl)
        lay.addLayout(btns)

        # Bind
        self._populate_screens()
        self.cb_screen.currentIndexChanged.connect(self.on_screen_changed)
        self.btn_refresh.clicked.connect(self.refresh_screenshot)
        self.lbl.clicked.connect(self.on_click)
        self.btn_ok.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self.reject)

        self.refresh_screenshot()

    def _populate_screens(self):
        self.cb_screen.clear()
        screens = QtGui.QGuiApplication.screens()
        for i, s in enumerate(screens):
            g = s.geometry()
            dpi = s.logicalDotsPerInch()
            scale_pct = int(round(dpi / 96.0 * 100))
            name = s.name() or f"Screen {i}"
            self.cb_screen.addItem(f"#{i} {name} - {g.width()}x{g.height()} @ {scale_pct}%", userData=i)
        self.selected_screen_idx = self.cb_screen.currentIndex()
        self.selected_screen = screens[self.selected_screen_idx] if screens else None

    def on_screen_changed(self, idx: int):
        screens = QtGui.QGuiApplication.screens()
        self.selected_screen_idx = idx
        self.selected_screen = screens[idx] if 0 <= idx < len(screens) else None
        self.points.clear()
        self.btn_ok.setEnabled(False)
        self.refresh_screenshot()

    def _grab_screen_pixmap(self) -> QtGui.QPixmap:
        try:
            if self.selected_screen:
                return self.selected_screen.grabWindow(0)
        except Exception:
            pass
        pm = QtGui.QPixmap(1280, 720)
        pm.fill(QtGui.QColor("white"))
        return pm

    def refresh_screenshot(self):
        pm = self._grab_screen_pixmap()
        disp_pm = pm.scaled(int(pm.width()*self.scale), int(pm.height()*self.scale),
                            QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                            QtCore.Qt.TransformationMode.SmoothTransformation)
        self.scale_x = disp_pm.width() / pm.width()
        self.scale_y = disp_pm.height() / pm.height()
        self._orig_pm = pm
        self._disp_pm = disp_pm
        self.lbl.setPixmap(self._disp_pm)
        self.lbl.setMinimumSize(self._disp_pm.size())

    def on_click(self, x, y):
        pm = QtGui.QPixmap(self._disp_pm)
        painter = QtGui.QPainter(pm)
        painter.setPen(QtGui.QPen(QtGui.QColor(255,0,0), 2))
        painter.drawEllipse(QtCore.QPoint(x, y), 4, 4)
        painter.end()
        self._disp_pm = pm
        self.lbl.setPixmap(self._disp_pm)

        rx = int(x / self.scale_x)
        ry = int(y / self.scale_y)
        self.points.append((rx, ry))
        if len(self.points) >= 2:
            self.btn_ok.setEnabled(True)

    def get_result(self) -> Optional[Tuple[Tuple[int,int,int,int], bool, int]]:
        if self.result() == QtWidgets.QDialog.DialogCode.Accepted and len(self.points) >= 2 and self.selected_screen:
            (x1, y1), (x2, y2) = self.points[0], self.points[1]
            geom = self.selected_screen.geometry()
            gx1, gy1 = geom.x() + x1, geom.y() + y1
            gx2, gy2 = geom.x() + x2, geom.y() + y2
            white_bottom = self.chk_white_bottom.isChecked()
            return (gx1, gy1, gx2, gy2), white_bottom, self.selected_screen_idx
        return None

# ========================= Main Window (PyQt6) =========================
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Offline Chess Assistant 2.0 (PyQt6)")
        self.setFixedSize(680, 540)

        self.cfg = Config()
        self.calib = BoardCalibrator()
        self.analyzer: Optional[ChessAnalyzer] = None
        self.worker: Optional[Worker] = None

        self._build_ui()
        if self.cfg.always_on_top:
            self._set_always_on_top(True)

    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        grid = QtWidgets.QGridLayout(central)
        row = 0

        # Stockfish path
        grid.addWidget(QtWidgets.QLabel("Stockfish path:"), row, 0)
        self.ed_path = QtWidgets.QLineEdit(self.cfg.stockfish_path)
        btn_browse = QtWidgets.QPushButton("Browse")
        btn_browse.clicked.connect(self.on_browse)
        grid.addWidget(self.ed_path, row, 1, 1, 4)
        grid.addWidget(btn_browse, row, 5)
        row += 1

        # Engine settings
        self.spin_depth = QtWidgets.QSpinBox(); self.spin_depth.setRange(4, 40); self.spin_depth.setValue(self.cfg.search_depth)
        self.chk_use_time = QtWidgets.QCheckBox("Dùng thời gian (ms)")
        self.spin_time = QtWidgets.QSpinBox(); self.spin_time.setRange(50, 5000); self.spin_time.setValue(250); self.spin_time.setEnabled(False)
        self.chk_use_time.toggled.connect(lambda b: self.spin_time.setEnabled(b))
        self.spin_multipv = QtWidgets.QSpinBox(); self.spin_multipv.setRange(1, 5); self.spin_multipv.setValue(self.cfg.multipv)
        self.chk_topmost = QtWidgets.QCheckBox("Always on top"); self.chk_topmost.setChecked(self.cfg.always_on_top)
        self.chk_topmost.toggled.connect(self._set_always_on_top)

        grid.addWidget(QtWidgets.QLabel("Depth:"), row, 0)
        grid.addWidget(self.spin_depth, row, 1)
        grid.addWidget(self.chk_use_time, row, 2)
        grid.addWidget(self.spin_time, row, 3)
        grid.addWidget(QtWidgets.QLabel("MultiPV:"), row, 4)
        grid.addWidget(self.spin_multipv, row, 5)
        row += 1
        grid.addWidget(self.chk_topmost, row, 0)
        row += 1

        # Player side
        grp_side = QtWidgets.QGroupBox("Tôi cầm quân")
        hb_side = QtWidgets.QHBoxLayout(grp_side)
        self.rad_white = QtWidgets.QRadioButton("Trắng")
        self.rad_black = QtWidgets.QRadioButton("Đen")
        self.rad_both = QtWidgets.QRadioButton("Cả hai"); self.rad_both.setChecked(True)
        hb_side.addWidget(self.rad_white); hb_side.addWidget(self.rad_black); hb_side.addWidget(self.rad_both); hb_side.addStretch(1)
        grid.addWidget(grp_side, row, 0, 1, 6)
        row += 1

        # Controls
        self.btn_calib = QtWidgets.QPushButton("Hiệu chỉnh")
        self.btn_start = QtWidgets.QPushButton("Bắt đầu"); self.btn_start.setEnabled(False)
        self.btn_stop  = QtWidgets.QPushButton("Dừng"); self.btn_stop.setEnabled(False)
        self.btn_sync  = QtWidgets.QPushButton("Đồng bộ FEN (templates)")

        self.btn_calib.clicked.connect(self.on_calibrate)
        self.btn_start.clicked.connect(self.on_start)
        self.btn_stop.clicked.connect(self.on_stop)
        self.btn_sync.clicked.connect(self.on_sync_fen)

        hb = QtWidgets.QHBoxLayout()
        hb.addWidget(self.btn_calib); hb.addWidget(self.btn_start); hb.addWidget(self.btn_stop); hb.addWidget(self.btn_sync)
        grid.addLayout(hb, row, 0, 1, 6)
        row += 1

        # Info row
        self.lbl_last = QtWidgets.QLabel("Last: -")
        self.lbl_depth = QtWidgets.QLabel("Depth: -")
        self.lbl_status = QtWidgets.QLabel("")
        grid.addWidget(self.lbl_last, row, 0, 1, 2)
        grid.addWidget(self.lbl_depth, row, 2, 1, 2)
        grid.addWidget(self.lbl_status, row, 4, 1, 2)
        row += 1

        # Top-N moves table
        self.table = QtWidgets.QTableWidget(3, 4)
        self.table.setHorizontalHeaderLabels(["#", "Move (SAN)", "UCI", "Eval"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        for r in range(3):
            for c in range(4):
                self.table.setItem(r, c, QtWidgets.QTableWidgetItem(""))
        grid.addWidget(self.table, row, 0, 1, 6)
        row += 1

        # FEN
        self.lbl_fen = QtWidgets.QLabel("FEN: -")
        self.lbl_fen.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(self.lbl_fen, row, 0, 1, 6)
        row += 1

        # Advanced panel
        grp_adv = QtWidgets.QGroupBox("Nâng cao (debug)")
        adv = QtWidgets.QGridLayout(grp_adv)
        self.lbl_seldepth = QtWidgets.QLabel("SelDepth: -")
        self.lbl_nodes = QtWidgets.QLabel("Nodes: -")
        self.lbl_nps = QtWidgets.QLabel("NPS: -")
        self.lbl_time = QtWidgets.QLabel("Time: - ms")
        adv.addWidget(self.lbl_seldepth, 0, 0)
        adv.addWidget(self.lbl_nodes, 0, 1)
        adv.addWidget(self.lbl_nps, 0, 2)
        adv.addWidget(self.lbl_time, 0, 3)
        self.txt_pv = QtWidgets.QPlainTextEdit(); self.txt_pv.setPlaceholderText("PV đầy đủ..."); self.txt_pv.setReadOnly(True)
        adv.addWidget(self.txt_pv, 1, 0, 1, 4)
        grid.addWidget(grp_adv, row, 0, 1, 6)
        row += 1

        # Auto-Resync config
        grp_resync = QtWidgets.QGroupBox("Tự động đồng bộ FEN")
        rlay = QtWidgets.QGridLayout(grp_resync)
        self.chk_auto_resync = QtWidgets.QCheckBox("Bật Auto-Resync"); self.chk_auto_resync.setChecked(True)
        self.spin_resync_loops = QtWidgets.QSpinBox(); self.spin_resync_loops.setRange(2, 100); self.spin_resync_loops.setValue(12)
        self.spin_match_thresh = QtWidgets.QDoubleSpinBox(); self.spin_match_thresh.setRange(0.5, 0.99); self.spin_match_thresh.setSingleStep(0.01); self.spin_match_thresh.setValue(0.78)
        self.cb_builtin = QtWidgets.QComboBox(); self.cb_builtin.addItems(["(Không dùng built-in)", "Built-in: Lichess", "Built-in: Chess.com"])
        self.ed_templates = QtWidgets.QLineEdit()
        btn_tmpl = QtWidgets.QPushButton("Chọn thư mục"); btn_tmpl.clicked.connect(self.on_pick_templates)
        self.btn_wizard = QtWidgets.QPushButton("Template Wizard"); self.btn_wizard.clicked.connect(self.on_open_wizard)

        rlay.addWidget(self.chk_auto_resync, 0, 0)
        rlay.addWidget(QtWidgets.QLabel("Mỗi N vòng:"), 0, 1)
        rlay.addWidget(self.spin_resync_loops, 0, 2)
        rlay.addWidget(QtWidgets.QLabel("Ngưỡng match:"), 0, 3)
        rlay.addWidget(self.spin_match_thresh, 0, 4)
        rlay.addWidget(self.btn_wizard, 0, 5)

        rlay.addWidget(QtWidgets.QLabel("Templates:"), 1, 0)
        rlay.addWidget(self.cb_builtin, 1, 1, 1, 2)
        rlay.addWidget(self.ed_templates, 1, 3)
        rlay.addWidget(btn_tmpl, 1, 4)

        grid.addWidget(grp_resync, row, 0, 1, 6)

    def _set_always_on_top(self, on: bool):
        self.cfg.always_on_top = bool(on) if isinstance(on, bool) else self.chk_topmost.isChecked()
        self.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint, self.cfg.always_on_top)
        self.show()

    def on_browse(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Chọn stockfish.exe", "", "Exe (*.exe);;All files (*)")
        if path:
            self.ed_path.setText(path)

    def on_pick_templates(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Chọn thư mục templates")
        if folder:
            self.ed_templates.setText(folder)

    def _resolve_templates_dir(self) -> Optional[str]:
        choice = self.cb_builtin.currentText()
        if choice.startswith("Built-in: Lichess"):
            p = resource_path(os.path.join("assets", "templates", "lichess"))
            return p if os.path.isdir(p) else None
        elif choice.startswith("Built-in: Chess.com"):
            p = resource_path(os.path.join("assets", "templates", "chesscom"))
            return p if os.path.isdir(p) else None
        else:
            p = self.ed_templates.text().strip()
            return p if p and os.path.isdir(p) else None

    def on_calibrate(self):
        dlg = CalibrateDialog(self)
        if dlg.exec():
            res = dlg.get_result()
            if res:
                (x1, y1, x2, y2), white_bottom, screen_idx = res
                screens = QtGui.QGuiApplication.screens()
                qt_screen = screens[screen_idx] if 0 <= screen_idx < len(screens) else None
                self.calib.set_roi(x1, y1, x2, y2,
                                   white_bottom=white_bottom,
                                   qt_screen=qt_screen,
                                   screen_index=screen_idx)
                self.btn_start.setEnabled(True)

    def on_open_wizard(self):
        if not self.calib.is_ready():
            QtWidgets.QMessageBox.warning(self, "Template Wizard", "Bạn cần hiệu chỉnh ROI trước.")
            return
        dlg = TemplateWizardDialog(self.calib.roi, self.calib.white_bottom, self, qt_screen=self.calib.qt_screen)
        dlg.exec()

    def on_start(self):
        self.cfg.stockfish_path = self.ed_path.text().strip()
        self.cfg.search_depth = self.spin_depth.value()
        self.cfg.movetime_ms = self.spin_time.value() if self.chk_use_time.isChecked() else None
        self.cfg.multipv = self.spin_multipv.value()

        if self.rad_white.isChecked(): self.cfg.my_side = "white"
        elif self.rad_black.isChecked(): self.cfg.my_side = "black"
        else: self.cfg.my_side = "both"
        self.cfg.analysis_when_my_turn_only = (self.cfg.my_side != "both")

        self.cfg.auto_resync = self.chk_auto_resync.isChecked()
        self.cfg.resync_every_loops = self.spin_resync_loops.value()
        self.cfg.resync_match_thresh = float(self.spin_match_thresh.value())
        self.cfg.templates_dir = self._resolve_templates_dir()

        try:
            self.analyzer = ChessAnalyzer(self.cfg)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Stockfish", str(e))
            return

        self.worker = Worker(self.cfg, self.analyzer, self.calib)
        self.worker.result_ready.connect(self.on_result)
        self.worker.start()

        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)

    def on_stop(self):
        if self.worker:
            self.worker.stop()
            self.worker.wait(1000)
            self.worker = None
        if self.analyzer:
            self.analyzer.close()
            self.analyzer = None
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)

    def on_sync_fen(self):
        if not self.calib.is_ready():
            QtWidgets.QMessageBox.warning(self, "Sync FEN", "Bạn cần hiệu chỉnh ROI trước.")
            return

        tmpl_dir = self._resolve_templates_dir()
        if not tmpl_dir:
            QtWidgets.QMessageBox.warning(self, "Templates", "Chưa chọn (hoặc không tìm thấy) thư mục templates.")
            return
        tmpls = load_templates(tmpl_dir)
        if len(tmpls) < 12:
            QtWidgets.QMessageBox.warning(self, "Templates", "Thiếu ảnh template (cần đủ 12 quân).")
            return

        # Grab ROI bằng Qt nếu có
        if self.calib.qt_screen is not None:
            grabber = QtScreenGrabber(self.calib.qt_screen)
        else:
            grabber = ScreenGrabber()
        grabber.set_roi(self.calib.roi)
        roi = grabber.grab()
        if roi is None:
            QtWidgets.QMessageBox.warning(self, "Sync FEN", "Không chụp được ROI.")
            return

        placement = get_fen_from_image(roi, tmpls, white_bottom=self.calib.white_bottom, match_thresh=self.cfg.resync_match_thresh)
        if not placement:
            QtWidgets.QMessageBox.warning(self, "Sync FEN", "Không tạo được FEN từ ảnh.")
            return

        if self.analyzer:
            self.analyzer.apply_piece_placement(placement)
            result = self.analyzer.analyse_top()
            result["last_move"] = None
            result["resynced"] = True
            self.on_result(result)
        else:
            QtWidgets.QMessageBox.information(self, "FEN", f"Placement: {placement}")

    def on_result(self, data: Dict):
        lines = data.get("lines", [])
        depth = data.get("depth", "-")
        fen = data.get("fen", "-")
        last = data.get("last_move")
        adv = data.get("advanced", {})
        resynced = data.get("resynced", False)
        my_turn = data.get("my_turn", True)

        self.lbl_last.setText(f"Last: {last if last else '-'}")
        self.lbl_depth.setText(f"Depth: {depth}")
        self.lbl_fen.setText(f"FEN: {fen}")

        if resynced:
            self.lbl_status.setStyleSheet("color: #d9534f;")
            self.lbl_status.setText("Auto-Resync ✓")
        elif not my_turn and self.cfg.analysis_when_my_turn_only:
            self.lbl_status.setStyleSheet("color: #999;")
            self.lbl_status.setText("Đợi đến lượt tôi…")
        else:
            self.lbl_status.setText("")
            self.lbl_status.setStyleSheet("")

        for r in range(3):
            if r < len(lines):
                row = lines[r]
                self.table.item(r, 0).setText(str(r+1))
                self.table.item(r, 1).setText(row.get("san", ""))
                self.table.item(r, 2).setText(row.get("uci", ""))
                self.table.item(r, 3).setText(row.get("score", ""))
            else:
                for c in range(4):
                    self.table.item(r, c).setText("")

        sd = adv.get("seldepth")
        nd = adv.get("nodes")
        nps = adv.get("nps")
        tms = adv.get("time_ms")
        self.lbl_seldepth.setText(f"SelDepth: {sd if sd is not None else '-'}")
        self.lbl_nodes.setText(f"Nodes: {nd if nd is not None else '-'}")
        self.lbl_nps.setText(f"NPS: {nps if nps is not None else '-'}")
        self.lbl_time.setText(f"Time: {tms if tms is not None else '-'} ms")

        pv_lines = []
        for i, row in enumerate(lines):
            prefix = f"[{i+1}] {row.get('score','')}"
            pv = row.get("pv_san") or row.get("pv_uci") or ""
            pv_lines.append(f"{prefix}: {pv}")
        self.txt_pv.setPlainText("\n".join(pv_lines))

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        try:
            self.on_stop()
        finally:
            return super().closeEvent(event)

# ========================= main =========================
def main():
    # Optional: software rendering nếu GPU driver “khó ở”
    # os.environ["QT_OPENGL"] = "software"
    app = QtWidgets.QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()