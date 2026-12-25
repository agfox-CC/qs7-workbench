# QS7 MIDI protocol notes

Facts are from Alesis's QS6/7/8/R SysEx specification and the QS7/QS8 manual unless marked **assumed** or **seen on hardware**. Hardware means the QS7 this was made with, on December 24, 2026.

## Switching sounds

- Bank Select is controller 0: 0 User, 1 Preset 1, 2 Preset 2, 3 Preset 3, 4 GenMIDI, 5 to 15 cards. Then Program Change, 0 to 127 for programs or 0 to 99 for mixes.
- Bank Select is ignored while General MIDI mode is on.
- MIDI Program Select, Global page 14, decides what is obeyed:
  - **Off:** nothing.
  - **On, Program mode:** obeyed on the channel chosen with the PAGE buttons.
  - **On, Mix mode:** each channel's program change changes that channel's program inside the mix. The mix itself does not change.
  - **Channel 1 to 16, Mix mode:** a program change on that channel picks a mix.
  - **Channel 1 to 16, Program mode:** nothing. Program changes on all 16 channels were ignored (**seen on hardware**).
- Raw values: 0 Off, 1 On, 2 to 17 for channels 1 to 16. 1 and 3 are confirmed (**seen on hardware**), the rest follow the manual's order.
- So programs and mixes need different settings, and the controller sets it before each switch.

### What works on that QS7 (**seen on hardware**)

| To play | MIDI Program Select | Send on |
|---|---|---|
| A program | On (raw 1) | channel 2 |
| A mix | Channel 2 (raw 3) | channel 2 |

- **Wait before asking.** Asking for the edit buffer right after a program change returns the old sound, and each further question delays the load. Waiting 150 ms and then asking once was right 18 of 18 times. The code waits 200 ms.
- Being in Edit mode does not block a program change. No mode message is needed between two programs.
- Once the new name comes back, the rest of that sound is complete too, including the programs inside a mix.
- Reply times: Global 25 ms, mix 60 ms, program 155 ms. A confirmed program switch takes 0.4 to 0.8 seconds, a mix 0.9 to 1.2.
- A Master Pitch edit sent right after the program change does not slow or cancel the load, so the key changes with the new sound.
- In Program mode it obeys one channel only, so sending the same change on all 16 is a safe second try when it stops following.

## SysEx frame

`F0 00 00 0E 0E <command> [number] [packed data] F7`

| Command | Meaning | Number byte | Message length |
|---|---|---|---|
| 00 | User program dump, **stores** | 0 to 127 | 408 |
| 01 | Request 00 | 0 to 127 | 8 |
| 02 | Edit buffer program dump | 0 Program mode, 1 to 16 mix channel | 408 |
| 03 | Request 02 | same | 8 |
| 04, 05 | Old mix format, for original QuadraSynths below 2.00 | | not needed |
| 06 | User effects dump, **stores** | 0 to 127 | 83 |
| 07 | Request 06 | 0 to 127 | 8 |
| 08 | Edit buffer effects dump | 0 Program mode, 1 Mix mode | 83 |
| 09 | Request 08 | same | 8 |
| 0A | Global dump, **stores** | 0 | 31 |
| 0B | Request 0A | none | 7 |
| 0C | Request everything | none | 7 |
| 0D | Select mode | 0 Program, 1 Mix | 8 |
| 0E | Mix dump, **stores** below 100 | 0 to 99, or 100 for the edit buffer | 166 |
| 0F | Request 0E | same | 8 |
| 10 | Change one setting | see below | 11 |
| 11 to 15 | Flash card erase and write | | do not use |

- 0C returns 128 of 00, 100 of 0E, 128 of 06, then one 0A. The 0A marks the end. 79,479 bytes. **Seen on hardware.**
- Command 0D brings back whatever state that mode was last in.
- Sending a sound back to the edit buffer with 02, 08 or 0E 100 restores it exactly, and stores nothing (**seen on hardware**).
- There is no reply to an edit. Ask for the buffer again to confirm it.
- The spec does not say the QS7 announces panel edits, so changes have to be found by comparing dumps.
- Master Pitch, Master Tune and Keyboard Transpose are signed. Pitch and Tune are included in a Global dump but ignored when received in one. Use command 10 for them.

## Packing

Every 7 data bytes become 8 MIDI bytes. Treat the data as one long stream of bits, lowest bit of byte 0 first, and cut it into groups of 7. Program 350 to 400 bytes, mix 138 to 158, effects 65 to 75, Global 20 to 23.

## Names

Ten characters of 7 bits each. Character = value + 32 (not stated in the spec, **seen on hardware** through readable names). A program name starts at bit 8. A mix name starts at bit 5.

## Program, 350 bytes

Ten common bytes, then four sounds of 85 bytes starting at bytes 10, 95, 180 and 265. The lowest bit of a sound's first byte is 0 for keyboard and 1 for drum. Sound Enable is byte 84, bit 3, and applies to keyboard sounds.

A drum sound uses a different layout that is **not** in `sysex_layout.json`. From Alesis' own description (https://www.midiworld.com/quadrasynth/qs678syx.htm), and it fits the 22 kits in this QS7 (kicks on notes 35 and 36, snares on 38 and 40, hi-hats on 42, 44 and 46). Reading only: no drum setting was ever changed on the real QS7. Bits count from the start of the 85 bytes. Bit 0 is 1 for drum. Ten drums of 64 bits follow, drum *d* (0 to 9) from bit 8 + 64 x *d*. The sound is on when bit 648 is 1.

| Bit in the drum | Bits | What |
| --- | --- | --- |
| 0 | 4 | Sample group |
| 4 | 7 | Sample number |
| 11 | 5 | Volume |
| 16 | 3 | Pan |
| 19 | 2 | Output |
| 21 | 6 | Effect level |
| 27 | 2 | Effect bus |
| 29 | 7 | Pitch, minus 48 |
| 36 | 3 | Pitch from velocity |
| 39 | 2 | Filter from velocity |
| 41 | 4 | Velocity curve |
| 45 | 7 | Note |
| 52 | 7 | Decay |
| 59 | 2 | Mute group |
| 61 | 2 | How many more keys above the note play it too |
| 63 | 1 | Not used |

Signed settings are stored with an offset: real value = stored + offset. For example Detune stores 0 to 198 for -99 to +99. The layout file lists the offset for each. One step of a sound's Detune is about half a cent (**measured from recordings**: 50 steps gave 24.5 cents on RaveSaw QS, 20 steps 10.1 on RaveSqr QS), so 99 is about a quarter tone.

## Mix, 138 bytes

Ten common bytes, then 16 channels of 8 bytes starting at byte 10. The "Bank" field is 4 bits and uses the same numbers as Bank Select (1, 2 and 3 **seen on hardware**, 0 and 4 assumed). For Volume-type fields, a value one past the normal top means "use the program's own".

## Effects, 65 bytes

Not mapped here. The spec has the table. The web version only reports that effects changed, and restores them by sending the whole buffer back.

## Command 10: change one setting

```
F0 00 00 0E 0E 10  0mmfffff  0ssppppp  0ccccddv  0vvvvvvv  F7
```

- m: 0 Global, 1 Mix, 2 Program, 3 Effects
- f: function, p: page, d: pot. All are in the layout file. These are the spec's own numbers, not the page numbers on the display.
- s: sound 0 to 3. c: channel 0 to 15, used in Mix mode or for a program inside a mix.
- v: 8-bit two's complement. The real signed value is sent, without the storage offset (**seen on hardware**, negative and positive). Where the display starts at 1, such as Effect Bus, the raw value is sent: 2 shows as 3 (**seen on hardware**).
- The spec says 12 bytes, but the format it prints is 11.
- Mix edits are ignored in Program mode. All edits are ignored during Compare.
- Out-of-range values are pulled to the nearest legal one.
- The QS7 shows the setting on its display. A program edit puts it in Edit mode.

## Global, 20 bytes, one setting per byte

| Byte | Setting | Notes |
|---|---|---|
| 1 | Master Pitch | -12 to 12, signed |
| 2 | Master Tune | -99 to 99 cents, signed |
| 3 | Keyboard Scaling | 0 to 99 |
| 4 | Keyboard Curve | 0 to 2 |
| 5 | Keyboard Transpose | -12 to 12, signed |
| 6 | Keyboard Mode | 0 Normal, 1 Ch Solo, 2 to 17 Out 1 to 16 |
| 7 to 10 | Controllers A to D | controller numbers |
| 11, 12 | Pedal 1, Pedal 2 | controller numbers |
| 13 | MIDI Program Select | see above |
| 15 | Clock | |
| 17 | General MIDI | |
| 18, 19 | Controller reset, controller mode | |

Global I/O must be set to MIDI, not serial, or MIDI Out stops sending what you play.

## Web version set list file

A JSON list of `{"t": title, "k": "prog" or "mix", "b": bank 0-4, "n": number, "s": half steps -12 to 12}`.

## Names found in the QS7/QS8 manual (December 24, 2026)

- Waveforms: `reference/waveforms.json`.
- Modulation destinations, 0 to 31 in this order: Pitch, Filter Cutoff, Amplitude, Effect Send, Pitch LFO Speed, Pitch LFO Amp, Pitch LFO Delay, Pitch Env Delay, Pitch Env Attack, Pitch Env Decay, Pitch Env Sustain Decay, Pitch Env Release, Pitch Env Amp, Filter LFO Speed, Filter LFO Amp, Filter LFO Delay, Filter Env Delay, Filter Env Attack, Filter Env Decay, Filter Env Sustain Decay, Filter Env Release, Filter Env Amp, Amp LFO Speed, Amp LFO Amp, Amp LFO Delay, Amp Env Delay, Amp Env Attack, Amp Env Decay, Amp Env Sustain Decay, Amp Env Release, Amp Env Amp, Portamento Rate. The manual lists 32 and the field holds 32, so the order is **assumed** to be the numbering. Not checked on the QS7's display.
- Sound Keyboard Mode, 0 to 3: Mono, Poly, 1-Pitch, 1-PMono (**assumed** the same way).

## Whole projects in temporary memory (**seen on hardware**, December 24, 2026)

- Mix to edit buffer (0E, 100), then 16 programs (02, slots 1 to 16), all read back the same. 2.2 seconds to send.
- A mix dump loads every part's program again from the QS7's own memory, so edited programs are lost and must be sent after it.
- Changing one part's program with command 10, mode 1, function 0, page 0: **pot 0 is the bank (0 to 4), pot 1 the number, pot 3 Enable**. Pot 2 did nothing. The table had number at pot 0 and bank at pot 2.
- Slots of parts that are off can be read, and keep edits when the part is turned off and on. Edits also survive a trip to Program mode.
- Command 10 messages 20 ms apart all land.
- **A mix dump does not switch the QS7 to Mix mode.** In Program mode it takes the dump and keeps playing the single program, and edits to the mix (command 10, mode 1) are ignored. So send Select Mode (0D) with 1 first.
- Select Mode 1 sent while already in Mix mode changes nothing: the mix and all 16 sounds read back the same. Whether it cuts a held note was not listened for.
- There is no known way to ask which mode the QS7 is in.
- The Workbench as a whole, run on the real QS7 with its own controls (`qs7/session.py`): an 8 part project is sent and read back in about 4 seconds, one change is there and read back in about half a second, reading back all parts takes 1.4 seconds, the User bank backup 29 seconds, and the backup came out byte for byte the same as the one of that afternoon.
