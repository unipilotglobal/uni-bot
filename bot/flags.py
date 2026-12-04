"""Simple CSS/SVG flags for common host countries (emoji flags do not render reliably)."""
from __future__ import annotations

H = "h"  # horizontal stripes
V = "v"  # vertical stripes
STRIPES = {
    "DE": (H, ["#000000", "#DD0000", "#FFCE00"]),
    "HU": (H, ["#CE2939", "#FFFFFF", "#477050"]),
    "IT": (V, ["#009246", "#FFFFFF", "#CE2B37"]),
    "FR": (V, ["#0055A4", "#FFFFFF", "#EF4135"]),
    "NL": (H, ["#AE1C28", "#FFFFFF", "#21468B"]),
    "IE": (V, ["#169B62", "#FFFFFF", "#FF883E"]),
    "BE": (V, ["#000000", "#FDDA24", "#EF3340"]),
    "AT": (H, ["#ED2939", "#FFFFFF", "#ED2939"]),
    "PL": (H, ["#FFFFFF", "#DC143C"]),
    "RU": (H, ["#FFFFFF", "#0039A6", "#D52B1E"]),
    "RO": (V, ["#002B7F", "#FCD116", "#CE1126"]),
    "TH": (H, ["#A51931", "#F4F5F8", "#2D2A4A", "#2D2A4A", "#F4F5F8", "#A51931"]),
}


def flag_html(code: str, w: int = 120, h: int = 80) -> str:
    code = (code or "").upper()
    box = f"width:{w}px;height:{h}px;border-radius:10px;overflow:hidden;box-shadow:0 0 0 3px rgba(255,255,255,.9);flex:none"
    if code in STRIPES:
        d, cols = STRIPES[code]
        direction = "column" if d == H else "row"
        parts = "".join(f'<span style="flex:1;background:{c}"></span>' for c in cols)
        return f'<div class="flag" style="{box};display:flex;flex-direction:{direction}">{parts}</div>'
    svg = {
        "JP": '<rect width="3" height="2" fill="#fff"/><circle cx="1.5" cy="1" r=".6" fill="#BC002D"/>',
        "TR": '<rect width="3" height="2" fill="#E30A17"/><circle cx="1.15" cy="1" r=".5" fill="#fff"/><circle cx="1.27" cy="1" r=".4" fill="#E30A17"/><polygon points="1.85,1 1.62,1.08 1.76,.88 1.76,1.12 1.62,.92" fill="#fff"/>',
        "CN": '<rect width="3" height="2" fill="#DE2910"/><polygon points=".5,.25 .58,.5 .84,.5 .63,.65 .71,.9 .5,.75 .29,.9 .37,.65 .16,.5 .42,.5" fill="#FFDE00"/>',
        "SE": '<rect width="3" height="2" fill="#006AA7"/><rect x=".9" width=".35" height="2" fill="#FECC00"/><rect y=".82" width="3" height=".36" fill="#FECC00"/>',
        "CH": '<rect width="3" height="2" fill="#D52B1E"/><rect x="1.35" y=".45" width=".3" height="1.1" fill="#fff"/><rect x=".95" y=".85" width="1.1" height=".3" fill="#fff"/>',
        "KR": '<rect width="3" height="2" fill="#fff"/><circle cx="1.5" cy="1" r=".5" fill="#CD2E3A"/><path d="M1 1a.5.5 0 0 0 1 0a.25.25 0 0 0-.5 0a.25.25 0 0 1-.5 0" fill="#0047A0"/>',
        "US": '<rect width="3" height="2" fill="#fff"/><rect y="0.0000" width="3" height="0.1538" fill="#B22234"/><rect y="0.3077" width="3" height="0.1538" fill="#B22234"/><rect y="0.6154" width="3" height="0.1538" fill="#B22234"/><rect y="0.9231" width="3" height="0.1538" fill="#B22234"/><rect y="1.2308" width="3" height="0.1538" fill="#B22234"/><rect y="1.5385" width="3" height="0.1538" fill="#B22234"/><rect y="1.8462" width="3" height="0.1538" fill="#B22234"/><rect width="1.2" height="1.0769" fill="#3C3B6E"/><circle cx="0.100" cy="0.090" r=".03" fill="#fff"/><circle cx="0.220" cy="0.090" r=".03" fill="#fff"/><circle cx="0.340" cy="0.090" r=".03" fill="#fff"/><circle cx="0.460" cy="0.090" r=".03" fill="#fff"/><circle cx="0.580" cy="0.090" r=".03" fill="#fff"/><circle cx="0.700" cy="0.090" r=".03" fill="#fff"/><circle cx="0.160" cy="0.210" r=".03" fill="#fff"/><circle cx="0.280" cy="0.210" r=".03" fill="#fff"/><circle cx="0.400" cy="0.210" r=".03" fill="#fff"/><circle cx="0.520" cy="0.210" r=".03" fill="#fff"/><circle cx="0.640" cy="0.210" r=".03" fill="#fff"/><circle cx="0.100" cy="0.330" r=".03" fill="#fff"/><circle cx="0.220" cy="0.330" r=".03" fill="#fff"/><circle cx="0.340" cy="0.330" r=".03" fill="#fff"/><circle cx="0.460" cy="0.330" r=".03" fill="#fff"/><circle cx="0.580" cy="0.330" r=".03" fill="#fff"/><circle cx="0.700" cy="0.330" r=".03" fill="#fff"/><circle cx="0.160" cy="0.450" r=".03" fill="#fff"/><circle cx="0.280" cy="0.450" r=".03" fill="#fff"/><circle cx="0.400" cy="0.450" r=".03" fill="#fff"/><circle cx="0.520" cy="0.450" r=".03" fill="#fff"/><circle cx="0.640" cy="0.450" r=".03" fill="#fff"/><circle cx="0.100" cy="0.570" r=".03" fill="#fff"/><circle cx="0.220" cy="0.570" r=".03" fill="#fff"/><circle cx="0.340" cy="0.570" r=".03" fill="#fff"/><circle cx="0.460" cy="0.570" r=".03" fill="#fff"/><circle cx="0.580" cy="0.570" r=".03" fill="#fff"/><circle cx="0.700" cy="0.570" r=".03" fill="#fff"/><circle cx="0.160" cy="0.690" r=".03" fill="#fff"/><circle cx="0.280" cy="0.690" r=".03" fill="#fff"/><circle cx="0.400" cy="0.690" r=".03" fill="#fff"/><circle cx="0.520" cy="0.690" r=".03" fill="#fff"/><circle cx="0.640" cy="0.690" r=".03" fill="#fff"/><circle cx="0.100" cy="0.810" r=".03" fill="#fff"/><circle cx="0.220" cy="0.810" r=".03" fill="#fff"/><circle cx="0.340" cy="0.810" r=".03" fill="#fff"/><circle cx="0.460" cy="0.810" r=".03" fill="#fff"/><circle cx="0.580" cy="0.810" r=".03" fill="#fff"/><circle cx="0.700" cy="0.810" r=".03" fill="#fff"/><circle cx="0.160" cy="0.930" r=".03" fill="#fff"/><circle cx="0.280" cy="0.930" r=".03" fill="#fff"/><circle cx="0.400" cy="0.930" r=".03" fill="#fff"/><circle cx="0.520" cy="0.930" r=".03" fill="#fff"/><circle cx="0.640" cy="0.930" r=".03" fill="#fff"/><circle cx="0.100" cy="1.050" r=".03" fill="#fff"/><circle cx="0.220" cy="1.050" r=".03" fill="#fff"/><circle cx="0.340" cy="1.050" r=".03" fill="#fff"/><circle cx="0.460" cy="1.050" r=".03" fill="#fff"/><circle cx="0.580" cy="1.050" r=".03" fill="#fff"/><circle cx="0.700" cy="1.050" r=".03" fill="#fff"/>',
        "GB": '<rect width="3" height="2" fill="#012169"/><path d="M0,0 3,2 M3,0 0,2" stroke="#fff" stroke-width=".4"/><path d="M0,0 3,2 M3,0 0,2" stroke="#C8102E" stroke-width=".13"/><path d="M1.5,0 V2 M0,1 H3" stroke="#fff" stroke-width=".66"/><path d="M1.5,0 V2 M0,1 H3" stroke="#C8102E" stroke-width=".4"/>',
        "AU": '<rect width="3" height="2" fill="#012169"/><svg width="1.5" height="1" viewBox="0 0 3 2"><rect width="3" height="2" fill="#012169"/><path d="M0,0 3,2 M3,0 0,2" stroke="#fff" stroke-width=".4"/><path d="M0,0 3,2 M3,0 0,2" stroke="#C8102E" stroke-width=".13"/><path d="M1.5,0 V2 M0,1 H3" stroke="#fff" stroke-width=".66"/><path d="M1.5,0 V2 M0,1 H3" stroke="#C8102E" stroke-width=".4"/></svg><circle cx=".75" cy="1.5" r=".16" fill="#fff"/><circle cx="2.25" cy="0.4" r=".07" fill="#fff"/><circle cx="1.9" cy="0.95" r=".07" fill="#fff"/><circle cx="2.55" cy="0.85" r=".07" fill="#fff"/><circle cx="2.25" cy="1.65" r=".07" fill="#fff"/><circle cx="2.4" cy="1.15" r=".07" fill="#fff"/>',
        "CA": '<rect width="3" height="2" fill="#fff"/><rect width=".75" height="2" fill="#D52B1E"/><rect x="2.25" width=".75" height="2" fill="#D52B1E"/><polygon points="1.5,.45 1.62,.75 1.85,.68 1.75,1.05 1.95,1.15 1.55,1.25 1.55,1.5 1.45,1.5 1.45,1.25 1.05,1.15 1.25,1.05 1.15,.68 1.38,.75" fill="#D52B1E"/>',
        "SA": '<rect width="3" height="2" fill="#006C35"/><rect x=".8" y="1.25" width="1.4" height=".08" fill="#fff"/>',
        "EU": '<rect width="3" height="2" fill="#003399"/>' + "".join(
            f'<circle cx="{1.5 + 0.62 * __import__("math").cos(i * 0.5236):.3f}" cy="{1 + 0.62 * __import__("math").sin(i * 0.5236):.3f}" r=".07" fill="#FFCC00"/>'
            for i in range(12)),
    }.get(code)
    if svg:
        return f'<div class="flag" style="{box}"><svg width="{w}" height="{h}" viewBox="0 0 3 2" preserveAspectRatio="none">{svg}</svg></div>'
    label = code or "★"
    return (f'<div class="flag" style="{box};display:flex;align-items:center;justify-content:center;'
            f'background:#F2B53B;color:#13254D;font:800 {int(h*0.42)}px \'Anek Bangla\'">{label}</div>')
