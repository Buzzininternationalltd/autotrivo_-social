"""Double-click entry point for the AutoTrivo Social dashboard."""

import os
import sys

# When packaged with PyInstaller, __file__ points inside the temporary extract
# directory. config.json / content / data / logs must live next to the EXE, so
# use the executable's own folder when frozen.
if getattr(sys, "frozen", False):
    ROOT = os.path.dirname(sys.executable)
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))

sys.path.insert(0, ROOT)

from autopost.gui import main  # noqa: E402

if __name__ == "__main__":
    main(ROOT)
