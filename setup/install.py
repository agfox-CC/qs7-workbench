#! python3.12
"""Sets QS7 Workbench up in the folder it lies in: the parts it needs, its own Python, and an icon on the desktop.

Install.bat finds Python 3.12 and runs this. The parts are fetched first, so a download that fails leaves a working program alone.
Then .venv is made from nothing, and only a finished one gets the file .venv/done. A run without that file, or with a part missing,
makes it anew. Nothing is changed outside this folder except the icon. QS7_TEST_DESKTOP=FOLDER puts the icon there instead, for
trying the installer."""
import contextlib
import ctypes
import hashlib
import http.client
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import textwrap
import traceback
import urllib.request
from pathlib import Path
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parent.parent
NAME = "QS7 Workbench"
PROBLEMS = "https://github.com/agfox-CC/qs7-workbench/issues"
LOG = "install-log.txt"
LONGEST_INSIDE = 142        # letters in the longest file name that gets installed, counted from this folder
LONGEST = 259               # what Windows allows
ROOM = 450_000_000          # bytes: 260 MB stay, the rest is needed for a moment
PATIENCE = 20               # seconds without a word, or of crawling, until a connection is given up for a new one
SILENCE = 180               # seconds without a new letter, until it is said what may be wrong
CRAWL = 60_000              # bytes in a second. Whoever has a slow line loses nothing: the new connection goes on where the old one was
BLOCK = 16_384

IN_ZIP = ("The program is still inside the zip: close this window, right-click QS7-Workbench.zip, choose Extract All, "
          "and double-click Install.bat in the folder you get.")
TOO_LONG = ("The way to this folder is too long for Windows: move the whole folder QS7 Workbench to a shorter place, such as your Music folder, "
            "and double-click Install.bat there.")
WRONG_PYTHON = "This needs the 64-bit Python 3.12: double-click Install.bat, which looks for it and says where to get it."
READ_ONLY = ("Windows does not let this folder be written to: move the whole folder QS7 Workbench to your Music folder, or if it is there already "
             "into a new folder on drive C, and double-click Install.bat there.")
NO_INTERNET = ("The program's parts come from the internet, and their address does not answer: check that this PC is online, that its clock is right "
               "and that no VPN or firewall holds Python back, and double-click Install.bat again.")
CUT_OFF = ("The download stopped, and new tries brought nothing more: check the internet connection, or wait a while, and double-click Install.bat "
           "again, which goes on where it stopped.")
DISK_FULL = "The disk is too full: make about 500 MB of room and double-click Install.bat again."
IN_USE = ("Some files are in use: close QS7 Workbench if it is open, double-click Install.bat again, and if it says the same once more, "
          "restart the PC first.")
ON_NETWORK = ("This folder is on a network drive, where the parts cannot be put together: move the whole folder QS7 Workbench to this PC, such as into "
              "a new folder on drive C, and double-click Install.bat there.")
UNPACK = ("A file of the program itself is missing or damaged: unpack QS7-Workbench.zip once more, move its folder QS7 Workbench over this one, "
          "choose Replace the files, and double-click Install.bat again.")
TWICE = "The installer is already at work in another window: close this one and wait for the other."
STOPPED = "It was stopped: double-click Install.bat to go on."
SMART = ("Windows' Smart App Control has blocked one of the program's parts, because its maker did not sign it: "
         f"the program cannot run on this PC the way it is set up, and we would like to hear about it at {PROBLEMS}.")
NO_IDEA = ("Something went wrong that this installer does not know: double-click Install.bat once more, and if it says this again, please report it "
           f"at {PROBLEMS}, which everybody can read, and add the file {LOG} from this folder, which shows your Windows user name.")


class Trouble(Exception):
    """What went wrong and what to do, in one sentence."""


def on_network(folder) -> bool:
    return str(folder).startswith("\\\\")


def inside_a_zip(folder) -> bool:
    """Windows, WinRAR and 7-Zip run a file out of a zip from a folder of their own, which they delete afterwards."""
    return bool(re.search(r"\\temp\\(?:[^\\]*\.zip(?:\.\w+)?|rar\$[^\\]*|7z[a-z][0-9a-f]+)(?:\\|$)", str(folder), re.I))


def too_long(folder) -> bool:
    return len(str(folder)) + 1 + LONGEST_INSIDE > LONGEST


def why(log: str) -> str:
    if sys.platform == "win32" and ctypes.FormatError(4551).strip() in log:
        return SMART
    if "Errno 28" in log or "No space left" in log:
        return DISK_FULL
    if re.search(r"No module named '(workbench|qs7)\b|from '(workbench|qs7)\b|The font file|No such file.*reference", log):
        return UNPACK
    return IN_USE if re.search(r"WinError (5|32)\b|Errno 13", log) else NO_IDEA


def check(root: Path) -> None:
    if sys.version_info[:2] != (3, 12) or "AMD64" not in sys.version:        # not the 32-bit one, and not the one for ARM processors
        raise Trouble(WRONG_PYTHON)
    if inside_a_zip(root):
        raise Trouble(IN_ZIP)
    if too_long(root):
        raise Trouble(TOO_LONG)
    try:
        (root / LOG).write_text(f"{NAME}, Python {sys.version}, Windows {sys.getwindowsversion().build}\n", encoding="utf-8")
    except OSError:
        raise Trouble(READ_ONLY) from None


def note(root: Path, text: str) -> None:
    with contextlib.suppress(OSError), (root / LOG).open("a", encoding="utf-8") as f:
        f.write(text + "\n")


@contextlib.contextmanager
def alone(root: Path):
    """A second double click must not work on the same files at the same time."""
    import msvcrt
    (root / "parts").mkdir(exist_ok=True)
    with (root / "parts" / "busy").open("w") as f:
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Trouble(TWICE) from None
        yield


def clean() -> dict[str, str]:
    """What another Python program may have set for itself must not reach ours."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "PIP_"))} | {"PIP_CONFIG_FILE": os.devnull}


def run(root: Path, *command, **env) -> None:
    """Runs it, with a dot every few seconds. What it says goes into the log."""
    with (root / LOG).open("a", encoding="utf-8") as f:
        f.write(f"\n> {' '.join(map(str, command))}\n")
        f.flush()
        start = f.tell()
        work = subprocess.Popen(command, cwd=root, env=clean() | {"PYTHONIOENCODING": "utf-8"} | env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        while True:
            try:
                failed = work.wait(2)
                break
            except subprocess.TimeoutExpired:
                print(".", end="", flush=True)
    if failed:
        raise Trouble(why((root / LOG).read_bytes()[start:].decode("utf-8", "replace")))


def listed(root: Path) -> list[tuple[int, str, str]]:
    """Size, checksum and address of each part."""
    lines = (line.split() for line in (root / "setup" / "parts.txt").read_text(encoding="utf-8").splitlines() if not line.startswith("#"))
    return [(int(size), digest, url) for size, digest, url in lines]


def older_addresses_first() -> None:
    """Where the newer kind (IPv6) is set up but broken, each connection would wait for a dead one first."""
    ask = socket.getaddrinfo
    socket.getaddrinfo = lambda *a, **k: sorted(ask(*a, **k), key=lambda one: one[0] != socket.AF_INET)


def secure() -> ssl.SSLContext:
    """Windows' certificates and pip's: a new PC does not have all of them yet."""
    known = ssl.create_default_context()
    with contextlib.suppress(ImportError, OSError):
        from pip._vendor import certifi
        known.load_verify_locations(certifi.where())
    return known


def get(url: str, file: Path, size: int, digest: str, show) -> None:
    """One part. A connection that breaks off, stalls or crawls is given up, and the next one goes on where it stopped."""
    part, misses, damaged, answered, gained = file.with_name(file.name + ".part"), 0, 0, False, monotonic()
    if file.exists():
        file.replace(part)
    while True:
        had = have = part.stat().st_size if part.exists() else 0
        if have >= size:
            with part.open("rb") as f:
                right = hashlib.file_digest(f, "sha256").hexdigest() == digest
            if right:
                part.replace(file)
                return show(size)
            part.unlink()
            had = have = size           # nothing gained by that one
            misses, damaged, why_not = misses + 1, damaged + 1, "damaged"
        else:
            why_not, goes_on = "broke off", not had
            show(have, waiting=True)
            try:
                ask = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
                with urllib.request.urlopen(ask, timeout=PATIENCE, context=secure()) as answer, part.open("ab" if answer.status == 206 else "wb") as f:
                    answered, have, goes_on = True, f.tell(), goes_on or answer.status == 206
                    since, mark = monotonic(), have
                    while block := answer.read(BLOCK):
                        f.write(block)
                        have += len(block)
                        show(min(have, size))
                        if (now := monotonic()) - since >= PATIENCE:
                            if have - mark < CRAWL * (now - since):
                                why_not = "crawled"
                                break
                            since, mark = now, have
            except (OSError, http.client.HTTPException) as e:
                if isinstance(e, PermissionError) or getattr(e, "errno", None) == 28:
                    raise                   # the disk, not the internet
                why_not, answered = repr(e), answered or isinstance(e, urllib.request.HTTPError) and e.code != 403
            if have >= size:
                continue
            if have > had and goes_on:
                misses, gained = 0, monotonic()
            else:
                misses += 1
        note(file.parent.parent, f"{file.name}: {why_not} at {have} of {size}")
        if misses > 5 or damaged > 2 or misses > 1 and monotonic() - gained > SILENCE:
            raise Trouble(CUT_OFF if answered else NO_INTERNET)
        if misses:
            show(min(have, size), waiting=True)
            sleep(2 ** (misses - 1))


def fetch(root: Path) -> list[Path]:
    """All the parts, into the folder parts. What is there and right stays."""
    parts, files, before = listed(root), [], 0
    whole = round(sum(size for size, _, _ in parts) / 1e6)

    def show(have: int, waiting: bool = False) -> None:
        text = f"\r  1 of 3  Getting the parts: {(before + have) // 1_000_000:3} of {whole} MB {'(waiting for an answer)' if waiting else ' ' * 23}"
        if text != show.last:
            print(text, end="", flush=True)
            show.last = text
    show.last = ""
    for size, digest, url in parts:
        files.append(root / "parts" / url.rsplit("/", 1)[1])
        get(url, files[-1], size, digest, show)
        before += size
    print(f"\r  1 of 3  Getting the parts: all {whole} MB are here{' ' * 23}")
    return files


def desktop() -> Path:
    if there := os.environ.get("QS7_TEST_DESKTOP"):
        return Path(there)
    known = (ctypes.c_ubyte * 16)(*bytes.fromhex("3accbfb42cdb4c42b0297fe99a87c641"))        # Windows' own name for the desktop, wherever it was moved to
    found = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(known, 0, None, ctypes.byref(found)):
        raise OSError("no desktop")
    path = Path(found.value)
    ctypes.windll.ole32.CoTaskMemFree(found)
    return path


def make_icon(root: Path) -> Path:
    """A shortcut made by Windows itself (IShellLink), without another program in between."""
    path, com = desktop() / f"{NAME}.lnk", ctypes.windll.ole32
    guid = lambda text: (ctypes.c_ubyte * 16)(*bytes.fromhex(text))
    shell_link, i_shell_link, i_file = (guid(t) for t in ("0114020000000000c000000000000046", "f914020000000000c000000000000046", "0b01000000000000c000000000000046"))

    def call(thing, number: int, *values) -> None:
        table = ctypes.cast(ctypes.cast(thing, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        kinds = [ctypes.c_wchar_p if isinstance(v, str) else ctypes.c_int if isinstance(v, int) else ctypes.c_void_p for v in values]
        if (code := ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *kinds)(table[number])(thing, *values)) < 0:
            raise OSError(f"icon, step {number}: {code & 0xFFFFFFFF:08X}")
    com.CoInitialize(None)
    link, file = ctypes.c_void_p(), ctypes.c_void_p()
    if com.CoCreateInstance(shell_link, None, 1, i_shell_link, ctypes.byref(link)) < 0:
        raise OSError("icon")
    call(link, 20, str(root / ".venv" / "Scripts" / "pythonw.exe"))
    call(link, 11, "-E -m workbench")          # -E: without what another program has set for Python
    call(link, 9, str(root))
    call(link, 7, "Build projects out of the sounds of the QS7")
    call(link, 17, str(root / "workbench" / "assets" / "icon.ico"), 0)
    call(link, 0, ctypes.cast(i_file, ctypes.c_void_p), ctypes.cast(ctypes.byref(file), ctypes.c_void_p))
    call(file, 6, str(path), 1)
    for thing in (file, link):
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(ctypes.cast(ctypes.cast(thing, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))[2])(thing)
    return path


TRY = """
import PySide6.QtWidgets, workbench.__main__, mido, rtmidi
from PySide6.QtCore import QLibraryInfo, QPluginLoader
windows = QPluginLoader(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath) + "/platforms/qwindows.dll")
if not windows.load():          # Qt itself would put up a box and wait for a click
    raise SystemExit("The part that opens windows: " + windows.errorString())
app = PySide6.QtWidgets.QApplication([])
workbench.__main__.load_fonts()
"""


def try_out(root: Path, python: Path) -> None:
    """Everything the icon will need, also the part of Qt that opens windows. No window appears."""
    if not python.with_name("pythonw.exe").exists():        # what the icon opens
        raise Trouble(NO_IDEA)
    run(root, python, "-c", TRY)


def build(root: Path, python: Path) -> None:
    if on_network(root):
        raise Trouble(ON_NETWORK)
    if shutil.disk_usage(root).free < ROOM:
        raise Trouble(DISK_FULL)
    files = fetch(root)
    print("  2 of 3  Putting them together ", end="", flush=True)
    here = {"TEMP": str(root / "parts"), "TMP": str(root / "parts")}         # so that a closed window leaves nothing behind elsewhere
    run(root, sys.executable, "-m", "venv", "--clear", root / ".venv", **here)
    run(root, python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--no-cache-dir", "--progress-bar", "off", "--no-index", "--no-deps", *files, **here)
    print("\n  3 of 3  Trying it out ", end="", flush=True)
    try_out(root, python)
    print()


def icon_opens() -> Path | None:
    """The folder that the icon on the desktop opens now, if there is one."""
    data = (desktop() / f"{NAME}.lnk").read_bytes()
    for start in (0, 1):            # the text in it may begin at an odd place
        if found := re.search(r'((?:[A-Za-z]:|\\)\\[^\0-\x1f:"<>|*?]+)\\workbench\\assets\\icon\.ico', data[start:].decode("utf-16-le", "replace")):
            return Path(found[1])
    return None


def install(root: Path) -> None:
    check(root)
    python, done, wanted = root / ".venv" / "Scripts" / "python.exe", root / ".venv" / "done", (root / "setup" / "parts.txt").read_text(encoding="utf-8")
    with alone(root):
        for program in python.parent.glob("python*.exe"):
            try:
                program.open("r+b").close()         # Windows refuses that while it runs
            except PermissionError:
                raise Trouble(IN_USE) from None
        for old in [p for name in ("qs7", "workbench") for p in (root / name).rglob("__pycache__")]:        # all files in the zip have one date, so
            shutil.rmtree(old, ignore_errors=True)                                                          # Python would not notice every change
        whole = done.exists() and done.read_text(encoding="utf-8") == wanted
        if whole:
            print("  Everything is here already. Trying it out ", end="", flush=True)
            try:
                try_out(root, python)
                print()
            except (Trouble, OSError) as e:
                if str(e) in (SMART, UNPACK):         # fetching would not help
                    raise
                print("\n  A part is missing or damaged, so it is all put together anew.")
                whole = False
        if not whole:
            build(root, python)
            done.write_text(wanted, encoding="utf-8")
        old = None
        with contextlib.suppress(OSError):
            old = icon_opens()
        try:
            make_icon(root)
        except OSError:
            print(f'\n  Ready. The icon could not be put on the desktop: start the program with "{NAME}.bat" in this folder.')
        else:
            print(f"\n  Ready. Double-click the icon {NAME} on your desktop.\n  If it ever does nothing, double-click Install.bat again: that puts it right.")
    shutil.rmtree(root / "parts", ignore_errors=True)
    print(f"\n  Your projects and backups will be kept in this folder, so leave it where it is:\n  {root}")
    if old and old.exists() and not old.samefile(root):
        note(root, f"The icon opened {old} before.")
        print(f"\n  Until now the icon opened another folder:\n  {old}\n  If your projects are in that one, do not delete it. Copy its folders projects, backups and library\n"
              "  and the files config.json and workbench.json into this one.")
    if "downloads" in (part.lower() for part in root.parts):
        print("\n  It is in Downloads. If you ever clear that out, move this folder somewhere else first\n  and double-click Install.bat there once more.")


def let_clicks_pass() -> None:
    """In the older black window a click marks text, and everything stands still until a key is pressed. For this window only."""
    windows, mode = ctypes.windll.kernel32, ctypes.c_ulong()
    keyboard = ctypes.c_void_p(windows.GetStdHandle(-10))
    if windows.GetConsoleMode(keyboard, ctypes.byref(mode)):
        windows.SetConsoleMode(keyboard, mode.value & ~0x40 | 0x80)


def main() -> int:
    sys.stdout.reconfigure(errors="replace")
    trouble = ""
    try:
        let_clicks_pass()
        older_addresses_first()
        install(ROOT)
    except Trouble as e:
        trouble = str(e)
    except KeyboardInterrupt:
        trouble = STOPPED
    except Exception as e:
        note(ROOT, traceback.format_exc())
        trouble = why(str(e)) if isinstance(e, OSError) else NO_IDEA
    if trouble:
        print("\n\n  It is not ready yet.\n\n" + textwrap.fill(trouble, 90, initial_indent="  ", subsequent_indent="  ", break_on_hyphens=False))
    if "--from-bat" not in sys.argv:        # double-clicked by itself: keep the window open
        try:
            input("\n  Press Enter to close this window.")
        except EOFError:
            pass
    return 1 if trouble else 0


if __name__ == "__main__":
    sys.exit(main())
