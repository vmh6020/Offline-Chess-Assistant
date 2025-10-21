# tools/fetch_lichess_templates.py
# Yêu cầu: pip install requests cairosvg (và hệ thống có Cairo)
import os
import requests
import cairosvg

OUT_DIR = os.path.join("assets", "templates", "lichess")
os.makedirs(OUT_DIR, exist_ok=True)

PIECES = {
    "wP": "white_pawn.png",
    "wN": "white_knight.png",
    "wB": "white_bishop.png",
    "wR": "white_rook.png",
    "wQ": "white_queen.png",
    "wK": "white_king.png",
    "bP": "black_pawn.png",
    "bN": "black_knight.png",
    "bB": "black_bishop.png",
    "bR": "black_rook.png",
    "bQ": "black_queen.png",
    "bK": "black_king.png",
}

def fetch_svg(code: str) -> bytes:
    url = f"https://raw.githubusercontent.com/lichess-org/pieces/master/pieces/cburnett/{code}.svg"
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    return r.content

def main():
    for code, fname in PIECES.items():
        svg = fetch_svg(code)
        out_path = os.path.join(OUT_DIR, fname)
        cairosvg.svg2png(bytestring=svg, write_to=out_path, output_width=160, output_height=160, background_color=None)
        print("Saved", out_path)
    print("\nDONE. License: cburnett (CC BY-SA 3.0).")

if __name__ == "__main__":
    main()