# QS7 Workbench

A free Windows program for the Alesis QS7 keyboard. It puts the whole keyboard on one screen: find a sound, lay it over the keys, split and layer up to 16 of them, change them, hear the difference, go back, and keep the result as a project on your computer.

**[Try the demo on the web page](https://agfox-cc.github.io/qs7-workbench/)**

![The Key map page: eight sounds laid out over the 76 keys](docs/pictures/key-map.webp)

It never writes over a sound or a mix stored in your QS7. A project goes into the keyboard's temporary memory only, and everything you see on the screen has been read back from the keyboard.

## What you need

- An Alesis QS7
- A USB MIDI adapter, plugged into both **MIDI In** and **MIDI Out** of the QS7
- A PC with Windows 10 or 11, 64-bit, with internet for the installation, and about 500 MB of room
- Python 3.12, which is free. If your PC does not have it, the installer gets you the right file from python.org

No QS7 at hand? The program can also run with a simulated one: click **Look around without a QS7** when it starts. That makes no sound.

## Install it

1. **Download** [QS7-Workbench.zip](https://github.com/agfox-CC/qs7-workbench/releases/latest/download/QS7-Workbench.zip). Find it in your Downloads, right-click it, choose **Properties**, and if there is a box **Unblock** at the bottom, tick it and press OK. (Windows marks everything that comes from the internet, and with that mark some PCs refuse to open the installer.)
2. **Unpack it.** Right-click the zip and choose **Extract All**. In the folder you get is a folder called **QS7 Workbench**. Move it to where it can stay, such as your Music folder: your projects will be kept in it.
3. **Double-click `Install.bat`** in that folder and do what the window says. It fetches 84 MB. After a few minutes there is a QS7 Workbench icon on your desktop.

**Python 3.12 is missing?** The window says so. Press a key, and your browser gets the file `python-3.12.10-amd64.exe` from python.org. Open it, click **Install Now**, and when it says "Setup was successful", go back to the window and press a key again.

**"Windows protected your PC"?** Click **More info** and then **Run anyway**. It comes because no company has signed the file. If there is no such button, right-click `Install.bat`, choose **Properties**, tick **Unblock** and press OK. Everything the installer does can be read in `Install.bat` and `setup/install.py`.

**The download is slow or breaks off?** The installer goes on by itself. You can also close the window and double-click `Install.bat` later; it goes on where it stopped.

## The first start

Switch on the QS7, connect the adapter, and double-click the icon. Click **Read my QS7**: the program reads the 512 preset sounds out of your own QS7 and makes a backup of your User bank. That takes about 5 minutes. You see the QS7 run through its sounds; leave its buttons alone until it is done. If you have to stop, it goes on from there the next time.

When the program is open, the QS7 shows a mix, because the Workbench plays through that. For a single sound press PROGRAM on it.

The preset sounds belong to Alesis, so they are not in the download. They come from the keyboard you own.

Reading only uses sound changes and the keyboard's temporary memory. One of the Global settings, MIDI Program Select, is changed meanwhile and put back. If there is a sound in the keyboard that you have changed and not stored yet, the program keeps a copy and puts that back too. If the PC goes off in the middle of it, start the program again: it goes on, and puts the QS7 back then. Still, it is a good idea to store what you care about first.

## The five pages

| Page | What it is for |
|---|---|
| Key map | Put up to 16 sounds on the keys, layered or split, by dragging |
| Mixer | Volume, pan, effect send and Solo for all 16 parts |
| Sound | Change one sound: its four layers, filter, envelopes, wobble, modulation |
| Library | All 640 sounds: search, kinds, favorites, hear them |
| Backup | Copy what is stored in the keyboard to a file, and keep versions of a project |

![The Mixer page](docs/pictures/mixer.webp)

![The Sound page: four layers, filter and envelopes](docs/pictures/sound.webp)

In the folder `manual` there is also a hands-on QS7 manual with a practice panel. Open `manual/index.html`; it needs neither the program nor the internet.

## What was tried and what was not

It was made with one keyboard, an original QS7, on one PC with Windows 11. Tried there: sending a project and reading it back, the faders, hearing sounds from the Library, Solo, pressing PROGRAM on the QS7 in the middle of it, and the backup, which came out the same byte for byte.

Tried only with the simulated QS7 so far: pulling the adapter out, and switching the QS7 off and on while the program runs.

Not tried at all: the QS6, QS8, QSR, QS7.1 and QS8.1, sound cards, other USB MIDI adapters than one simple cable, Windows 10, Mac and Linux. The other QS models speak nearly the same MIDI language, so some of it may work. If you try one, please say how it went.

What it cannot do yet:

- Change what is inside an effect
- Change what is inside a drum kit. Kits can be played, layered and mixed
- Put a backup back into the QS7, because that writes over the stored sounds

## When something is wrong

**The icon does nothing, or speaks of a Python Launcher?** Double-click `Install.bat` again. It looks for what is missing and puts it back.

**Moved the folder?** Double-click `Install.bat` once more, so the icon finds it again.

**A new version?** Close the program. Unpack the new zip and move its folder **QS7 Workbench** to the same place as the old one, so that Windows joins the two, and choose **Replace the files**. Then double-click `Install.bat` there. Your projects, backups and favorites stay.

**Getting rid of it?** Delete the folder and the icon on the desktop. If you want to keep your work, copy the folders `projects` and `backups` out first. Python 3.12 stays, and can be removed in the Windows settings under Apps if nothing else needs it.

**Anything else?** Say it at [Issues](https://github.com/agfox-CC/qs7-workbench/issues): what you did, what you saw, and which keyboard and which Windows you have. You need a free GitHub account for that. These files in the program's folder help to find the cause:

- `install-log.txt`, when the installation failed
- `logs/workbench-errors.txt`, when the program said that something went wrong

Read them before you send them. Everybody can see that page, and they can show your Windows user name.

## For programmers

Python 3.12 and PySide6. `qs7/` is the engine and knows nothing about any window: messages, a safety lock (see below), switching, compare, undo, backup and a simulated QS7. `workbench/` is the window. `reference/` holds names, field positions and waveforms as data, and [PROTOCOL.md](PROTOCOL.md) says how the QS7 really answers over MIDI, which differs from the printed specification in a few places.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pytest
.venv\Scripts\python -m workbench --practice
.venv\Scripts\python -m pytest -q
```

The safety lock is `check_safe` in `qs7/link.py`, and every message goes through it. It refuses each command that writes a stored sound, mix or effect, and each one it does not know. Single edits only go to settings listed in `reference/`. Of the Global settings, which the QS7 keeps when it is switched off, the program changes two, MIDI Program Select and Master Pitch, and puts them back.

The tests use the simulated QS7 and never touch a real one, so a passing test is no proof about the real keyboard. The tests are not in the zip, only [on GitHub](https://github.com/agfox-CC/qs7-workbench), and there only those that need no sound data.

`.venv\Scripts\python -m qs7` lists small commands for the MIDI side: ports, a monitor, a check of what the QS7 answers.

## License and thanks

QS7 Workbench is free under the [MIT license](LICENSE). That covers neither the recordings on the web page nor the lettering. The recordings are short notes of an Alesis QS7, there only so that you can hear the demo.

The installer fetches these from their makers:

- [PySide6](https://doc.qt.io/qtforpython-6/), the window, from The Qt Company, under the LGPL version 3
- [mido](https://github.com/mido/mido) and [python-rtmidi](https://github.com/SpotlightKid/python-rtmidi), the MIDI connection, under the MIT license

The lettering is a subset of [Sofia Sans](https://github.com/lettersoup/Sofia-Sans) by The Sofia Sans Project Authors, under the [SIL Open Font License](workbench/assets/fonts/OFL.txt).

Not made by or connected with Alesis. Alesis and QS7 are names of their owner. The program comes without any warranty.
