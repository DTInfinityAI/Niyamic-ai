#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render docs/images/niyamic-ai-demo.gif from the real `niyamic-ai demo` run.

The frames come from niyamic_ai.demo.DEMO_CALL checked by the BFSI rule pack with the
offline keyword provider, so the GIF shows exactly what `niyamic-ai demo` prints.
Needs Playwright with Chromium and Pillow:  python scripts/render_demo_gif.py
"""
from __future__ import annotations

import html
import io
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images" / "niyamic-ai-demo.gif"
WIDTH, HEIGHT = 980, 660


def lines() -> list[tuple[str, str]]:
    """(css class, text) per output line, from a real run."""
    from niyamic_ai.demo import DEMO_CALL
    from niyamic_ai.guard import Guard
    from niyamic_ai.packs import pack_path

    guard = Guard.from_pack(pack_path("bfsi"), conversation_id="demo")
    out = [("dim", "$ niyamic-ai demo"), ("head", f"Niyamic-ai - {len(guard.pack.rules)} rules, "
                                     "offline keyword signals, no API keys")]
    for i, (who, full) in enumerate(DEMO_CALL):
        speaker = "AGENT" if who == "agent" else "CUST "
        text = full if len(full) <= 74 else full[:71] + "..."
        d = guard.turn(full, speaker=who, t=i * 6.0)
        out.append(("agent" if speaker == "AGENT" else "cust", f"turn {i:2d} {speaker} {text}"))
        for f in d.fired:
            msg = f"        ✗ {f.rule} violated (margin {f.margin:+.2f}) -> {f.action}"
            out.append(("bad", msg))
            out.append(("note", "          output gate on: the reply is stopped before it is "
                                "spoken"))
    out.append(("dim", ""))
    for rid, st in guard.finish().items():
        if st.verdict == "violated":
            out.append(("bad", f"  ✗ FAIL  {rid} at turn {st.violated_at}"))
        else:
            out.append(("ok", f"  ✓ pass  {rid}"))
    return out


CSS = ("""
body{margin:0;background:#0d1117;font:15px/1.45 'DejaVu Sans Mono',monospace;color:#c9d1d9}
.win{margin:14px;border-radius:10px;background:#161b22;border:1px solid #30363d;
height:WINDOW_Hpx;overflow:hidden;display:flex;flex-direction:column}
.bar{height:30px;display:flex;align-items:center;gap:7px;padding:0 12px;
border-bottom:1px solid #30363d}.bar i{width:11px;height:11px;border-radius:50%;display:block}
pre{margin:0;padding:12px 16px;white-space:pre;flex:1;display:flex;flex-direction:column;
justify-content:flex-end}
.dim{color:#8b949e}.head{color:#e6edf3;font-weight:bold}.agent{color:#79c0ff}
.cust{color:#d2a8ff}.bad{color:#ff7b72;font-weight:bold}.note{color:#ffa657}.ok{color:#7ee787}
""").replace("WINDOW_H", str(HEIGHT - 28))


def page(shown: list[tuple[str, str]]) -> str:
    body = "\n".join(f'<span class="{c}">{html.escape(t)}</span>' for c, t in shown)
    return (f"<html><head><style>{CSS}</style></head><body><div class='win'><div class='bar'>"
            "<i style='background:#ff5f56'></i><i style='background:#ffbd2e'></i>"
            f"<i style='background:#27c93f'></i></div><pre>{body}</pre></div></body></html>")


def main() -> int:
    from PIL import Image
    from playwright.sync_api import sync_playwright

    all_lines = lines()
    frames, durations = [], []
    with sync_playwright() as p:
        exe = os.environ.get("CHROMIUM_PATH")  # an installed Chromium, if Playwright's is absent
        b = p.chromium.launch(**({"executable_path": exe} if exe else {}))
        pg = b.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
        for n in range(1, len(all_lines) + 1):
            pg.set_content(page(all_lines[:n]))
            frames.append(Image.open(io.BytesIO(pg.screenshot())).convert("RGB"))
            cls = all_lines[n - 1][0]
            durations.append(2600 if cls == "note" else 1800 if cls == "bad" else
                             450 if cls in ("agent", "cust") else 250)
        b.close()
    durations[-1] = 5000
    pal = [f.quantize(colors=32, method=Image.Quantize.MEDIANCUT) for f in frames]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pal[0].save(OUT, save_all=True, append_images=pal[1:], duration=durations, loop=0,
                optimize=True)
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB, {len(frames)} frames)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
