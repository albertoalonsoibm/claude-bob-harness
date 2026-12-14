"""Traduce al español los rótulos fijos de la leyenda del SVG y vuelve a exportar PNG y PDF."""
import subprocess, sys
from pathlib import Path
svg = Path(sys.argv[1]); t = svg.read_text()
for a, b in [(">Legend<", ">Leyenda<"), (">Blocks<", ">Bloques<"), (">Connections<", ">Conexiones<"),
             (">Containers<", ">Contenedores<"),
             (">Visual style follows the public IBM Design Language and Carbon guidance. Independent implementation, not an official IBM template.<",
              ">Estilo visual inspirado en IBM Design Language y Carbon. Implementación independiente, no es una plantilla oficial de IBM.<")]:
    t = t.replace(a, b)
svg.write_text(t)
subprocess.run([sys.executable, sys.argv[2], "export", str(svg)], check=True, capture_output=True)
