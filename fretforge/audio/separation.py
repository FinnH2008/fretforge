"""Stem-Trennung mit Demucs (htdemucs_6s: drums, bass, other, vocals, guitar, piano).

Demucs ist optional. Fehlt es, wird mit einer einfachen Harmonisch/Perkussiv-Trennung
(HPSS) gearbeitet – das funktioniert, ist aber für Gitarrencharts deutlich ungenauer.
"""

from __future__ import annotations

import functools
import logging
import os
import threading
from dataclasses import dataclass, field

import numpy as np

from .io import SAMPLE_RATE

log = logging.getLogger(__name__)

DEMUCS_MODEL = "htdemucs_6s"


@dataclass
class Stems:
    mix: np.ndarray  # (2, n)
    stems: dict[str, np.ndarray] = field(default_factory=dict)  # Name -> (2, n)
    separated: bool = False  # True = echte Demucs-Trennung

    def mono(self, name: str) -> np.ndarray:
        src = self.mix if name == "mix" else self.stems[name]
        return src.mean(axis=0)

    def has(self, name: str) -> bool:
        return name == "mix" or name in self.stems


def demucs_available() -> bool:
    try:
        import demucs.apply  # noqa: F401
        import demucs.pretrained  # noqa: F401
        import torch  # noqa: F401
        return True
    except Exception:
        return False


def _device() -> str:
    import torch

    if os.environ.get("FRETFORGE_DEVICE", "").lower() == "cpu":  # Grafikkarte bewusst nicht nutzen
        return "cpu"
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


@functools.lru_cache(maxsize=1)
def device_info() -> dict:
    """Womit getrennt wird – für die Anzeige in der Oberfläche."""
    if not demucs_available():
        return {"device": "none", "name": ""}
    import torch

    dev = _device()
    if dev == "cuda":
        return {"device": "cuda", "name": torch.cuda.get_device_name(0)}
    if dev == "mps":
        return {"device": "mps", "name": "Apple GPU"}
    return {"device": "cpu", "name": "Prozessor",
            "cuda_build": torch.version.cuda is not None}  # GPU-Version installiert, aber keine Karte gefunden


class _ProgressTqdm:
    """Meldet den Fortschritt einer Trennung weiter.

    Demucs zerlegt den Song in Abschnitte und zeigt den Fortschritt sonst nur auf der Konsole an.
    Bei mehreren Modellen (Bag of Models) läuft die Schleife einmal je Modell.
    """

    def __init__(self, callback, n_models: int):
        self.callback = callback
        self.n_models = max(1, n_models)
        self.round = 0

    def tqdm(self, iterable, **_):
        items = list(iterable)
        total = max(1, len(items))
        r = self.round
        self.round += 1
        for i, item in enumerate(items):
            yield item
            self.callback(min(1.0, (min(r, self.n_models - 1) + (i + 1) / total) / self.n_models))


_local = threading.local()  # Fortschritts-Rückruf des Auftrags, der in diesem Thread gerade trennt
_install_lock = threading.Lock()


class _Dispatch:
    """Steht dauerhaft anstelle von demucs.apply.tqdm und leitet je Thread an den richtigen Auftrag weiter,
    damit mehrere Trennungen gleichzeitig laufen können, ohne sich den Fortschritt zu überschreiben."""

    def __init__(self, original):
        self.original = original

    def tqdm(self, iterable, **kw):
        cb = getattr(_local, "cb", None)
        if cb is None:
            return self.original.tqdm(iterable, **kw)
        return cb.tqdm(iterable, **kw)


def _install_dispatch() -> None:
    import demucs.apply as dapply

    with _install_lock:
        if not isinstance(dapply.tqdm, _Dispatch):
            dapply.tqdm = _Dispatch(dapply.tqdm)


def separate_demucs(mix: np.ndarray, progress=None) -> dict[str, np.ndarray]:
    import torch
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    model = get_model(DEMUCS_MODEL)
    model.eval()
    if model.samplerate != SAMPLE_RATE:
        raise RuntimeError("Unerwartete Demucs-Samplerate")
    wav = torch.from_numpy(np.ascontiguousarray(mix)).float()
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    wav = (wav - mean) / std
    device = _device()

    def run(dev):
        n_models = len(getattr(model, "models", [model]))
        _install_dispatch()
        _local.cb = _ProgressTqdm(progress, n_models) if progress is not None else None
        try:
            with torch.no_grad():
                return apply_model(model, wav[None], device=dev, shifts=1, split=True, overlap=0.25,
                                   progress=progress is not None, num_workers=0)[0]
        finally:
            _local.cb = None

    try:
        out = run(device)
    except RuntimeError as e:  # z. B. zu wenig Grafikspeicher: dann eben auf dem Prozessor
        if device == "cpu":
            raise
        log.warning("Trennung auf %s fehlgeschlagen (%s), weiter auf dem Prozessor", device, e)
        if device == "cuda":
            torch.cuda.empty_cache()
        model.cpu()
        out = run("cpu")
    out = out * std + mean
    return {name: out[i].cpu().numpy().astype(np.float32) for i, name in enumerate(model.sources)}


def separate_hpss(mix: np.ndarray) -> dict[str, np.ndarray]:
    import librosa

    harm, perc = [], []
    for ch in mix:
        stft = librosa.stft(ch, n_fft=2048, hop_length=512)
        h, p = librosa.decompose.hpss(stft, margin=2.0)
        harm.append(librosa.istft(h, hop_length=512, length=ch.shape[0]))
        perc.append(librosa.istft(p, hop_length=512, length=ch.shape[0]))
    return {"harmonic": np.array(harm, dtype=np.float32), "percussive": np.array(perc, dtype=np.float32)}


def separate(mix: np.ndarray, use_demucs: bool = True, progress=None) -> Stems:
    """progress(frac) wird während der Demucs-Trennung mit 0..1 aufgerufen."""
    if use_demucs and demucs_available():
        try:
            return Stems(mix=mix, stems=separate_demucs(mix, progress=progress), separated=True)
        except Exception as exc:  # z. B. Modell nicht ladbar (offline)
            log.warning("Demucs-Trennung fehlgeschlagen, nutze HPSS: %s", exc)
    return Stems(mix=mix, stems=separate_hpss(mix), separated=False)
