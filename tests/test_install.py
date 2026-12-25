"""The installer's own decisions. The real run, with a download, is tried by hand in a folder with a space in its name."""
import ctypes
import hashlib
import http.server
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import ROOT

HOME = ROOT / "tools/public" if (ROOT / "tools/public").exists() else ROOT       # the second in the public project
sys.path.insert(0, str(HOME / "setup"))
import install as i  # noqa: E402

make_icon = i.make_icon


def one_sentence(text: str) -> bool:
    return len(re.findall(r"[.!?](?=\s|$)", text)) == 1 and text.endswith(".") and text.isascii()


@pytest.mark.parametrize("text", [i.IN_ZIP, i.TOO_LONG, i.NO_INTERNET, i.WRONG_PYTHON, i.READ_ONLY, i.DISK_FULL, i.IN_USE, i.CUT_OFF, i.TWICE, i.STOPPED, i.ON_NETWORK, i.UNPACK,
                                  i.SMART.replace(i.PROBLEMS, "ADDRESS"), i.NO_IDEA.replace(i.PROBLEMS, "ADDRESS").replace(i.LOG, "LOG")])
def test_every_trouble_is_one_plain_sentence(text):
    assert one_sentence(text), text
    assert not re.search(r"venv|pip\b|exception|error|module|path variable", text, re.I)


@pytest.mark.parametrize("folder, inside", [
    (r"D:\AppData\Local\Temp\Temp1_QS7-Workbench.zip\QS7 Workbench", True),
    (r"D:\AppData\Local\Temp\3f2a9c1e-0b1d-4c5e-9f00-aa12bb34cc56_QS7-Workbench.zip.c56\QS7 Workbench", True),
    (r"D:\AppData\Local\Temp\Rar$EXa1234.5678\QS7 Workbench", True),
    (r"D:\AppData\Local\Temp\7zO4C2B1A00\QS7 Workbench", True),
    (r"D:\Downloads\QS7-Workbench\QS7 Workbench", False),
    (r"D:\Downloads\QS7-Workbench.zip unpacked\QS7 Workbench", False),
    (r"C:\Temp\QS7 Workbench (1)", False)])
def test_still_inside_the_zip(folder, inside):
    assert i.inside_a_zip(folder) is inside


@pytest.mark.skipif(not (ROOT / ".venv/Lib/site-packages/PySide6").exists(), reason="nothing is installed here to measure")
def test_how_long_the_folder_may_be_fits_what_gets_installed():
    packages = ROOT / ".venv/Lib/site-packages"
    longest = max(len(str(p.relative_to(ROOT))) for name in ("PySide6", "shiboken6", "mido", "rtmidi", "pip") for p in (packages / name).rglob("*"))
    assert longest <= i.LONGEST_INSIDE <= longest + 5
    assert i.too_long("C:\\" + "x" * 115) and not i.too_long("C:\\" + "x" * 100)


def test_who_is_asked_for_the_log_is_told_that_it_goes_public_and_shows_the_user_name():
    assert "everybody can read" in i.NO_IDEA and "user name" in i.NO_IDEA and "once more" in i.NO_IDEA


@pytest.mark.parametrize("log, said", [
    ("ERROR: Could not install packages due to an OSError: [Errno 28] No space left on device", i.DISK_FULL),
    ("ERROR: Could not install packages due to an OSError: [WinError 5] Access is denied: 'Qt6Core.dll'", i.IN_USE),
    ("ERROR: Could not install packages due to an OSError: [WinError 32] The process cannot access the file", i.IN_USE),
    ("ModuleNotFoundError: No module named 'workbench.theme'", i.UNPACK), ("ImportError: cannot import name 'sim' from 'qs7' (unknown location)", i.UNPACK),
    ("RuntimeError: The font file sofia-400.ttf is missing or damaged.", i.UNPACK),
    (r"FileNotFoundError: [Errno 2] No such file or directory: 'D:\\QS7 Workbench\\reference\\waveforms.json'", i.UNPACK), ("ModuleNotFoundError: No module named 'rtmidi'", i.NO_IDEA),
    ("ERROR: something new", i.NO_IDEA)])
def test_what_went_wrong_in_this_folder(log, said):
    assert i.why(log) == said


def test_the_list_of_parts_is_what_the_program_asks_for():
    """setup/parts.txt says where each part comes from and what it must be, letter by letter; requirements.txt is for programmers."""
    parts = i.listed(HOME)
    names = {re.sub(r"[-_.]+", "-", url.rsplit("/", 1)[1].split("-")[0]).lower(): url.rsplit("/", 1)[1].split("-")[1] for _, _, url in parts}
    asked = dict(re.findall(r"^([\w.-]+)==([\w.]+)", (ROOT / "requirements.txt").read_text().replace("_", "-").lower(), re.M))
    assert asked.items() <= names.items() and names.keys() - asked.keys() == {"shiboken6", "packaging"}, "and what those need themselves"
    assert all(url.startswith("https://files.pythonhosted.org/packages/") and url.endswith(".whl") and len(digest) == 64 and size > 10_000 for size, digest, url in parts)
    assert all(url.endswith(("-none-any.whl", "-win_amd64.whl")) for _, _, url in parts)


@pytest.mark.skipif(not (ROOT / ".venv/Lib/site-packages/PySide6").exists(), reason="nothing is installed here to compare with")
def test_the_list_of_parts_is_what_the_program_was_tried_with():
    from importlib.metadata import version
    for _, _, url in i.listed(HOME):
        name, number = url.rsplit("/", 1)[1].split("-")[:2]
        assert version(name) == number


# The download, from a server on this PC

THING = bytes(range(256)) * 1200        # 307 kB


@pytest.fixture
def server(monkeypatch):
    """Answers as told in .plan, one word for each connection, and then properly."""
    class Answer(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            word = it.plan.pop(0) if it.plan else "all"
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            it.asked.append(start)
            if word in ("busy", "refused"):
                return self.send_error(503 if word == "busy" else 403)
            if word == "no ranges":
                start = 0
            if word.startswith("page"):         # somebody in between answers with a page of his own
                self.send_response(200)
                self.end_headers()
                return self.wfile.write(b"x" * int(word[4:]))
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(THING) - start))
            self.end_headers()
            rest = THING[start:]
            if word == "wrong":
                rest = bytes(len(rest))
            if word == "wrong end":
                rest = rest[:-1] + b"x"
            if word in ("cut", "stall"):
                rest = rest[:100_000]
            if word == "crawl":
                for at in range(0, 60):
                    try:
                        self.wfile.write(rest[at * 1000:at * 1000 + 1000])
                    except OSError:
                        return
                    time.sleep(.02)
                return
            self.wfile.write(rest)
            if word == "stall":
                self.wfile.flush()
                time.sleep(1)
    it = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    it.plan, it.asked, it.url = [], [], f"http://127.0.0.1:{it.server_port}/thing-1.0-py3-none-any.whl"
    monkeypatch.setattr(i, "PATIENCE", .3)
    monkeypatch.setattr(i, "sleep", lambda s: it.waited.append(s))
    it.waited = []
    monkeypatch.setenv("no_proxy", "*")
    threading.Thread(target=it.serve_forever, args=(.02,), daemon=True).start()
    yield it
    it.shutdown()
    it.server_close()


def get(server, folder, seen=None, digest=hashlib.sha256(THING).hexdigest()):
    i.get(server.url, folder / "thing.whl", len(THING), digest, (lambda have, waiting=False: seen.append(have)) if seen is not None else lambda *_, **__: None)
    return (folder / "thing.whl").read_bytes()


def test_a_download_in_one_go(server, tmp_path):
    seen = []
    assert get(server, tmp_path, seen) == THING and server.asked == [0]
    assert seen == sorted(seen) and seen[-1] == len(THING) and len(seen) > 5, "and he sees it grow"
    assert get(server, tmp_path) == THING and server.asked == [0], "what is there and right is not fetched again"


@pytest.mark.parametrize("word", ["cut", "stall"])
def test_a_download_that_breaks_off_goes_on_where_it_stopped(server, tmp_path, word):
    """The first real try with the final zip ended after one stall in the middle of 82 MB, with "does not know"."""
    server.plan = [word, word]
    assert get(server, tmp_path) == THING
    assert len(server.asked) == 3 and 0 < server.asked[1] < server.asked[2] and server.asked[2] > 150_000


def test_a_connection_that_crawls_is_given_up_for_a_new_one(server, tmp_path, monkeypatch):
    """On that same morning one connection crawled at 13 KB/s for ten minutes, and a new one had it all in seconds."""
    monkeypatch.setattr(i, "CRAWL", 200_000)
    monkeypatch.setattr(i, "BLOCK", 1000)
    server.plan = ["crawl"]
    assert get(server, tmp_path) == THING
    assert len(server.asked) == 2 and server.asked[1] > 0


def test_a_window_closed_in_the_middle_loses_nothing(server, tmp_path):
    (tmp_path / "thing.whl.part").write_bytes(THING[:200_000])
    assert get(server, tmp_path) == THING and server.asked == [200_000]


def test_a_server_that_only_sends_all_of_it(server, tmp_path):
    (tmp_path / "thing.whl.part").write_bytes(THING[:200_000])
    server.plan = ["no ranges"]
    assert get(server, tmp_path) == THING


def test_what_arrives_damaged_is_fetched_again_and_never_used(server, tmp_path):
    server.plan = ["wrong"]
    assert get(server, tmp_path) == THING and server.asked == [0, 0]
    (tmp_path / "thing.whl").write_bytes(THING[:-1] + b"x")
    assert get(server, tmp_path) == THING, "also when it lay here already"
    server.plan = ["wrong"] * 20
    (tmp_path / "thing.whl").unlink()
    with pytest.raises(i.Trouble, match=re.escape(i.CUT_OFF)):
        get(server, tmp_path)
    assert not (tmp_path / "thing.whl").exists()


@pytest.mark.parametrize("plan", [["cut", "wrong end"] * 30, ["page2600", "page2601"] * 30], ids=["damaged and cut in turn", "pages of changing length"])
def test_it_never_goes_round_for_ever(server, tmp_path, plan):
    server.plan = plan
    with pytest.raises(i.Trouble, match=re.escape(i.CUT_OFF)):
        get(server, tmp_path)
    assert len(server.asked) < 12


@pytest.mark.parametrize("word, said", [("busy", i.CUT_OFF), ("refused", i.NO_INTERNET)])
def test_an_address_that_answers_with_an_error(server, tmp_path, word, said):
    """One that is out of order needs patience. One that refuses is a filter in between, and that sentence names the firewall."""
    server.plan = [word] * 20
    with pytest.raises(i.Trouble, match=re.escape(said)):
        get(server, tmp_path)


def test_he_sees_from_the_first_moment_that_it_waits(server, tmp_path):
    said = []
    i.get(server.url, tmp_path / "thing.whl", len(THING), hashlib.sha256(THING).hexdigest(), lambda have, waiting=False: said.append((have, waiting, len(server.asked))))
    assert said[0] == (0, True, 0) and not said[1][1]


def test_silence_ends_after_some_minutes(tmp_path, monkeypatch):
    """An address that swallows everything costs 20 seconds for each of its numbers, in each try."""
    clock = [0.0]

    def nothing(*_, **__):
        clock[0] += 80
        raise TimeoutError("timed out")
    monkeypatch.setattr(i.urllib.request, "urlopen", nothing)
    monkeypatch.setattr(i, "monotonic", lambda: clock[0])
    monkeypatch.setattr(i, "sleep", lambda s: None)
    with pytest.raises(i.Trouble, match=re.escape(i.NO_INTERNET)):
        i.get("https://x/thing.whl", tmp_path / "thing.whl", 10, "", lambda *_, **__: None)
    assert 160 <= clock[0] <= 300


def test_the_older_kind_of_address_comes_first(monkeypatch):
    """Where the newer kind (IPv6) is set up but broken, every part would wait 80 seconds."""
    import socket
    found = [(socket.AF_INET6, 1), (socket.AF_INET, 2), (socket.AF_INET6, 3), (socket.AF_INET, 4)]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_, **__: list(found))
    i.older_addresses_first()
    assert [n for _, n in socket.getaddrinfo("x", 443)] == [2, 4, 1, 3]


def test_the_counter_stays_on_its_line(tmp_path, monkeypatch, capsys):
    """In a window of 80 letters a longer line would wrap, and every MB would get a line of its own."""
    (tmp_path / "setup").mkdir()
    (tmp_path / "setup/parts.txt").write_text("200000000 a https://x/one-1-py3-none-any.whl\n")

    def get(url, file, size, digest, show):
        show(0, waiting=True)
        show(size)
    monkeypatch.setattr(i, "get", get)
    i.fetch(tmp_path)
    out = capsys.readouterr().out
    assert "waiting" in out and "200 of 200 MB" in out and all(len(line) < 80 for line in re.split(r"[\r\n]", out))


def test_a_short_outage_is_waited_through_and_a_long_one_is_named(server, tmp_path):
    server.plan = ["busy"] * 3
    assert get(server, tmp_path) == THING and server.waited == sorted(server.waited) and len(server.waited) == 3
    (tmp_path / "thing.whl").unlink()
    server.plan = ["cut"] + ["busy"] * 20
    with pytest.raises(i.Trouble, match=re.escape(i.CUT_OFF)):
        get(server, tmp_path)
    assert (tmp_path / "thing.whl.part").stat().st_size > 50_000, "and the next run goes on from there"


def test_no_internet_at_all(tmp_path, monkeypatch):
    monkeypatch.setattr(i, "sleep", lambda s: None)
    monkeypatch.setenv("no_proxy", "*")
    monkeypatch.setattr(i, "PATIENCE", .2)
    with pytest.raises(i.Trouble, match=re.escape(i.NO_INTERNET)):
        i.get("http://127.0.0.1:9/thing.whl", tmp_path / "thing.whl", 10, "", lambda *_, **__: None)


def test_a_full_disk_is_not_taken_for_a_bad_connection(server, tmp_path):
    def full(have, waiting=False):
        if have:
            raise OSError(28, "No space left on device")
    with pytest.raises(OSError, match="No space"):
        i.get(server.url, tmp_path / "thing.whl", len(THING), "", full)
    assert len(server.asked) == 1


# The whole run, with stand-ins for the slow steps

@pytest.fixture
def folder(tmp_path, monkeypatch, capsys):
    """An unpacked program, a desktop, and .did: what the installer did."""
    root = tmp_path / "QS7 Workbench"
    (root / "setup").mkdir(parents=True)
    (tmp_path / "desk").mkdir()
    (root / "setup/parts.txt").write_text("1 a https://x/one-1-py3-none-any.whl\n")
    monkeypatch.setenv("QS7_TEST_DESKTOP", str(tmp_path / "desk"))
    did, broken = [], []

    def fetch(root):
        did.append("fetch")
        if "fetch" in broken:
            raise i.Trouble(i.CUT_OFF)
        (root / "parts/one-1-py3-none-any.whl").write_bytes(b"1")
        return [root / "parts/one-1-py3-none-any.whl"]

    def run(root, *command, **env):
        step = "python" if "venv" in command else "parts" if "pip" in command else "try"
        did.append(step)
        if step == "python":
            shutil.rmtree(root / ".venv", ignore_errors=True)
            (root / ".venv/Scripts").mkdir(parents=True)
            (root / ".venv/Scripts/python.exe").write_bytes(b"")
            (root / ".venv/Scripts/pythonw.exe").write_bytes(b"")
        if step in broken:
            raise i.Trouble(broken_with.get(step, i.NO_IDEA))
    broken_with = {}
    monkeypatch.setattr(i, "fetch", fetch)
    monkeypatch.setattr(i, "run", run)
    monkeypatch.setattr(i, "make_icon", lambda root: did.append("icon"))
    root_ = type("Folder", (), dict(root=root, did=did, broken=broken, broken_with=broken_with, desk=tmp_path / "desk"))

    def go():
        did.clear()
        capsys.readouterr()
        try:
            i.install(root)
            return capsys.readouterr().out
        except i.Trouble as e:
            return str(e)
    root_.go = staticmethod(go)
    return root_


def test_the_first_run_and_the_second(folder):
    assert "Ready" in folder.go() and folder.did == ["fetch", "python", "parts", "try", "icon"]
    assert not (folder.root / "parts").exists(), "the downloads are not needed any more"
    assert "Ready" in folder.go() and folder.did == ["try", "icon"], "a second run only looks whether all is well"


@pytest.mark.parametrize("step", ["python", "parts", "try"])
def test_whatever_broke_off_the_next_run_starts_with_a_clean_python(folder, step):
    """A window closed while Python's own files were being written left something that no later run repaired."""
    folder.broken.append(step)
    assert folder.go() == i.NO_IDEA and not (folder.root / ".venv/done").exists()
    folder.broken.clear()
    assert "Ready" in folder.go() and folder.did == ["fetch", "python", "parts", "try", "icon"]


def test_a_part_that_a_virus_scanner_took_away_is_put_back(folder):
    folder.go()
    broken_once = [i.NO_IDEA]
    run = i.run

    def once(root, *command, **env):
        run(root, *command, **env)
        if broken_once and "venv" not in command and "pip" not in command:
            raise i.Trouble(broken_once.pop())
    i.run, before = once, i.run
    try:
        said = folder.go()
    finally:
        i.run = before
    assert "Ready" in said and "missing" in said and folder.did == ["try", "fetch", "python", "parts", "try", "icon"]


def test_what_windows_blocks_is_not_fetched_again_for_nothing(folder):
    folder.go()
    folder.broken.append("try")
    folder.broken_with["try"] = i.SMART
    assert folder.go() == i.SMART and folder.did == ["try"]


def test_an_update_without_internet_leaves_the_working_program_alone(folder):
    folder.go()
    (folder.root / "setup/parts.txt").write_text("1 a https://x/two-2-py3-none-any.whl\n")
    folder.broken.append("fetch")
    for _ in range(2):
        assert folder.go() == i.CUT_OFF and folder.did == ["fetch"] and (folder.root / ".venv/Scripts/pythonw.exe").exists()
    folder.broken.clear()
    assert "Ready" in folder.go() and folder.did == ["fetch", "python", "parts", "try", "icon"]


def test_old_compiled_files_go(folder):
    """Every file in the zip has the same date, so Python would not notice a change that keeps the length."""
    old = folder.root / "workbench/pages/__pycache__"
    old.mkdir(parents=True)
    (old / "mixer.cpython-312.pyc").write_bytes(b"old")
    folder.go()
    assert not old.exists()


windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@windows
def test_an_open_program_is_noticed_before_anything_is_touched(folder):
    folder.go()
    shutil.copy(Path(sys.base_prefix) / "python.exe", folder.root / ".venv/Scripts/pythonw.exe")
    dll = f"python3{sys.version_info[1]}.dll"
    for name in (dll, "vcruntime140.dll"):
        shutil.copy(Path(sys.base_prefix) / name, folder.root / ".venv/Scripts" / name)
    running = subprocess.Popen([folder.root / ".venv/Scripts/pythonw.exe", "-c", "import time; print(1, flush=True); time.sleep(60)"], stdout=subprocess.PIPE,
                               env=os.environ | {"PYTHONHOME": sys.base_prefix})
    try:
        running.stdout.readline()
        assert folder.go() == i.IN_USE and not folder.did
    finally:
        running.kill()
        running.wait()
    assert "Ready" in folder.go()


def test_a_program_that_lost_a_file_of_its_own_is_unpacked_again_not_fetched(folder):
    folder.go()
    folder.broken.append("try")
    folder.broken_with["try"] = i.UNPACK
    assert folder.go() == i.UNPACK and folder.did == ["try"]


def test_on_a_network_drive_a_working_program_stays(folder, monkeypatch):
    """pip turns such an address into a wrong one, and by then the old one was gone."""
    folder.go()
    (folder.root / "setup/parts.txt").write_text("1 a https://x/two-2-py3-none-any.whl\n")
    monkeypatch.setattr(i, "on_network", lambda root: True)
    assert folder.go() == i.ON_NETWORK and not folder.did and (folder.root / ".venv/done").exists()
    assert i.on_network


@pytest.mark.parametrize("path, there", [(r"\\server\music\QS7 Workbench", True), (r"D:\Music\QS7 Workbench", False)])
def test_what_a_network_drive_is(path, there):
    assert i.on_network(path) is there


def test_the_file_behind_the_icon_belongs_to_the_trial(tmp_path, monkeypatch):
    monkeypatch.setattr(i, "run", lambda *_, **__: None)
    python = tmp_path / "python.exe"
    with pytest.raises(i.Trouble):
        i.try_out(tmp_path, python)
    (tmp_path / "pythonw.exe").write_bytes(b"")
    i.try_out(tmp_path, python)


@windows
def test_a_second_window_is_told_to_wait(folder):
    with i.alone(folder.root):
        assert folder.go() == i.TWICE and not folder.did
    assert "Ready" in folder.go()


@windows
@pytest.mark.parametrize("path", [r"D:\Music\QS7 Workbench", r"\\server\music\M\u00fcller & Co\QS7 Workbench"])
def test_where_the_icon_leads(folder, monkeypatch, path):
    """The path may lie at an even or an odd place in the file."""
    text = (path.replace(r"\u00fc", "\u00fc") + r"\workbench\assets\icon.ico").encode("utf-16-le")
    for before in (b"", b"x", b"xx\0"):
        (folder.desk / "QS7 Workbench.lnk").write_bytes(b"L\0" + before + b"\0\0" + text + b"\0\0")
        assert str(i.icon_opens()) == path.replace(r"\u00fc", "\u00fc")


@windows
def test_an_icon_that_opened_another_folder_is_named(folder, tmp_path, monkeypatch):
    """Whoever unpacks a new version beside the old one finds the program empty, and must know where his projects are."""
    old = tmp_path / "Rock & M\u00fcller" / "QS7 Workbench"
    (old / ".venv/Scripts").mkdir(parents=True)
    make_icon(old)
    monkeypatch.setattr(i, "make_icon", make_icon)
    said = folder.go()
    assert "Ready" in said and str(old) in said and "projects" in said and "config.json" in said and str(old) in (folder.root / i.LOG).read_text(encoding="utf-8")
    assert "another folder" not in folder.go(), "now it is this one"
    make_icon(old)
    shutil.rmtree(old)
    assert "another folder" not in folder.go(), "after a move of this folder there is no other one"


@pytest.mark.parametrize("error, said, logged", [
    (KeyboardInterrupt(), i.STOPPED, False), (ValueError("strange proxy"), i.NO_IDEA, True), (FileNotFoundError(2, "gone", "python.exe"), i.NO_IDEA, True),
    (PermissionError(13, "Permission denied"), i.IN_USE, True), (i.Trouble(i.TOO_LONG), i.TOO_LONG, False)])
def test_nothing_ends_in_programmers_text(tmp_path, monkeypatch, capsys, error, said, logged):
    def install(root):
        (root / i.LOG).write_text("first line\n")
        raise error
    monkeypatch.setattr(i, "ROOT", tmp_path)
    monkeypatch.setattr(i, "install", install)
    monkeypatch.setattr(sys, "argv", ["install.py", "--from-bat"])
    assert i.main() == 1
    out = " ".join(capsys.readouterr().out.split())
    assert "not ready yet" in out and said in out and "Traceback" not in out
    assert ("Traceback" in (tmp_path / i.LOG).read_text()) is logged, "what he is asked to send must say what it was"


def test_settings_of_other_python_programs_stay_outside(monkeypatch):
    for name in ("PYTHONPATH", "PIP_NO_INDEX", "PIP_INDEX_URL", "pip_user"):
        monkeypatch.setenv(name, "x")
    env = i.clean()
    assert not [n for n in env if n.upper().startswith("PYTHON")] and [n for n in env if n.upper().startswith("PIP")] == ["PIP_CONFIG_FILE"]
    assert env["PIP_CONFIG_FILE"] == os.devnull, "so that pip reads no pip.ini either"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own words")
def test_smart_app_control_is_named():
    log = f"ImportError: DLL load failed while importing _rtmidi: {ctypes.FormatError(4551).strip()}"
    assert "Smart App Control" in i.why(log)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_icon(tmp_path, monkeypatch):
    desktop, folder = tmp_path / "test desktop", tmp_path / "Rock & Roll (1) M\u00fcller"
    desktop.mkdir()
    (folder / ".venv/Scripts").mkdir(parents=True)
    (folder / ".venv/Scripts/pythonw.exe").write_bytes(b"")
    monkeypatch.setenv("QS7_TEST_DESKTOP", str(desktop))
    for _ in range(2):          # the second one replaces the first
        link = i.make_icon(folder)
    assert link == desktop / "QS7 Workbench.lnk" and [p.name for p in desktop.iterdir()] == ["QS7 Workbench.lnk"]
    ask = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); [Console]::OutputEncoding = [Text.Encoding]::UTF8; "
           "$s.TargetPath; $s.Arguments; $s.WorkingDirectory; $s.IconLocation")
    monkeypatch.setenv("LINK", str(link))
    said = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, encoding="utf-8").stdout.splitlines()
    assert said == [str(folder / ".venv/Scripts/pythonw.exe"), "-E -m workbench", str(folder), str(folder / "workbench/assets/icon.ico") + ",0"]


def test_the_real_desktop_is_found_without_the_setting(monkeypatch):
    monkeypatch.delenv("QS7_TEST_DESKTOP", raising=False)
    assert i.desktop().is_dir()


def bat(folder, name="Install.bat", before_the_second_key=None, too_early=0, **env) -> subprocess.CompletedProcess:
    """As a double click starts it, on a PC where no Python can be found."""
    keep = {k: v for k, v in os.environ.items() if k.upper() not in ("PATH", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMW6432", "SYSTEMDRIVE")}
    clean = {"PATH": r"C:\Windows\System32", "LOCALAPPDATA": str(folder / "nothing"), "ProgramFiles": str(folder / "nothing"), "SystemDrive": str(folder / "nothing"),
             "QS7_TEST_DESKTOP": str(folder)} | ({} if before_the_second_key else {"QS7_TEST_NO_KEYS": "1"})
    command, env = f'cmd /d /c ""{folder / name}" "', keep | clean | env
    if not before_the_second_key:
        return subprocess.run(command, env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    with subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as p:
        said = ""
        while "Setup was successful" not in said:
            assert (line := p.stdout.readline()), said
            said += line
            if "Press a key" in line:
                p.stdin.write("x")
                p.stdin.flush()
        for _ in range(too_early):
            p.stdin.write("x")
            p.stdin.flush()
            while "close this window" not in (line := p.stdout.readline()):
                assert line, said
                said += line
            said += line
        before_the_second_key()
        rest, _ = p.communicate("x", timeout=60)
    return subprocess.CompletedProcess(command, p.returncode, said + rest, "")


@pytest.fixture
def unpacked(tmp_path):
    folder = tmp_path / "Rock & Roll (1)"
    (folder / "setup").mkdir(parents=True)
    (folder / "workbench").mkdir()
    (folder / "workbench/__main__.py").write_text("print('started')")
    (folder / "setup/install.py").write_text("import sys; print('running', sys.version_info[:2]); sys.exit(3)")
    for name in ("Install.bat", "QS7 Workbench.bat"):
        (folder / name).write_bytes((HOME / name).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))        # as in the zip
    return folder


@windows
def test_install_bat_alone_out_of_a_zip(unpacked):
    (unpacked / "setup/install.py").unlink()
    done = bat(unpacked)
    assert done.returncode == 1 and "Extract All" in done.stdout and not done.stderr


@windows
def test_no_python_says_what_to_click(unpacked):
    done = bat(unpacked)
    assert done.returncode == 1 and not done.stderr, done.stderr
    assert "python-3.12.10-amd64.exe" in done.stdout and "Install Now" in done.stdout and "Setup was successful" in done.stdout and "press a key" in done.stdout


def small_python(folder) -> None:
    """Something that is Python 3.12 and lies where "Install Now" puts it."""
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(sys.base_prefix) / "Lib/venv/scripts/nt/python.exe", folder / "python.exe")
    (folder / "pyvenv.cfg").write_text(f"home = {sys.base_prefix}\n")


@windows
@pytest.mark.skipif(sys.version_info[:2] != (3, 12), reason="looks for the 3.12 these tests run on")
@pytest.mark.parametrize("too_early", [0, 2])
def test_after_python_was_installed_a_key_is_enough(unpacked, too_early):
    done = bat(unpacked, before_the_second_key=lambda: small_python(unpacked / "nothing/Programs/Python/Python312"), too_early=too_early)
    assert "running (3, 12)" in done.stdout and done.returncode == 3, done.stdout
    assert done.stdout.count("not there yet") == too_early and done.stdout.count("the download starts") == 1, "a key too early must not fetch it once more"


@windows
def test_another_python_is_named(unpacked):
    (unpacked / "nothing/Programs/Python/Python314").mkdir(parents=True)
    (unpacked / "nothing/Programs/Python/Python314/python.exe").write_bytes(b"")
    done = bat(unpacked)
    assert done.returncode == 1 and "Python314" in done.stdout and "3.12" in done.stdout and "both can stay" in done.stdout


@windows
@pytest.mark.skipif(sys.version_info[:2] != (3, 12), reason="looks for the 3.12 these tests run on")
def test_python_is_found_on_the_path_and_the_result_is_handed_on(unpacked):
    done = bat(unpacked, PATH=sys.base_prefix + r";C:\Windows\System32")
    assert "running (3, 12)" in done.stdout and done.returncode == 3 and not done.stderr


@windows
@pytest.mark.skipif(sys.version_info[:2] != (3, 12), reason="looks for the 3.12 these tests run on")
@pytest.mark.parametrize("name", ["PYTHONHOME", "PYTHONPATH"])
def test_a_setting_of_another_program_does_not_hide_python(unpacked, name):
    (unpacked / "other").mkdir()
    (unpacked / "other/struct.py").write_text("print 'Python 2'")
    (unpacked / "other/encodings").mkdir()
    (unpacked / "other/encodings/__init__.py").write_text("print 'Python 2'")
    done = bat(unpacked, PATH=sys.base_prefix + r";C:\Windows\System32", **{name: str(unpacked / "other")})
    assert done.returncode == 3, done.stdout


@windows
def test_a_python_bat_does_not_end_the_window_without_a_word(unpacked):
    """pyenv puts a python.bat on the path, and a .bat that starts another one never comes back."""
    (unpacked / "shims").mkdir()
    (unpacked / "shims/python.bat").write_text("@exit /b 0\n")
    done = bat(unpacked, PATH=str(unpacked / "shims") + r";C:\Windows\System32")
    assert "needs Python 3.12" in done.stdout


@windows
@pytest.mark.parametrize("there", ["nothing", "half", "a part is missing", "the MIDI part is missing"])
def test_starting_before_installing(unpacked, there):
    if there != "nothing":
        small_python(unpacked / ".venv/Scripts")
        shutil.copy(unpacked / ".venv/Scripts/python.exe", unpacked / ".venv/Scripts/pythonw.exe")
    if "missing" in there:
        (unpacked / ".venv/done").write_text("")
        (unpacked / "workbench/__main__.py").write_text("from pathlib import Path\nif __name__ == '__main__':\n    Path('started').touch()\n")
        for name in ("mido.py", "rtmidi.py")[:1 if "MIDI" in there else 2]:         # the program asks for rtmidi only later
            (unpacked / name).write_text("")
    if there == "a part is missing":
        (unpacked / "workbench/__main__.py").write_text("import not_there")
    done = bat(unpacked, "QS7 Workbench.bat")
    assert done.returncode == 1 and "Install.bat" in done.stdout and not done.stderr
    time.sleep(.3)
    assert not (unpacked / "started").exists()


@windows
@pytest.mark.skipif(sys.version_info[:2] != (3, 12), reason="starts with the 3.12 these tests run on")
def test_starting_without_the_icon(unpacked):
    small_python(unpacked / ".venv/Scripts")
    shutil.copy(unpacked / ".venv/Scripts/python.exe", unpacked / ".venv/Scripts/pythonw.exe")
    (unpacked / ".venv/done").write_text("")
    (unpacked / "workbench/__main__.py").write_text("from pathlib import Path\nif __name__ == '__main__':\n    Path('started').touch()\n")
    for name in ("mido.py", "rtmidi.py"):
        (unpacked / name).write_text("")
    done = bat(unpacked, "QS7 Workbench.bat", PYTHONPATH=str(unpacked / "other"))
    until = time.monotonic() + 20
    while not (unpacked / "started").exists() and time.monotonic() < until:
        time.sleep(.05)
    assert done.returncode == 0 and (unpacked / "started").exists(), done.stdout


@windows
@pytest.mark.skipif(not (ROOT / ".venv/Lib/site-packages/PySide6").exists(), reason="nothing is installed here to try")
@pytest.mark.parametrize("there", [True, False])
def test_the_last_step_tries_the_part_that_opens_windows(tmp_path, there):
    """Without it Qt puts up a box of its own and waits, or the installer said Ready for a program that cannot start."""
    look = i.TRY if there else i.TRY.replace("qwindows.dll", "gone.dll")
    done = subprocess.run([sys.executable, "-c", look], cwd=ROOT, env=i.clean(), capture_output=True, text=True, timeout=60)
    assert (done.returncode == 0) is there and (there or "part that opens windows" in done.stderr), done.stderr
