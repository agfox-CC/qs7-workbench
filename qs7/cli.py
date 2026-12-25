"""Command line tools: python -m qs7 <command>. Nothing here writes the QS7's stored memory."""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import sys
import time

from . import codec as c, verify
from .files import replace_text
from .keyboard import QS7, Setup, describe
from .library import Library, LibraryError
from .link import ADAPTER, Link, LinkError, MidiPort, RawLog, list_ports

FAULTS = {"dead": {"dead": True}, "silent": {"silent": True}, "slow": {"stale_reads": 2}, "no-mixes": {"no_mixes": True}}


LOSES_EDITS = "Any change not yet stored on the QS7 will be lost."


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m qs7", description="Alesis QS7 tools. None of them write the QS7's stored memory.")
    p.add_argument("--port", help=f"part of the adapter's name. Without it the adapter in config.json, or else {ADAPTER}")
    p.add_argument("--home", type=pathlib.Path, default=c.ROOT, help="where config, logs, backups and reports go")
    p.add_argument("--sim", action="store_true", help="use the simulated QS7")
    p.add_argument("--fault", choices=FAULTS, help="with --sim, a fault to simulate")
    s = p.add_subparsers(dest="command", required=True)
    s.add_parser("ports", help="list MIDI ports")
    m = s.add_parser("monitor", help="print everything the QS7 sends")
    m.add_argument("--seconds", type=float, default=60)
    s.add_parser("identify", help="show the QS7's settings and current sound")
    s.add_parser("find", help="work out how the QS7 switches sounds, and save it")
    b = s.add_parser("backup", help="save the User bank and Global to a new file")
    b.add_argument("file", nargs="?", type=pathlib.Path)
    w = s.add_parser("switch", help="switch to a sound and confirm it")
    w.add_argument("kind", choices=("prog", "mix"))
    w.add_argument("bank", type=int, help="0 User, 1 to 3 Preset, 4 GenMIDI")
    w.add_argument("number", type=int)
    w.add_argument("--key", type=int, default=0, help="half steps, -12 to 12")
    v = s.add_parser("verify", help="check names and edits against the QS7")
    v.add_argument("what", choices=("programs", "mixes", "user", "edits"))
    v.add_argument("--banks", type=int, nargs="+", choices=range(1, 5), default=[1, 2, 3, 4])
    v.add_argument("--first", type=int, default=0)
    v.add_argument("--last", type=int)
    v.add_argument("--record", action="store_true", help="with mixes, take the names as read, replacing those on record")
    k = s.add_parser("catalog", help="record sounds through the audio interface")
    k.add_argument("sounds", nargs="*", help="BANK/NUMBER, like 1/33. Leave out for all 640")
    k.add_argument("--input", help="part of the audio input's name. Leave out for the one from before, or when there is only one")
    return p


def save_mix_names(path: pathlib.Path, found: dict[str, dict[int, str]]) -> None:
    names = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "source": "Read from a real QS7 by switching to each preset mix. No printed list was found to compare with."}
    for bank, some in found.items():
        full = names.setdefault(bank, [None] * 100)
        for n, name in some.items():
            full[n] = name
    replace_text(path, json.dumps(names, indent=1, ensure_ascii=False))


def config_path(a) -> pathlib.Path:
    return a.home / ("SIMULATED-config.json" if a.sim else "config.json")


def run(a, qs7: QS7, say) -> int:
    if a.command == "identify":
        g = qs7.read_global()
        for f in c.LAYOUT["global"]:
            say(f"  {f['name']}: {c.shown_global(f, g[f['byte']])}")
        say(f"Program: {qs7.sound_name('prog')}")
        say(f"Mix: {qs7.sound_name('mix')}")
        say(f"This program uses channel {qs7.setup.channel}")
    elif a.command == "monitor":
        glob = qs7.read_global()
        qs7.link.listeners.append(lambda m: say(describe(m, glob)))
        say(f"Listening for {a.seconds:.0f} seconds. Play a key, then pick a sound on the QS7.")
        time.sleep(a.seconds)
    elif a.command == "find":
        say(LOSES_EDITS)
        before = qs7.setup
        found = qs7.find_setup(say)
        if not found:
            say("The QS7 answers but never changed sound. The saved setup was left alone.")
            return 1
        mixes = found.mix_select is not None
        if not mixes and before.channel == found.channel and before.mix_select is not None:
            found.mix_select = before.mix_select
            say("Kept the mix setting that worked before.")
        found.save(config_path(a))
        say(f"Saved to {config_path(a)}")
        return 0 if mixes else 1
    elif a.command == "backup":
        path = a.file or a.home / "backups" / f"QS7-backup-{datetime.datetime.now():%Y-%m-%d-%H%M%S}.syx"
        if a.sim:
            path = path.with_name("SIMULATED-" + path.name)
        qs7.backup(path, lambda n: say(f"{n} of 357") if n % 60 == 0 else None)
        say(f"Complete: 128 programs, 100 mixes, 128 effects and Global, in {path}")
    elif a.command == "switch":
        r = qs7.switch(a.kind, a.bank, a.number, a.key)
        verdict = {True: "matches", False: f"NOT right, expected {r.expected}", None: "not confirmed"}[r.ok]
        say(f"QS7 reports {r.name or 'nothing'}: {verdict}. Key {r.key:+d}. {r.seconds:.2f} seconds. {r.note}".rstrip())
        return 1 if r.ok is False else 0
    elif a.command == "verify":
        return run_verify(a, qs7, say)
    elif a.command == "catalog":
        return run_catalog(a, qs7, say)
    return 0


def audio_input(given: str | None, folder: pathlib.Path) -> str:
    """The part of its name to look for: what was typed, or the interface the recordings there were made with. Windows puts a number
    before that when it is plugged in somewhere else."""
    from . import catalog
    before = next((r["input"] for r in reversed(catalog.read(folder)) if r.get("input")), "")
    inside = re.search(r"\((?:\d+- )?(.+)\)$", before)
    return given or (inside.group(1) if inside else before)


def run_catalog(a, qs7: QS7, say) -> int:
    from . import catalog, recorder
    there = {f"{s.bank}/{s.number}": s for s in Library.load(c.ROOT).sounds}
    if unknown := [name for name in a.sounds if name not in there]:
        raise ValueError(f"No such sound: {', '.join(unknown)}")
    if a.sim:
        raise ValueError("The simulated QS7 makes no sound, so there is nothing to record.")
    try:
        source = recorder.Input(audio_input(a.input, a.home / "catalog"))
    except recorder.RecorderError as e:
        say(str(e))
        return 1
    try:
        say(f"Recording from {source.name}. What is on the QS7 now is put back at the end.")
        added, sounds = 0, [there[name] for name in a.sounds] or list(there.values())
        for _ in range(3):                              # what did not work or was noisy is done again at the end
            if catalog.left(sounds, a.home / "catalog"):
                added += catalog.run(qs7, source, sounds, a.home / "catalog", say)
    except recorder.RecorderError as e:
        say(str(e))
        return 1
    finally:
        source.close()
    say(f"{added} sounds added, {len(catalog.read(a.home / 'catalog'))} in all, in {a.home / 'catalog'}")
    return 0


def run_verify(a, qs7: QS7, say) -> int:
    started, found = time.perf_counter(), {}
    if a.what != "user":
        say(LOSES_EDITS)
    if a.what in ("programs", "mixes"):
        kind = "prog" if a.what == "programs" else "mix"
        if a.record and kind == "mix":
            qs7.preset_mixes = {}
        ok, lines, found = verify.presets(qs7, kind, a.banks, a.first, a.last, say)
        if kind == "mix":
            lines += [f"  {bank} {n:02} {name}" for bank, some in found.items() for n, name in some.items()]
    else:
        ok, lines = (verify.user_bank if a.what == "user" else verify.edits)(qs7, say)
    head = [f"QS7 check: {a.what}, {datetime.datetime.now():%Y-%m-%d %H:%M}",
            "SIMULATED QS7. This says nothing about the real keyboard." if a.sim else "Real QS7.",
            f"{time.perf_counter() - started:.0f} seconds. Damaged messages: {qs7.link.damaged}."]
    path = a.home / "reports" / f"{'SIMULATED-' if a.sim else ''}{a.what}-{datetime.datetime.now():%Y-%m-%d-%H%M%S}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(head + lines) + "\n", encoding="utf-8")
    for line in lines:
        say(line)
    say(f"Report: {path}")
    if ok and a.what == "mixes" and not a.sim:
        save_mix_names(a.home / "reference" / "preset_mixes.json", found)
    return 0 if ok else 1


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace", line_buffering=True)
    try:
        if a.command == "ports":
            for word, names in zip(("In", "Out"), list_ports()):
                print(f"{word}: {', '.join(names) or 'none'}")
            return 0
        try:
            setup = Setup.load(config_path(a))
        except LinkError as e:
            if a.command in ("switch", "verify"):
                raise
            print(e)
            setup = Setup()
        if a.sim:
            from .sim import SimPort
            print("SIMULATED QS7. Nothing is sent to the real one.")
            link = Link(SimPort(**FAULTS.get(a.fault, {})))
            qs7 = QS7(link, setup, sleep=lambda s: None)
            qs7.timeout = 0.05
            qs7.preset_mixes = {}
        else:
            link = Link(MidiPort(a.port or setup.adapter or ADAPTER), RawLog(a.home / "logs"))
            qs7 = QS7(link, setup)
        try:
            return run(a, qs7, print)
        finally:
            link.close()
    except (LinkError, LibraryError, ValueError, OSError) as e:
        print(e)
        return 2
    except KeyboardInterrupt:
        return 130
