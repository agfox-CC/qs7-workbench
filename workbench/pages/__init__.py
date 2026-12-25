"""The five pages, in the order of the tabs. Each is made as Page(bench, window), draws itself again in refresh(),
and may have report() for news from the QS7."""
from .backup import BackupPage
from .keymap import KeyMapPage
from .library import LibraryPage
from .mixer import MixerPage
from .sound import SoundPage

PAGES = {"Key map": KeyMapPage, "Mixer": MixerPage, "Sound": SoundPage, "Library": LibraryPage, "Backup": BackupPage}
