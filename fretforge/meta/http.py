"""Gemeinsame HTTP-Einstellungen für externe Dienste."""

import os

from .. import __version__

# MusicBrainz verlangt einen aussagekräftigen User-Agent. Eine Kontaktadresse kann über
# FRETFORGE_CONTACT ergänzt werden (z. B. eine E-Mail oder Projekt-URL).
_contact = os.environ.get("FRETFORGE_CONTACT", "").strip()
USER_AGENT = f"FretForge/{__version__}" + (f" ( {_contact} )" if _contact else "")
