"""Einstieg für PyInstaller (absoluter Import, damit das Paket sauber mitgepackt wird)."""
import multiprocessing

from fretforge.desktop import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
