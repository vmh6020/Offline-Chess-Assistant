# template_wizard.py
import os
from typing import Dict, Tuple, List, Optional

import numpy as np
import cv2
import mss
from PyQt6 import QtCore, QtGui, QtWidgets
from PIL import Image
import chess

PIECE_FILENAME = {
    "P": "white_pawn.png",
    "N": "white_knight.png",
    "B": "white_bishop.png",
    "R": "white_rook.png",
    "Q": "white_queen.png",
    "K": "white_king.png",
    "p": "black_pawn.png",
    "n": "black_knight.png",
    "b": "black_bishop.png",
    "r": "black_rook.png",
    "q": "black_queen.png",
    "k": "black_king.png",
}

STARTPOS_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

def median_stack(imgs: List[np.ndarray]) -> np.ndarray:
    if not imgs:
        return None
    stack = np.stack(imgs, axis=0).astype(np.float32)
    med = np.median(stack, axis=0)
    med = np.clip(med, 0, 255).astype(np.uint8)
    return med

def rc_bbox(roi: Tuple[int, int, int, int], r: int, c: int) -> Tuple[int, int, int, int]:
    x1, y1, x2, y2 = roi
    cw = (x2 - x1) / 8.0
    ch = (y2 - y1) / 8.0
    return (int(x1 + c * cw), int(y1 + r * ch), int(x1 + (c + 1) * cw), int(y1 + (r + 1) * ch))

def square_to_rc(sq: chess.Square, white_bottom: bool) -> Tuple[int, int]:
    f = chess.square_file(sq)  # 0..7 for a..h
    r = chess.square_rank(sq)  # 0..7 for 1..8
    if white_bottom:
        rr = 7 - r
        cc = f
    else:
        rr = r
        cc = 7 - f
    return rr, cc

class TemplateWizardDialog(QtWidgets.QDialog):
    def __init__(self, roi: Tuple[int,int,int,int], white_bottom: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Template Wizard - Tạo 12 ảnh quân từ ROI")
        self.setModal(True)
        self.roi = roi
        self.white_bottom = white_bottom
        self.sct = mss.mss()

        lay = QtWidgets.QGridLayout(self)

        self.ed_fen = QtWidgets.QLineEdit(STARTPOS_FEN)
        self.btn_use_start = QtWidgets.QPushButton("Reset FEN = Startpos")
        self.btn_use_start.clicked.connect(lambda: self.ed_fen.setText(STARTPOS_FEN))

        self.ed_outdir = QtWidgets.QLineEdit("")
        self.btn_browse = QtWidgets.QPushButton("Chọn thư mục lưu")
        self.btn_browse.clicked.connect(self.pick_dir)

        self.spin_crop = QtWidgets.QSpinBox()
        self.spin_crop.setRange(0, 20)
        self.spin_crop.setValue(6)
        self.lbl_tip = QtWidgets.QLabel("Crop viền (% mỗi cạnh) để giảm nhiễu viền ô")

        self.btn_generate = QtWidgets.QPushButton("Tạo Templates")
        self.btn_generate.clicked.connect(self.generate)

        lay.addWidget(QtWidgets.QLabel("FEN (mặc định startpos):"), 0, 0, 1, 1)
        lay.addWidget(self.ed_fen, 0, 1, 1, 3)
        lay.addWidget(self.btn_use_start, 0, 4, 1, 1)

        lay.addWidget(QtWidgets.QLabel("Thư mục output:"), 1, 0, 1, 1)
        lay.addWidget(self.ed_outdir, 1, 1, 1, 3)
        lay.addWidget(self.btn_browse, 1, 4, 1, 1)

        lay.addWidget(self.lbl_tip, 2, 0, 1, 3)
        lay.addWidget(QtWidgets.QLabel("Crop viền %:"), 2, 3, 1, 1)
        lay.addWidget(self.spin_crop, 2, 4, 1, 1)

        lay.addWidget(self.btn_generate, 3, 0, 1, 5)

        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Log...")
        lay.addWidget(self.log, 4, 0, 1, 5)

    def pick_dir(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Chọn thư mục output")
        if d:
            self.ed_outdir.setText(d)

    def grab_roi(self) -> Optional[np.ndarray]:
        if not self.roi:
            return None
        x1, y1, x2, y2 = self.roi
        mon = {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}
        shot = self.sct.grab(mon)
        img = np.array(shot)[:, :, :3]  # BGR
        return img

    def generate(self):
        outdir = self.ed_outdir.text().strip()
        if not outdir:
            QtWidgets.QMessageBox.warning(self, "Template Wizard", "Chưa chọn thư mục output.")
            return
        os.makedirs(outdir, exist_ok=True)

        fen = self.ed_fen.text().strip()
        try:
            board = chess.Board(fen)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "FEN", f"FEN không hợp lệ: {e}")
            return

        roi_img = self.grab_roi()
        if roi_img is None:
            QtWidgets.QMessageBox.warning(self, "ROI", "Không chụp được ROI. Hãy hiệu chỉnh trước.")
            return
        H, W = roi_img.shape[:2]

        crop_pct = self.spin_crop.value() / 100.0

        # Gom ảnh theo loại quân
        groups: Dict[str, List[np.ndarray]] = {k: [] for k in PIECE_FILENAME.keys()}
        for sq, piece in board.piece_map().items():
            ch = piece.symbol()  # 'P','p',...
            r, c = square_to_rc(sq, self.white_bottom)
            x1, y1, x2, y2 = rc_bbox(self.roi, r, c)
            # crop an toàn trong ROI (đã ở full screen coords)
            # Nhưng roi_img là ảnh đã cắt; cần cắt theo toạ độ trong roi_img:
            # => chuyển bbox về local
            lx1 = max(0, int((x1 - self.roi[0])))
            ly1 = max(0, int((y1 - self.roi[1])))
            lx2 = min(W, int((x2 - self.roi[0])))
            ly2 = min(H, int((y2 - self.roi[1])))
            cell = roi_img[ly1:ly2, lx1:lx2].copy()
            if cell.size == 0:
                continue
            # crop viền
            chh, cww = cell.shape[:2]
            dx = int(crop_pct * cww)
            dy = int(crop_pct * chh)
            cell = cell[dy:chh - dy, dx:cww - dx]
            if cell.size == 0:
                continue
            # Chuẩn hoá về 128x128 để làm template “chuẩn”
            tmpl = cv2.resize(cell, (128, 128), interpolation=cv2.INTER_AREA)
            groups[ch].append(tmpl)

        saved = 0
        for ch, files in PIECE_FILENAME.items():
            imgs = groups.get(ch, [])
            if not imgs:
                self.log.appendPlainText(f"[WARN] Không thu được ô nào cho {ch}, bỏ qua.")
                continue
            med = median_stack(imgs)
            if med is None:
                continue
            # Lưu file
            out_path = os.path.join(outdir, files)
            try:
                cv2.imencode(".png", med)[1].tofile(out_path)
                self.log.appendPlainText(f"✓ Saved {out_path}")
                saved += 1
            except Exception as e:
                self.log.appendPlainText(f"[ERR] Lưu {out_path} lỗi: {e}")

        if saved >= 10:
            QtWidgets.QMessageBox.information(self, "Template Wizard", f"Đã lưu {saved}/12 template vào:\n{outdir}\nBạn có thể chọn thư mục này trong mục Templates.")
        else:
            QtWidgets.QMessageBox.warning(self, "Template Wizard", f"Lưu {saved}/12 template. Hãy đảm bảo FEN khớp với bàn cờ đang hiển thị (khuyến nghị startpos).")