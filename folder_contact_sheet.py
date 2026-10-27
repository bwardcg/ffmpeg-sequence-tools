"""
Folder Contact Sheet - tile every movie in a folder into one grid MP4.
Right-click context menu integration for Windows 11 (folders).
Usage:
    python folder_contact_sheet.py "<path_to_folder>"

- Finds movies in the folder and its subfolders (one-clip-per-folder packs).
- Up to 16 clips (grid grows to fit: 2 clips = 2x1, 5 = 3x2, 16 = 4x4).
- Sheet is 1920x1080 for up to 9 clips, 2560x1440 for 10-16.
- Secondary elements are skipped: names with a _matte or _alpha part, and
  extra colorspace / resolution variants of the same clip (keeps REC709,
  smallest resolution).
- Each clip's file name is burned in, top left of its cell.
- Shorter clips loop until the longest clip ends. No audio.
- Output: <FolderName>_contact_sheet.mp4 next to the folder (not inside it).
  Never overwrites: adds _v002, _v003 ... if the file already exists.
"""
import subprocess, sys, os, re, math, threading
import tkinter as tk
from tkinter import messagebox, ttk, filedialog

# ── Defaults ─────────────────────────────────────────────────────────────────
MAX_CLIPS = 16
HD_MAX_CLIPS = 9           # up to this many clips -> 1920x1080, more -> 2560x1440
GAP = 8                    # black gutter between cells
DEFAULT_CRF = 20
DEFAULT_PRESET = "medium"
FALLBACK_FPS = "24"
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".mxf", ".m4v", ".webm", ".wmv"}
SKIP_TAGS = ("matte", "alpha")   # skip clips whose name has _matte / _alpha as a part
FONT = r"C\:/Windows/Fonts/arialbd.ttf"   # colon escaped for the ffmpeg filter graph

_SKIP_RE = re.compile(r"(^|[._\-])(%s)([._\-]|$)" % "|".join(SKIP_TAGS), re.IGNORECASE)
_SHEET_RE = re.compile(r"_contact_sheet(_v\d{3})?$", re.IGNORECASE)   # our own outputs

# Variant tags: the same clip delivered in several colorspaces / resolutions
# (PF0023-01_Clip-1_LOG3G10_4K.mov + PF0023-01_Clip-1_REC709_4K.mov).
# Only one variant per clip goes on the sheet.
DISPLAY_TAGS = r"REC709|R709|BT709|SRGB|SDR"                       # preferred: already graded
LOG_TAGS = (r"LOG|DLOG|DLOGM|SLOG[23]?|CLOG[23]?|VLOG|FLOG|NLOG|LOGC[34]?|"
            r"LOG3G1[02]|ACES|ACESCG|LINEAR|LIN|RAW|HLG|PQ|REC2020|HDR")
RES_TAGS = r"\d{3,4}P|SD|HD|FHD|UHD|QHD|\d{1,2}K"
_VARIANT_RE = re.compile(r"(?<![^._\- ])(%s|%s|%s)(?![^._\- ])" % (DISPLAY_TAGS, LOG_TAGS, RES_TAGS),
                         re.IGNORECASE)
_RES_ORDER = {"SD": 480, "HD": 1080, "FHD": 1080, "QHD": 1440, "UHD": 2160}

# Hide the console window of every ffmpeg / ffprobe call
_SI = subprocess.STARTUPINFO()
_SI.dwFlags |= subprocess.STARTF_USESHOWWINDOW
_SI.wShowWindow = 0

# ── Helpers ──────────────────────────────────────────────────────────────────

def natural_key(name):
    """Sort 'Shot 2' before 'Shot 10'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def find_clips(folder):
    """Return (clips, skipped): movie paths in the folder and its subfolders
    (stock packs often keep one clip per folder), minus mattes/alphas.
    Folders starting with '.' or '_' (_trash, _converted) and earlier
    contact sheets are ignored."""
    found = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith((".", "_"))]
        for f in files:
            stem, ext = os.path.splitext(f)
            if ext.lower() in VIDEO_EXTENSIONS and not f.startswith(".") and not _SHEET_RE.search(stem):
                found.append(os.path.join(root, f))
    found.sort(key=lambda p: natural_key(os.path.relpath(p, folder)))
    clips, skipped = [], []
    for path in found:
        stem = os.path.splitext(os.path.basename(path))[0]
        (skipped if _SKIP_RE.search(stem) else clips).append(path)
    clips, variants = drop_variants(clips)
    return clips, skipped + variants


def variant_key(path):
    """Folder + file name with colorspace / resolution tags removed."""
    stem = os.path.splitext(os.path.basename(path))[0]
    base = re.sub(r"[._\- ]+", "_", _VARIANT_RE.sub("", stem)).strip("_").lower()
    return os.path.dirname(path), base or stem.lower()   # name was all tags: no grouping


def variant_rank(path):
    """Lower is better: graded (REC709) before log/raw, then smallest resolution
    (fastest to decode, and the sheet cells are small anyway)."""
    stem = os.path.splitext(os.path.basename(path))[0]
    tags = [t.upper() for t in _VARIANT_RE.findall(stem)]
    if any(re.fullmatch(DISPLAY_TAGS, t, re.IGNORECASE) for t in tags):
        look = 0
    elif any(re.fullmatch(LOG_TAGS, t, re.IGNORECASE) for t in tags):
        look = 2
    else:
        look = 1
    res = 0
    for t in tags:
        if t in _RES_ORDER:
            res = _RES_ORDER[t]
        elif re.fullmatch(r"\d{1,2}K", t):
            res = int(t[:-1]) * 540          # 4K ~ 2160, 2K ~ 1080
        elif re.fullmatch(r"\d{3,4}P", t):
            res = int(t[:-1])
    return look, res


def drop_variants(clips):
    """Keep one clip per variant group; return (kept, dropped) in original order."""
    groups = {}
    for path in clips:
        groups.setdefault(variant_key(path), []).append(path)
    best = {key: min(paths, key=variant_rank) for key, paths in groups.items()}
    kept = [p for p in clips if best[variant_key(p)] == p]
    dropped = [p for p in clips if best[variant_key(p)] != p]
    return kept, dropped


def probe(path, entries, stream=True):
    cmd = ["ffprobe", "-v", "error"]
    if stream:
        cmd += ["-select_streams", "v:0"]
    cmd += ["-show_entries", entries, "-of", "csv=p=0", path]
    return subprocess.run(cmd, capture_output=True, text=True, startupinfo=_SI).stdout.strip().rstrip(",")


def clip_duration(path):
    try:
        return float(probe(path, "format=duration", stream=False))
    except ValueError:
        return 0.0


def clip_fps(path):
    fps = probe(path, "stream=r_frame_rate")
    return fps if re.fullmatch(r"\d+(/\d+)?", fps) and not fps.startswith("0") else FALLBACK_FPS


def grid_for(n):
    cols = math.ceil(math.sqrt(n))
    return cols, math.ceil(n / cols)


def sheet_size(n):
    """HD for small sheets, 1440p (the cap) once cells would get too small."""
    return (1920, 1080) if n <= HD_MAX_CLIPS else (2560, 1440)


def unique_output(folder):
    """<parent>/<FolderName>_contact_sheet.mp4, versioned if it already exists."""
    folder = os.path.normpath(folder)
    parent, name = os.path.dirname(folder), os.path.basename(folder).replace(" ", "_")
    out = os.path.join(parent, f"{name}_contact_sheet.mp4")
    v = 2
    while os.path.exists(out):
        out = os.path.join(parent, f"{name}_contact_sheet_v{v:03d}.mp4")
        v += 1
    return out


def build_command(clips, fps, length, output_path):
    """One chain per clip (fit, pad, label), then xstack into a grid."""
    cols, rows = grid_for(len(clips))
    sheet_w, sheet_h = sheet_size(len(clips))
    cell_w, cell_h = sheet_w // cols // 2 * 2, sheet_h // rows // 2 * 2
    inner_w, inner_h = cell_w - GAP, cell_h - GAP
    font_size = max(16, cell_h // 16)

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats", "-n"]
    for clip in clips:
        cmd += ["-stream_loop", "-1", "-i", clip]    # loop short clips

    parts, labels, layout = [], [], []
    for i, clip in enumerate(clips):
        text = os.path.basename(clip).replace("\\", "\\\\").replace(":", "\\:").replace("'", "")
        parts.append(
            f"[{i}:v]fps={fps},"
            f"scale={inner_w}:{inner_h}:force_original_aspect_ratio=decrease:out_range=tv,"
            f"pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,"
            f"drawtext=fontfile='{FONT}':text='{text}':expansion=none:fontcolor=white:"
            f"fontsize={font_size}:x={GAP + font_size // 3}:y={GAP + font_size // 4}:"
            f"borderw={max(2, font_size // 14)}:bordercolor=black@0.85[v{i}]")
        labels.append(f"[v{i}]")
        layout.append(f"{(i % cols) * cell_w}_{(i // cols) * cell_h}")
    if len(clips) == 1:
        parts.append(f"[v0]format=yuv420p[out]")
    else:
        parts.append(
            f"{''.join(labels)}xstack=inputs={len(clips)}:layout={'|'.join(layout)}:"
            f"fill=black,pad={cols * cell_w}:{rows * cell_h}:0:0:black,format=yuv420p[out]")

    cmd += ["-filter_complex", ";".join(parts), "-map", "[out]", "-an",
            "-t", f"{length:.3f}", "-c:v", "libx264", "-crf", str(DEFAULT_CRF),
            "-preset", DEFAULT_PRESET, "-movflags", "+faststart",
            "-progress", "pipe:1", output_path]
    return cmd, cols, rows


# ── GUI ──────────────────────────────────────────────────────────────────────

class ContactSheetGUI:
    BG       = "#1e1e2e"
    FG       = "#cdd6f4"
    FG_DIM   = "#a6adc8"
    SURFACE  = "#313244"
    ACCENT   = "#89b4fa"
    GREEN    = "#a6e3a1"
    RED      = "#f38ba8"
    BTN_BG   = "#45475a"

    def __init__(self, folder, clips, skipped):
        self.folder = folder
        self.all_clips = clips
        self.clips = clips[:MAX_CLIPS]
        self.skipped = skipped
        self.output_path = unique_output(folder)
        self.proc = None
        self.cancelled = False

        self.root = tk.Tk()
        self.root.title("Folder Contact Sheet")
        self.root.configure(bg=self.BG)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.cancel)

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("C.Horizontal.TProgressbar", troughcolor=self.SURFACE,
            background=self.ACCENT, bordercolor=self.SURFACE,
            lightcolor=self.ACCENT, darkcolor=self.ACCENT)

        tk.Label(self.root, text="Folder Contact Sheet", font=("Segoe UI", 14, "bold"),
            fg=self.FG, bg=self.BG).pack(padx=20, pady=(16, 4))
        tk.Label(self.root, text=os.path.basename(os.path.normpath(folder)),
            font=("Segoe UI", 10), fg=self.FG_DIM, bg=self.BG).pack()

        cols, rows = grid_for(len(self.clips))
        sheet_w, sheet_h = sheet_size(len(self.clips))
        info = f"{len(self.clips)} clips  ->  {cols}x{rows} grid, {sheet_w}x{sheet_h}"
        if len(clips) > MAX_CLIPS:
            info += f"\n{len(clips) - MAX_CLIPS} more clips ignored (max {MAX_CLIPS})"
        if skipped:
            info += f"\n{len(skipped)} secondary clips skipped"
        tk.Label(self.root, text=info, font=("Segoe UI", 10), fg=self.FG,
            bg=self.BG, justify="center").pack(pady=(10, 4))
        tk.Label(self.root, text=os.path.basename(self.output_path), font=("Segoe UI", 9),
            fg=self.FG_DIM, bg=self.BG).pack()

        self.progress = ttk.Progressbar(self.root, length=490, mode="determinate",
            style="C.Horizontal.TProgressbar")
        self.progress.pack(padx=20, pady=(14, 4))
        self.status = tk.Label(self.root, text="Probing clips...", font=("Segoe UI", 10),
            fg=self.FG_DIM, bg=self.BG)
        self.status.pack()

        self.buttons = tk.Frame(self.root, bg=self.BG)
        self.buttons.pack(pady=14)
        self.cancel_btn = tk.Button(self.buttons, text="Cancel", width=10,
            font=("Segoe UI", 10), fg=self.FG, bg=self.BTN_BG,
            activebackground="#585b70", relief="flat", cursor="hand2", command=self.cancel)
        self.cancel_btn.pack()

        threading.Thread(target=self.run, daemon=True).start()
        self.root.mainloop()

    def set_status(self, text, color=None, pct=None):
        def apply():
            self.status.config(text=text, fg=color or self.FG_DIM)
            if pct is not None:
                self.progress["value"] = pct
        self.root.after(0, apply)

    def run(self):
        try:
            length = max(clip_duration(c) for c in self.clips)
            if length <= 0:
                self.root.after(0, lambda: self.finish(False, "Could not read clip durations."))
                return
            fps = clip_fps(self.clips[0])
            cmd, _, _ = build_command(self.clips, fps, length, self.output_path)

            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                startupinfo=_SI, text=True, encoding="utf-8", errors="replace")
            stderr_lines = []
            reader = threading.Thread(target=lambda: stderr_lines.extend(self.proc.stderr), daemon=True)
            reader.start()

            # -progress pipe:1 writes key=value lines; out_time_us is the encoded position
            for line in self.proc.stdout:
                if self.cancelled:
                    break
                if line.startswith("out_time_us="):
                    try:
                        t = int(line.split("=", 1)[1]) / 1e6
                    except ValueError:
                        continue
                    pct = min(100, t / length * 100)
                    self.set_status(f"Encoding  {t:5.1f}s / {length:.1f}s", pct=pct)
            self.proc.wait()
            reader.join(timeout=2)

            if self.cancelled:
                return
            if self.proc.returncode != 0:
                err = "".join(stderr_lines[-15:]).strip() or f"ffmpeg exited with code {self.proc.returncode}"
                self.root.after(0, lambda: self.finish(False, err))
                return
            self.root.after(0, lambda: self.finish(True))
        except Exception as e:
            self.root.after(0, lambda: self.finish(False, str(e)))

    def cancel(self):
        if self.proc and self.proc.poll() is None:
            self.cancelled = True
            self.proc.terminate()
            self.proc.wait()
            # a half-written file is useless; it was created by us, not an original
            if os.path.exists(self.output_path):
                try:
                    os.remove(self.output_path)
                except OSError:
                    pass
        self.root.destroy()

    def finish(self, ok, error=None):
        self.cancel_btn.destroy()
        if not ok:
            self.set_status("Failed", color=self.RED)
            messagebox.showerror("FFmpeg Error", error[-1500:])
            tk.Button(self.buttons, text="Close", width=10, font=("Segoe UI", 10),
                fg=self.FG, bg=self.BTN_BG, activebackground="#585b70", relief="flat",
                cursor="hand2", command=self.root.destroy).pack()
            return

        self.set_status("Done!", color=self.GREEN, pct=100)
        out = self.output_path
        tk.Button(self.buttons, text="Play Video", width=14,
            font=("Segoe UI", 10), fg=self.BG, bg=self.GREEN,
            activebackground="#94e2d5", relief="flat", cursor="hand2",
            command=lambda: os.startfile(out)).pack(side="left", padx=6)
        tk.Button(self.buttons, text="Open Folder", width=14,
            font=("Segoe UI", 10), fg=self.BG, bg=self.ACCENT,
            activebackground="#74c7ec", relief="flat", cursor="hand2",
            command=lambda: os.startfile(os.path.dirname(out))).pack(side="left", padx=6)
        tk.Button(self.buttons, text="Close", width=10,
            font=("Segoe UI", 10), fg=self.FG, bg=self.BTN_BG,
            activebackground="#585b70", relief="flat", cursor="hand2",
            command=self.root.destroy).pack(side="left", padx=6)


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) < 2:
        root = tk.Tk()
        root.withdraw()
        path = filedialog.askdirectory(title="Select Folder of Movies")
        root.destroy()
        if not path:
            sys.exit(0)
    else:
        path = sys.argv[1]

    if not os.path.isdir(path):
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Error", f"Not a folder:\n{path}")
        sys.exit(1)

    clips, skipped = find_clips(path)
    if not clips:
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("No Movies Found",
            f"No movies found in:\n{path}"
            + (f"\n\n({len(skipped)} secondary clips were skipped)" if skipped else ""))
        sys.exit(0)

    ContactSheetGUI(path, clips, skipped)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        err = traceback.format_exc()
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("Folder Contact Sheet - Error", err)
        except:
            pass
        sys.exit(1)
