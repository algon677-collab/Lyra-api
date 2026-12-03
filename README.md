# Lyra — Render Ready API Bundle

100% pure Python 3 (zero external `pip` dependencies). Includes `mem.py`, `aphex.py`, `eason.py`, `net.py`, `media.py`, `omni.py`, `draw.py`, `tools.py`, `guard.py`, `pack.py`, `api.py`, `Procfile`, and `render.yaml`.

## Deploy on Render
1. Extract this `.zip` into a folder or GitHub repository.
2. On Render, create a **Web Service** (or use `render.yaml`) with:
   - Build Command: `python3 pack.py`
   - Start Command: `python3 api.py`
3. Set `LYRA_ADMIN_KEY=sk-lyra-your-key` under **Environment** (optional; otherwise a master key is generated once and printed in the deploy/boot logs).
