"""Quitar fondo: validación de imágenes, métodos de segmentación y comprobación de calidad del resultado.

Sin red, sin shell y sin BD (la cola y el almacenamiento están en bgremove.py).
Métodos:
  · IA (ONNX Runtime en CPU): u2netp (rápido), silueta (equilibrado) e isnet-general-use (mejores bordes).
  · color: fondos lisos; se parte del color de los bordes y se borra lo conectado a ellos.
  · auto: prueba varios y se queda con el que mejor pasa la comprobación.
"""
from __future__ import annotations

import hashlib
import io
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError
from scipy import ndimage as ndi

RESAMPLE = Image.Resampling.LANCZOS
FORMATS = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}
EDGES = ("natural", "nitido", "duro")
METHODS = ("auto", "u2netp", "silueta", "isnet-general-use", "color")


class ImageRejected(ValueError):
    """La imagen no es válida o no se admite (se responde 4xx, no se guarda nada)."""


class MethodUnavailable(RuntimeError):
    """El método elegido no se puede usar ahora (p. ej. falta el modelo)."""


# ---------------------------------------------------------------- imagen de entrada
def sniff(data: bytes) -> str | None:
    """Tipo real por los primeros bytes: png, jpeg, webp o None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def open_image(data: bytes, max_pixels: int) -> tuple[Image.Image, str]:
    """Valida y abre: tipo por magic bytes, tamaño por cabecera (antes de decodificar) y fotograma único con EXIF aplicado."""
    kind = sniff(data)
    if kind is None:
        raise ImageRejected("formato no admitido: usa PNG, JPEG o WebP")
    try:
        im = Image.open(io.BytesIO(data))
        w, h = im.size
        if w < 8 or h < 8:
            raise ImageRejected("la imagen es demasiado pequeña")
        if w * h > max_pixels:
            raise ImageRejected(f"la imagen es demasiado grande ({w}×{h}; máx. {max_pixels / 1e6:.0f} megapíxeles)")
        im.seek(0)
        im.load()
    except ImageRejected:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError, EOFError) as exc:
        raise ImageRejected(f"no se puede leer la imagen (¿está dañada?): {type(exc).__name__}") from None
    im = ImageOps.exif_transpose(im)
    return im, kind


def split_alpha(im: Image.Image) -> tuple[Image.Image, np.ndarray | None]:
    """RGB para procesar y, si la imagen ya tenía transparencia real, su canal alfa (para conservarla)."""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        a = np.asarray(rgba.getchannel("A"))
        rgb = Image.new("RGB", rgba.size, (255, 255, 255))
        rgb.paste(rgba, mask=rgba.getchannel("A"))
        return rgb, (a if a.min() < 250 else None)
    return im.convert("RGB"), None


# ---------------------------------------------------------------- modelos ONNX
@dataclass(frozen=True)
class ModelSpec:
    name: str
    label: str
    url: str
    sha256: str
    size: int
    side: int
    mean: tuple[float, float, float]
    std: tuple[float, float, float]


_REL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0"
_IMN = (0.485, 0.456, 0.406)
MODELS: dict[str, ModelSpec] = {m.name: m for m in (
    ModelSpec("u2netp", "Rápido", f"{_REL}/u2netp.onnx", "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8", 4574861, 320, _IMN, (0.229, 0.224, 0.225)),
    ModelSpec("silueta", "Equilibrado", f"{_REL}/silueta.onnx", "75da6c8d2f8096ec743d071951be73b4a8bc7b3e51d9a6625d63644f90ffeedb", 44173029, 320, _IMN, (0.229, 0.224, 0.225)),
    ModelSpec("isnet-general-use", "Calidad", f"{_REL}/isnet-general-use.onnx", "60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a", 178648008, 1024, _IMN, (1.0, 1.0, 1.0)),
)}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Sessions:
    """Una sola sesión ONNX en memoria a la vez (el contenedor tiene poca RAM); se descarga tras un rato sin uso."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._name: str | None = None
        self._sess = None
        self._last = 0.0

    def get(self, spec: ModelSpec, models_dir: Path):
        path = models_dir / f"{spec.name}.onnx"
        if not path.is_file() or path.stat().st_size != spec.size:
            raise MethodUnavailable(f"el modelo «{spec.name}» no está instalado")
        with self._lock:
            if self._name != spec.name:
                self._sess = None
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.intra_op_num_threads = 2
                opts.inter_op_num_threads = 1
                opts.enable_cpu_mem_arena = False
                opts.enable_mem_pattern = False
                opts.log_severity_level = 3
                self._sess = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
                self._name = spec.name
            self._last = time.monotonic()
            return self._sess

    def run(self, spec: ModelSpec, models_dir: Path, x: np.ndarray) -> np.ndarray:
        sess = self.get(spec, models_dir)
        with self._lock:                       # una inferencia a la vez
            self._last = time.monotonic()
            return sess.run(None, {sess.get_inputs()[0].name: x})[0]

    def evict_idle(self, seconds: float = 120.0) -> bool:
        with self._lock:
            if self._sess is not None and time.monotonic() - self._last > seconds:
                self._sess, self._name = None, None
                return True
        return False


SESSIONS = Sessions()


def predict_alpha(rgb: Image.Image, spec: ModelSpec, models_dir: Path) -> np.ndarray:
    """Probabilidad de primer plano (0..1) del tamaño de la imagen original."""
    small = np.asarray(rgb.resize((spec.side, spec.side), RESAMPLE), dtype=np.float32)
    small = small / max(float(small.max()), 1e-6)
    small = (small - np.array(spec.mean, dtype=np.float32)) / np.array(spec.std, dtype=np.float32)
    x = np.ascontiguousarray(small.transpose(2, 0, 1)[None], dtype=np.float32)
    pred = SESSIONS.run(spec, models_dir, x)[0, 0]
    lo, hi = float(pred.min()), float(pred.max())
    pred = (pred - lo) / (hi - lo + 1e-8)
    mask = Image.fromarray((pred * 255).astype(np.uint8)).resize(rgb.size, RESAMPLE)
    return np.asarray(mask, dtype=np.float32) / 255.0


# ---------------------------------------------------------------- método por color
def border_pixels(a: np.ndarray, frac: float = 0.02) -> np.ndarray:
    h, w = a.shape[:2]
    b = max(2, int(min(h, w) * frac))
    return np.concatenate([a[:b].reshape(-1, a.shape[2]), a[-b:].reshape(-1, a.shape[2]), a[:, :b].reshape(-1, a.shape[2]), a[:, -b:].reshape(-1, a.shape[2])])


def border_uniformity(rgb: Image.Image, tol: float = 32.0) -> tuple[np.ndarray, float]:
    """Color típico del borde y fracción del borde que se parece a él (1.0 = fondo liso)."""
    small = rgb if max(rgb.size) <= 512 else rgb.resize((max(8, rgb.width * 512 // max(rgb.size)), max(8, rgb.height * 512 // max(rgb.size))), Image.Resampling.BOX)
    b = border_pixels(np.asarray(small, dtype=np.float32))
    bg = np.median(b, axis=0)
    return bg, float((np.sqrt(((b - bg) ** 2).sum(1)) <= tol).mean())


def color_alpha(rgb: Image.Image, tol: float = 32.0, work_side: int = 2048) -> np.ndarray:
    """Alfa (0..1) borrando lo parecido al color del borde y conectado con el borde. Se calcula a ≤2048 px y se reescala."""
    scale = min(1.0, work_side / max(rgb.size))
    im = rgb if scale == 1.0 else rgb.resize((max(8, round(rgb.width * scale)), max(8, round(rgb.height * scale))), RESAMPLE)
    a = np.asarray(im, dtype=np.float32)
    bg = np.median(border_pixels(a), axis=0)
    dist = np.sqrt(((a - bg) ** 2).sum(2))
    lab, _ = ndi.label(dist <= tol)
    edge_labels = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    edge_labels = edge_labels[edge_labels > 0]
    bgmask = np.isin(lab, edge_labels)
    alpha = (~bgmask).astype(np.float32)
    band = ndi.binary_dilation(bgmask, iterations=2) & ~bgmask                  # borde suave: de «casi fondo» a sujeto
    alpha[band] = np.clip((dist[band] - tol) / (tol * 0.6 + 1e-6), 0.0, 1.0)
    alpha = ndi.gaussian_filter(alpha, sigma=0.8)
    if scale != 1.0:
        alpha = np.asarray(Image.fromarray((alpha * 255).astype(np.uint8)).resize(rgb.size, RESAMPLE), dtype=np.float32) / 255.0
    return alpha


# ---------------------------------------------------------------- limpieza de la máscara
def shape_edge(alpha: np.ndarray, edge: str) -> np.ndarray:
    if edge == "nitido":
        return np.clip((alpha - 0.25) / 0.5, 0.0, 1.0)
    if edge == "duro":
        return ndi.gaussian_filter((alpha >= 0.5).astype(np.float32), sigma=0.7)
    return alpha


def remove_islands(alpha: np.ndarray, min_frac: float = 0.002) -> tuple[np.ndarray, int]:
    """Quita motas sueltas: componentes del primer plano menores que min_frac del área total del sujeto. Devuelve (alfa, nº quitadas)."""
    fg = alpha > 0.5
    if not fg.any():
        return alpha, 0
    lab, n = ndi.label(fg)
    if n <= 1:
        return alpha, 0
    sizes = ndi.sum(fg, lab, index=np.arange(1, n + 1))
    keep = sizes >= max(8.0, min_frac * float(sizes.sum()))
    keep[int(np.argmax(sizes))] = True
    kept = np.concatenate([[False], keep])
    drop = (lab > 0) & ~kept[lab]
    if not drop.any():
        return alpha, 0
    kept_fg = fg & ~drop
    out = alpha.copy()
    out[ndi.binary_dilation(drop, iterations=2) & ~kept_fg] = 0.0           # la mota y su borde suave; el sujeto principal no se toca
    return out, int((~keep).sum())


# ---------------------------------------------------------------- comprobación del resultado
def _small(a: np.ndarray, side: int = 512) -> np.ndarray:
    h, w = a.shape[:2]
    k = max(h, w) / side
    if k <= 1:
        return a
    return np.asarray(Image.fromarray(a).resize((max(8, round(w / k)), max(8, round(h / k))), Image.Resampling.BOX))


STRENGTH = {"color": 0, "u2netp": 1, "silueta": 2, "isnet-general-use": 3}


def assess(alpha: np.ndarray, rgb: Image.Image, method: str, ref: np.ndarray | None = None, ref_name: str = "") -> dict:
    """Comprueba que el fondo ha desaparecido de verdad. Devuelve {score, status, checks[], stats}.

    status: «ok» (todo bien), «revisar» (avisos: mira el resultado) o «fallo» (no se puede dar por bueno)."""
    A = _small((np.clip(alpha, 0, 1) * 255).astype(np.uint8))
    R = np.asarray(rgb.resize((A.shape[1], A.shape[0]), Image.Resampling.BOX), dtype=np.float32)
    total = A.size
    transparent = float((A < 13).sum()) / total * 100
    opaque = float((A > 242).sum()) / total * 100
    semi = 100 - transparent - opaque
    checks: list[dict] = []

    def add(name: str, level: str, detail: str) -> None:
        checks.append({"name": name, "level": level, "detail": detail})   # level: ok | warn | fail

    # 1) ¿se ha quitado algo? ¿queda sujeto?
    if transparent < 1.0:
        add("Fondo quitado", "fail", f"solo el {transparent:.1f} % de la imagen es transparente: casi no se ha quitado nada")
    else:
        add("Fondo quitado", "ok", f"{transparent:.0f} % de la imagen es transparente")
    if opaque < 1.0:
        add("Sujeto conservado", "fail", f"solo queda el {opaque:.1f} % opaco: se ha borrado casi todo")
    elif opaque < 3.0:
        add("Sujeto conservado", "warn", f"el sujeto ocupa solo el {opaque:.1f} % de la imagen")
    else:
        add("Sujeto conservado", "ok", f"{opaque:.0f} % de la imagen es sujeto")

    fgm = A > 128
    h, w = A.shape
    ring = max(2, int(min(h, w) * 0.02))
    sides = {"arriba": fgm[:ring].mean(), "abajo": fgm[-ring:].mean(), "izquierda": fgm[:, :ring].mean(), "derecha": fgm[:, -ring:].mean()}
    # 2) borde: un fondo residual suele tocar los cuatro lados de la imagen
    full = [k for k, v in sides.items() if v > 0.6]
    if len(full) == 4:
        add("Bordes de la imagen", "fail", "el sujeto toca los cuatro bordes casi por completo: el fondo probablemente sigue ahí")
    elif len(full) == 3:
        add("Bordes de la imagen", "warn", f"el sujeto ocupa casi todo el borde ({', '.join(full)}): revisa que no quede fondo")
    else:
        add("Bordes de la imagen", "ok", "el borde de la imagen está mayormente despejado" if not full else f"el sujeto sale por {', '.join(full)} (recortado), es normal")

    # 3) piezas sueltas
    if fgm.any():
        lab, n = ndi.label(fgm)
        sizes = ndi.sum(fgm, lab, index=np.arange(1, n + 1)) if n else np.array([0.0])
        main = float(sizes.max()) / max(float(sizes.sum()), 1.0)
        pieces = int((sizes >= 0.01 * float(sizes.sum())).sum())
        if n > 1 and main < 0.85:
            add("Piezas sueltas", "warn", f"el sujeto está partido en {pieces} piezas grandes (la mayor es el {main * 100:.0f} %)")
        else:
            add("Piezas sueltas", "ok", "un único sujeto continuo" if pieces <= 1 else f"{pieces} piezas, la principal es el {main * 100:.0f} %")
        # 4) huecos transparentes dentro del sujeto
        filled = ndi.binary_fill_holes(fgm)
        holes = float((filled & ~fgm).sum()) / max(float(filled.sum()), 1.0) * 100
        if holes > 12:
            add("Huecos internos", "warn", f"el {holes:.0f} % del sujeto son huecos transparentes (¿se ha comido parte del sujeto?)")
        else:
            add("Huecos internos", "ok", f"{holes:.1f} % de huecos dentro del sujeto")
        # 5) halo: el borde conserva el color del fondo
        bg = np.median(border_pixels(R), axis=0)
        inner = fgm & ndi.binary_dilation(A < 128, iterations=2)
        core = ndi.binary_erosion(fgm, iterations=6)
        if inner.sum() > 60 and core.sum() > 60:
            d_edge = float(np.sqrt(((R[inner] - bg) ** 2).sum(1)).mean())
            d_core = float(np.sqrt(((R[core] - bg) ** 2).sum(1)).mean())
            if d_edge < 0.5 * d_core and d_edge < 45:
                add("Halo en los bordes", "warn", "los bordes del sujeto conservan el color del fondo (se ve un contorno)")
            else:
                add("Halo en los bordes", "ok", "sin contorno del color del fondo")
    # 6) máscara difusa
    if semi > 15:
        add("Nitidez de los bordes", "warn", f"el {semi:.0f} % de la imagen es semitransparente: la máscara es muy difusa")
    else:
        add("Nitidez de los bordes", "ok", f"{semi:.1f} % semitransparente")
    # 7) específico del método por color
    if method == "color":
        _, uni = border_uniformity(rgb)
        if uni < 0.85:
            add("Fondo uniforme", "warn", f"solo el {uni * 100:.0f} % del borde es del mismo color: este método falla con fondos que no son lisos")
        else:
            add("Fondo uniforme", "ok", f"{uni * 100:.0f} % del borde es del mismo color")

    # 8) segunda opinión: acuerdo con la máscara de otro método. Solo penaliza si el otro método es igual o más potente
    if ref is not None and ref_name:
        R8 = _small((np.clip(ref, 0, 1) * 255).astype(np.uint8))
        a, b = fgm, R8 > 128
        union = float((a | b).sum())
        iou = float((a & b).sum()) / union if union else 1.0
        stronger = STRENGTH.get(ref_name, 0) >= STRENGTH.get(method, 0)
        if iou >= 0.8:
            add("Segunda opinión", "ok", f"coincide un {iou * 100:.0f} % con «{ref_name}»")
        elif not stronger:
            add("Segunda opinión", "ok", f"difiere de «{ref_name}» (coincidencia {iou * 100:.0f} %), un método más simple: no se tiene en cuenta")
        elif iou >= 0.5:
            add("Segunda opinión", "warn", f"solo coincide un {iou * 100:.0f} % con «{ref_name}»: puede faltar o sobrar parte del sujeto")
        else:
            add("Segunda opinión", "fail", f"coincide solo un {iou * 100:.0f} % con «{ref_name}»: el resultado es muy distinto, probablemente erróneo")
    score = 100 - 50 * sum(c["level"] == "fail" for c in checks) - 12 * sum(c["level"] == "warn" for c in checks)
    score = max(0, score)
    status = "fallo" if any(c["level"] == "fail" for c in checks) else ("revisar" if any(c["level"] == "warn" for c in checks) else "ok")
    return {"score": score, "status": status, "checks": checks,
            "stats": {"transparent_pct": round(transparent, 1), "opaque_pct": round(opaque, 1), "semi_pct": round(semi, 1)}}


# ---------------------------------------------------------------- orquestación
def _reference(method: str, cache: dict, installed: set[str]) -> str:
    """Método cuya máscara sirve de segunda opinión: el más potente que ya esté calculado; si no, uno barato."""
    done = [m for m in cache if m != method and m != "color"]
    if done:
        return max(done, key=lambda m: STRENGTH[m])
    for m in (("silueta", "u2netp") if method in ("color", "u2netp") else ("u2netp", "silueta")):
        if m != method and m in installed:
            return m
    return ""


def auto_chain(rgb: Image.Image, installed: set[str]) -> list[str]:
    """Orden de intentos del modo automático: el método por color solo si el fondo es liso; luego silueta e isnet."""
    chain = [m for m in ("silueta", "isnet-general-use") if m in installed]
    if not chain:
        chain = [m for m in ("u2netp",) if m in installed]
    _, uni = border_uniformity(rgb)
    if uni >= 0.92:
        chain.insert(0, "color")
    return chain


def process(rgb: Image.Image, method: str, models_dir: Path, installed: set[str], *, tol: float = 32.0, edge: str = "natural") -> tuple[str, np.ndarray, dict, list[dict]]:
    """Ejecuta el método (o la cadena del modo auto) y devuelve (método usado, alfa, calidad, intentos).

    Lanza MethodUnavailable si ningún método ha podido procesar la imagen."""
    cache: dict[str, np.ndarray] = {}

    def raw(m: str) -> np.ndarray:
        if m not in cache:
            cache[m] = color_alpha(rgb, tol) if m == "color" else predict_alpha(rgb, MODELS[m], models_dir)
        return cache[m]

    chain = auto_chain(rgb, installed) if method == "auto" else [method]
    attempts: list[dict] = []
    best: tuple[str, np.ndarray, dict] | None = None
    for m in chain:
        t0 = time.time()
        try:
            if m != "color" and m not in installed:
                raise MethodUnavailable(f"el modelo «{m}» no está instalado")
            alpha, _ = remove_islands(shape_edge(raw(m), edge))
            ref = _reference(m, cache, installed)
            ref_alpha = None
            if ref:
                try:
                    ref_alpha = raw(ref)
                except Exception:                              # la segunda opinión es opcional: si falla, se sigue sin ella
                    ref = ""
            q = assess(alpha, rgb, m, ref_alpha, ref)
        except MethodUnavailable as exc:
            attempts.append({"method": m, "error": str(exc)})
            continue
        except Exception as exc:                               # fallo del método (memoria, modelo dañado…): se prueba el siguiente
            attempts.append({"method": m, "error": f"{type(exc).__name__}: {str(exc)[:120]}"})
            continue
        attempts.append({"method": m, "score": q["score"], "status": q["status"], "seconds": round(time.time() - t0, 1)})
        if best is None or q["score"] > best[2]["score"]:
            best = (m, alpha, q)
        if method == "auto" and q["status"] == "ok" and q["score"] >= 90:
            break
    if best is None:
        why = "; ".join(f"{a['method']}: {a['error']}" for a in attempts) or "sin métodos disponibles"
        raise MethodUnavailable(why)
    return best[0], best[1], best[2], attempts


def compose(rgb: Image.Image, alpha: np.ndarray, orig_alpha: np.ndarray | None = None) -> Image.Image:
    a8 = (np.clip(alpha, 0, 1) * 255).round().astype(np.uint8)
    if orig_alpha is not None:
        a8 = np.minimum(a8, orig_alpha)
    out = rgb.convert("RGBA")
    out.putalpha(Image.fromarray(a8))
    return out


def trim(img: Image.Image, pad: int = 0) -> Image.Image:
    box = img.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if not box:
        return img
    l, t, r, b = box
    return img.crop((max(0, l - pad), max(0, t - pad), min(img.width, r + pad), min(img.height, b + pad)))
