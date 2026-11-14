"""Create small, clearly synthetic local acceptance assets; no network needed."""
import math
import struct
import wave
from pathlib import Path
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'data'/'test-fixtures'

def make():
    DEST.mkdir(parents=True,exist_ok=True)
    palettes=[('#cd9970','#d8cda8','#526652'),('#ce957e','#adbec5','#466b70'),('#c4b9a4','#8eabb6','#384f55'),('#a58b93','#d6b6a0','#6a6367'),('#abb8b4','#8da9a5','#425e58')]
    for i,(sky,sun,hills) in enumerate(palettes):
        im=Image.new('RGB',(960,540),sky);d=ImageDraw.Draw(im)
        d.ellipse((610,45,785,220),fill=sun)
        d.polygon([(0,320),(160,200+i*18),(350,380),(550,260),(730,370),(960,240),(960,540),(0,540)],fill=hills)
        d.polygon([(0,440),(240,330),(450,450),(680,350),(960,410),(960,540),(0,540)],fill='#253c39')
        d.text((35,35),f'EVANS STUDIO / SYNTHETIC TEST IMAGE {i+1}',fill='#ffffff')
        im.save(DEST/f'scene-{i+1}.jpg',quality=90)
    with wave.open(str(DEST/'test-soundtrack.wav'),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000)
        f.writeframes(b''.join(struct.pack('<h',int(6000*math.sin(2*math.pi*([220,277,330,440][(i//24000)%4])*i/24000))) for i in range(10*24000)))
    return DEST

if __name__=='__main__':print(make())
