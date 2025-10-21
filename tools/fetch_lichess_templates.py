import os, requests, cairosvg
OUT = os.path.join('assets','templates','lichess')
os.makedirs(OUT, exist_ok=True)
PIECES = {
 'wP':'white_pawn.png','wN':'white_knight.png','wB':'white_bishop.png',
 'wR':'white_rook.png','wQ':'white_queen.png','wK':'white_king.png',
 'bP':'black_pawn.png','bN':'black_knight.png','bB':'black_bishop.png',
 'bR':'black_rook.png','bQ':'black_queen.png','bK':'black_king.png'}
def fetch(code):
  u=f'https://raw.githubusercontent.com/lichess-org/pieces/master/pieces/cburnett/{code}.svg'
  r=requests.get(u,timeout=20); r.raise_for_status(); return r.content
def main():
  for code,fname in PIECES.items():
    svg=fetch(code); out=os.path.join(OUT,fname)
    cairosvg.svg2png(bytestring=svg, write_to=out, output_width=160, output_height=160, background_color=None)
    print('Saved', out)
  print('DONE. CC BY-SA 3.0 (Cburnett).')
if __name__=='__main__': main()
