"""The tela engine: the same H3 request as the ComfyUI graph, rendered by libtela with lossless frames out.

libtela is a C++/CUDA engine with a small C API (include/tela/engine.h). It needs no Python GPU stack,
so it runs from Studio's own CPU Python in a separate process (see tela_worker).
"""
import ctypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import numpy as np

ABI_VERSION = 5
# Sigmas follow ComfyUI's ModelSamplingDiscreteFlow (1000 steps) with H3's default video shift.
SHIFT = 12.0
# Samplers both engines implement with the same update rule; other choices stay on ComfyUI.
SAMPLERS = ("res_multistep", "euler", "euler_ancestral", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde", "er_sde")
SCHEDULERS = ("simple",)


class Picture(ctypes.Structure):
    _fields_ = [("rgb", ctypes.c_void_p), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("megapixels", ctypes.c_double), ("window_mask", ctypes.c_uint64)]


class Video(ctypes.Structure):
    _fields_ = [("rgb", ctypes.c_void_p), ("frames", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("fps", ctypes.c_float), ("megapixels", ctypes.c_double), ("audio", ctypes.c_void_p),
                ("audio_samples", ctypes.c_int), ("audio_rate", ctypes.c_int), ("audio_channels", ctypes.c_int),
                ("window_mask", ctypes.c_uint64)]


class AudioRef(ctypes.Structure):
    _fields_ = [("pcm", ctypes.c_void_p), ("samples", ctypes.c_int), ("rate", ctypes.c_int), ("channels", ctypes.c_int)]


class Inputs(ctypes.Structure):
    _fields_ = [("guide", ctypes.c_void_p), ("guide_frames", ctypes.c_int), ("guide_width", ctypes.c_int),
                ("guide_height", ctypes.c_int), ("guide_fps", ctypes.c_float),
                ("sheet", ctypes.c_void_p), ("sheet_width", ctypes.c_int), ("sheet_height", ctypes.c_int),
                ("prompt", ctypes.c_char_p),
                ("audio", ctypes.c_void_p), ("audio_samples", ctypes.c_int), ("audio_rate", ctypes.c_int),
                ("audio_channels", ctypes.c_int),
                ("width", ctypes.c_int), ("height", ctypes.c_int), ("frames", ctypes.c_int),
                ("seed", ctypes.c_uint64), ("request", ctypes.c_char_p),
                ("sheets", ctypes.POINTER(Picture)), ("sheet_count", ctypes.c_int),
                ("prompt_neg", ctypes.c_char_p), ("cfg_scale", ctypes.c_float),
                ("guides", ctypes.POINTER(Video)), ("guide_count", ctypes.c_int),
                ("audio_refs", ctypes.POINTER(AudioRef)), ("audio_ref_count", ctypes.c_int)]


class Outputs(ctypes.Structure):
    _fields_ = [("frames", ctypes.POINTER(ctypes.c_uint8)), ("frame_count", ctypes.c_int), ("width", ctypes.c_int),
                ("height", ctypes.c_int), ("audio", ctypes.c_void_p), ("audio_samples", ctypes.c_int),
                ("audio_rate", ctypes.c_int), ("latent", ctypes.c_void_p), ("latent_floats", ctypes.c_size_t),
                ("is_cache_hit", ctypes.c_int), ("encode_ms", ctypes.c_double), ("pack_ms", ctypes.c_double),
                ("sample_ms", ctypes.c_double), ("decode_ms", ctypes.c_double), ("restore_ms", ctypes.c_double),
                ("step_ms", ctypes.POINTER(ctypes.c_double)), ("steps", ctypes.c_int), ("peak_bytes", ctypes.c_size_t)]


class ProgressEvent(ctypes.Structure):
    _fields_ = [("stage", ctypes.c_int), ("step", ctypes.c_int), ("steps", ctypes.c_int),
                ("block", ctypes.c_int), ("blocks", ctypes.c_int),
                ("frames", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("video_t", ctypes.c_int), ("video_h", ctypes.c_int), ("video_w", ctypes.c_int),
                ("packed_rows", ctypes.c_int), ("resident_blocks", ctypes.c_int), ("total_blocks", ctypes.c_int),
                ("is_spark", ctypes.c_int), ("spark_topk", ctypes.c_float), ("cc", ctypes.c_int),
                ("gpu_name", ctypes.c_char_p), ("quant", ctypes.c_char_p), ("vram_budget", ctypes.c_size_t),
                ("stream_bytes", ctypes.c_size_t), ("stage_ms", ctypes.c_double), ("encode_ms", ctypes.c_double),
                ("dit_ms", ctypes.c_double), ("decode_ms", ctypes.c_double), ("denoised", ctypes.c_void_p),
                ("is_device", ctypes.c_int), ("cuda_stream", ctypes.c_void_p), ("label", ctypes.c_char_p),
                ("decoded_rgb", ctypes.c_void_p), ("decoded_w", ctypes.c_int), ("decoded_h", ctypes.c_int),
                ("latent_channels", ctypes.c_int), ("step_tflops", ctypes.c_double)]


PROGRESS = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.POINTER(ProgressEvent))
STAGES = {0: "encode", 1: "encoded", 2: "sample", 3: "block", 4: "step", 5: "decode", 6: "decoded", 7: "done",
          8: "calibrate"}


def first_gpu():
    """Name and compute capability of the GPU tela will use, asked from the NVIDIA driver; None without one.

    The driver library is there before any engine is installed and counts devices in the order tela sees them,
    which nvidia-smi does not.
    """
    try:
        cuda = ctypes.WinDLL("nvcuda.dll") if os.name == "nt" else ctypes.CDLL("libcuda.so.1")
    except OSError:
        return None
    device, major, minor, name = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.create_string_buffer(256)
    if (cuda.cuInit(0) or cuda.cuDeviceGet(ctypes.byref(device), 0) or cuda.cuDeviceGetName(name, 256, device)
            # CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR and _MINOR
            or cuda.cuDeviceGetAttribute(ctypes.byref(major), 75, device)
            or cuda.cuDeviceGetAttribute(ctypes.byref(minor), 76, device)):
        return None
    return dict(name=name.value.decode("utf-8", "replace"), cc=major.value * 10 + minor.value)


# Turing chips with tensor cores. GTX 16, MX and the small T cards share compute capability 7.5 but have none.
TURING_TENSOR = re.compile(r"\b(RTX|T4G?|T10|CMP [45]0HX)\b", re.I)


def gpu_build(gpu):
    """Which tela library this GPU needs: "official", "rtx20" (our Turing build), or None when tela cannot run on it.

    An unknown GPU gets the official release, whose own check then reports the problem.
    """
    if not gpu or gpu["cc"] > 80:
        return "official"
    return "rtx20" if gpu["cc"] == 75 and TURING_TENSOR.search(gpu["name"]) else None


def library_name():
    return "tela.dll" if os.name == "nt" else "libtela.so"


def library_path(root):
    """Locate libtela inside an unpacked tela release (lib/ on Linux, bin/ on Windows)."""
    root = Path(root)
    for folder in ("bin", "lib") if os.name == "nt" else ("lib",):
        path = root / folder / library_name()
        if path.is_file():
            return path
    raise ValueError(f"No {library_name()} in the tela engine folder {root}")


def use_utf8_paths():
    """Make libtela spell file paths in UTF-8 on Windows; returns whether it does.

    tela builds the ffprobe and ffmpeg command lines from std::filesystem::path::string() and reads them back as
    UTF-8. That string is in the process's ANSI code page unless the C runtime is set to UTF-8. The manifest of
    tela.exe makes the ANSI code page UTF-8, but python.exe keeps the system one, so a Chinese folder reached
    ffprobe as a broken name. libtela shares the process-wide C runtime with Python, so the locale set here
    applies to it. Only LC_CTYPE changes: number formats stay as they are.
    """
    if os.name != "nt":
        return True
    crt = ctypes.CDLL("ucrtbase")
    crt.setlocale.argtypes, crt.setlocale.restype = (ctypes.c_int, ctypes.c_char_p), ctypes.c_char_p
    lc_ctype = 2  # <locale.h> of the Windows C runtime
    return crt.setlocale(lc_ctype, b".UTF-8") is not None


def load(root):
    path = library_path(root)
    use_utf8_paths()
    if os.name == "nt":
        # The CUDA runtime and cuBLASLt sit beside the engine DLL.
        os.add_dll_directory(str(path.parent))
    lib = ctypes.CDLL(str(path))
    lib.tela_abi_version.restype = ctypes.c_uint32
    for name in ("tela_inputs_bytes", "tela_outputs_bytes", "tela_picture_bytes", "tela_video_bytes",
                 "tela_progress_event_bytes", "tela_audio_ref_bytes"):
        getattr(lib, name).restype = ctypes.c_size_t
    if lib.tela_abi_version() != ABI_VERSION:
        raise ValueError(f"tela ABI {lib.tela_abi_version()} is not the supported ABI {ABI_VERSION}")
    for name, struct in (("tela_inputs_bytes", Inputs), ("tela_outputs_bytes", Outputs),
                         ("tela_picture_bytes", Picture), ("tela_video_bytes", Video),
                         ("tela_progress_event_bytes", ProgressEvent), ("tela_audio_ref_bytes", AudioRef)):
        if getattr(lib, name)() != ctypes.sizeof(struct):
            raise ValueError(f"tela {name} does not match this Studio binding")
    lib.tela_open_ex.restype = ctypes.c_void_p
    lib.tela_open_ex.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, PROGRESS, ctypes.c_void_p]
    lib.tela_set.restype = ctypes.c_int
    lib.tela_set.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p), ctypes.c_int]
    lib.tela_render.restype = ctypes.c_int
    lib.tela_render.argtypes = [ctypes.c_void_p, ctypes.POINTER(Inputs), ctypes.POINTER(Outputs)]
    lib.tela_close.argtypes = [ctypes.c_void_p]
    lib.tela_cancel.argtypes = [ctypes.c_void_p]
    lib.tela_free_vram.argtypes = [ctypes.c_void_p]
    lib.tela_error.restype = ctypes.c_char_p
    lib.tela_error.argtypes = [ctypes.c_void_p]
    return lib


def use_tools(folder):
    """Put the pinned ffmpeg and ffprobe first on this process's PATH and check that they run.

    tela starts them by name to read the first, last and pose pictures; its releases do not include them,
    so without this every render fails (on Windows with "ffprobe: CreateProcessW failed (win32 error 2)").
    """
    if folder:
        os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
    for name in ("ffprobe", "ffmpeg"):
        path = shutil.which(name)
        if not path:
            raise RuntimeError(f"tela needs {name}, which is not installed; download tela again in Settings")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run([path, "-version"], capture_output=True, timeout=60, creationflags=flags)
        if result.returncode:
            raise RuntimeError(f"{name} does not run: " + result.stderr.decode("utf-8", "replace")[-400:])


def free_vram_mib(root):
    """Free memory on the first GPU, read through the CUDA runtime that ships beside libtela."""
    folder = library_path(root).parent
    cudart = ctypes.CDLL(str(folder / ("cudart64_12.dll" if os.name == "nt" else "libcudart.so.12")))
    free, total = ctypes.c_size_t(), ctypes.c_size_t()
    if cudart.cudaMemGetInfo(ctypes.byref(free), ctypes.byref(total)) != 0:
        return None
    return free.value // 2**20


# tela's own automatic budget needs 4096 MiB free before it starts (engine preflight) and is the fastest plan,
# so it is kept whenever that much is free with some slack; smaller cards get an explicit budget under what is free.
AUTO_FREE_MIB = 4352
AUTO_HEADROOM_MIB = 640


def auto_vram_budget(free_mib):
    """The fastest budget that still starts on this GPU, or None to let tela choose."""
    if free_mib is None or free_mib >= AUTO_FREE_MIB:
        return None
    return f"{max(free_mib - AUTO_HEADROOM_MIB, 2048)}mb"


# A "16 GB" computer reports a little under 16 GiB. tela's automatic host-memory plan sizes its weight heap from
# physical RAM and leaves too little for the clip on such a machine, so automatic uses the 8 GB plan there.
SMALL_RAM_MIB = 20 * 1024
SMALL_RAM_BUDGET_MB = 8192


def total_ram_mib():
    """Physical memory of this computer in MiB, or None when it cannot be read."""
    try:
        if sys.platform == "win32":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                            ("available", ctypes.c_uint64), ("page_total", ctypes.c_uint64),
                            ("page_available", ctypes.c_uint64), ("virtual_total", ctypes.c_uint64),
                            ("virtual_available", ctypes.c_uint64), ("extended", ctypes.c_uint64)]
            status = Status(length=ctypes.sizeof(Status))
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            return status.total // 2**20
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**20
    except (AttributeError, OSError, ValueError):
        return None


def auto_host_ram(total_mib):
    """The host-memory limit in MB for the automatic choice, or None to let tela size it."""
    return SMALL_RAM_BUDGET_MB if total_mib is not None and total_mib < SMALL_RAM_MIB else None


# tela refuses to read a picture when free memory minus its reserve is too small.
HOST_RAM_SHORT = re.compile(r"host RAM.*?available=([\d.]+) GiB.*?total=([\d.]+) GiB", re.S)


def simple_knots(steps, shift=SHIFT):
    """ComfyUI's BasicScheduler 'simple' over the discrete flow sigmas, so both engines walk the same schedule."""
    if type(steps) is not int or not 1 <= steps <= 100:
        raise ValueError("H3 steps must be 1 to 100")
    t = np.arange(1, 1001, dtype=np.float32) / np.float32(1000)
    sigmas = shift * t / (1 + (shift - 1) * t)
    stride = len(sigmas) / steps
    knots = [float(sigmas[-(1 + int(x * stride))]) for x in range(steps)] + [0.0]
    return ",".join(f"{k:.8f}" for k in knots)


def unsupported(settings):
    """Why a frozen H3 setting cannot run on tela, or None. The UI shows this instead of a silent fallback."""
    if settings.get("sampler", "res_multistep") not in SAMPLERS:
        return "sampler"
    if settings.get("scheduler", "simple") not in SCHEDULERS:
        return "scheduler"
    if settings.get("denoise", 1.0) != 1.0:
        return "denoise"
    return None


def options(models, settings, engine_root, *, first=None, last=None, prompt_refs=0, pins=None, vram_budget=None,
            audio="none", spark=False):
    """Engine options for one H3 request. Model files are passed by path so tela never searches other folders."""
    rows = [f"models={Path(models['minimax_h3_fl2va_pruned_int8_convrot']).parent.parent}",
            f"checkpoint={models['minimax_h3_fl2va_pruned_int8_convrot']}",
            f"text-encoder={models['qwen3vl_32b_minimax_h3_int8_convrot']}",
            f"video-vae={models['minimax_h3_video_vae_int8_convrot']}",
            f"tokenizer={Path(engine_root) / 'assets' / 'qwen2-tokenizer'}",
            "lora=none", "quant=dit=int8", "quant=text=int8", "quant=vae-video-dec=int8",
            f"sampler={settings.get('sampler', 'res_multistep')}", f"knots={simple_knots(settings['steps'])}",
            "cfg=1.0", f"audio={audio}", f"spark={'on' if spark else 'off'}", "preview=off"]
    if vram_budget:
        rows.append(f"vram-budget={vram_budget}")
    if first:
        rows.append(f"first-frame={first}")
    if last:
        rows.append(f"last-frame={last}")
    if prompt_refs:
        rows.append("prompt-refs=" + ",".join(f"s{i}" for i in range(prompt_refs)))
    if pins:
        rows.append("pins=" + ",".join(str(p) for p in pins))
    return rows


def rgb_array(image):
    return np.ascontiguousarray(np.asarray(image.convert("RGB"), dtype=np.uint8))


class Engine:
    """One loaded tela engine. Weights stay resident between renders when the options keep the same files."""

    def __init__(self, root, rows, progress=None):
        self.lib = load(root)
        self.progress = progress
        self.callback = PROGRESS(self.on_progress)  # kept alive for the engine's lifetime
        self.handle = self.lib.tela_open_ex(self.encode(rows), len(rows), self.callback, None)
        if not self.handle:
            raise RuntimeError("tela could not start: " + self.error(None))
        self.rows = list(rows)

    @staticmethod
    def encode(rows):
        array = (ctypes.c_char_p * len(rows))()
        array[:] = [row.encode("utf-8") for row in rows]
        return array

    def error(self, handle):
        message = self.lib.tela_error(handle)
        return message.decode("utf-8", "replace") if message else "unknown error"

    def on_progress(self, _ctx, event):
        if self.progress:
            e = event.contents
            try:
                self.progress(dict(stage=STAGES.get(e.stage, str(e.stage)), step=e.step, steps=e.steps,
                                   stage_ms=e.stage_ms, resident_blocks=e.resident_blocks, total_blocks=e.total_blocks))
            except Exception:  # never unwind through the C engine
                pass

    def configure(self, rows):
        if rows != self.rows:
            # tela_set applies on top of the open options; reset first so keyframes of the last job do not leak.
            update = ["reset", *rows]
            if self.lib.tela_set(self.handle, self.encode(update), len(update)) != 0:
                raise RuntimeError("tela rejected the options: " + self.error(self.handle))
            self.rows = list(rows)

    def cancel(self):
        if self.handle:
            self.lib.tela_cancel(self.handle)

    def render(self, prompt, seed, width, height, frames, sheets=()):
        keep = [rgb_array(image) for image in sheets]
        pictures = (Picture * max(1, len(keep)))()
        for picture, array in zip(pictures, keep):
            picture.rgb = array.ctypes.data
            picture.height, picture.width = array.shape[:2]
            picture.megapixels = 0.0
            picture.window_mask = 0
        request = Inputs(prompt=prompt.encode("utf-8"), width=width, height=height, frames=frames, seed=seed,
                         sheets=pictures if keep else None, sheet_count=len(keep), cfg_scale=0.0)
        out = Outputs()
        if self.lib.tela_render(self.handle, ctypes.byref(request), ctypes.byref(out)) != 0:
            raise RuntimeError("tela render failed: " + self.error(self.handle))
        count = out.frame_count * out.height * out.width * 3
        frames_rgb = np.ctypeslib.as_array(out.frames, shape=(count,)).reshape(
            out.frame_count, out.height, out.width, 3).copy()
        steps = [out.step_ms[i] for i in range(out.steps)] if out.step_ms else []
        timing = dict(encode_ms=out.encode_ms, pack_ms=out.pack_ms, sample_ms=out.sample_ms, decode_ms=out.decode_ms,
                      restore_ms=out.restore_ms, step_ms=steps, peak_vram_bytes=out.peak_bytes,
                      cache_hit=bool(out.is_cache_hit))
        return frames_rgb, timing

    def free_vram(self):
        if self.handle:
            self.lib.tela_free_vram(self.handle)

    def close(self):
        if self.handle:
            self.lib.tela_close(self.handle)
            self.handle = None


def platform_archive():
    if sys.platform.startswith("linux"):
        return "tela-linux-x86_64.tar.gz"
    if os.name == "nt":
        return "tela-windows-x86_64.zip"
    raise ValueError("tela supports Linux and Windows x64")
