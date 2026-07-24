"""Entry point: run with `python main.py` (inside the venv).

Launches the redesigned pywebview-based UI (webapp/). The original Tkinter
app (app/gui.py) is untouched and still fully functional -- run it directly
via `python -c "from app.gui import main; main()"` if ever needed -- but is
no longer the default entry point as of v2.0.0.
"""
from webapp.main import main

if __name__ == "__main__":
    main()
