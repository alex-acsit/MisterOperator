# MisterOperator Manager

A Windows and Linux program for setting up and running MisterOperator cabinets. Nothing else needs installing.

**[Download](https://github.com/alex-acsit/MisterOperator/releases/tag/manager-v1.0)**

![Setting up a card, and controlling a cabinet](../docs/manager.png)

- **SD card:** erase a card and install MiSTer and MisterOperator, with the monitor setup, Wi-Fi, remote PIN, games and
  ROMs already on it. Or add the kiosk to a card that already has MiSTer, keeping everything.
- **Games:** fill in the name, year, maker, rotation and genre of `.mra`/`.mgl` files from MAME, and get their
  screenshots and `.rgb` pictures for the kiosk. The originals aren't changed.
- **Settings:** change `kiosk.ini` on a card or on a running cabinet.
- **Cabinet:** find cabinets on the network, start and quit games, credits, volume, lock, reboot, send games, update.

## Good to know

- **Version 1.0 has been tested on card images and a simulated cabinet, not yet on a real card or MiSTer.** Use a spare
  card first, and check the name and size shown:
  only removable drives are listed, but that includes USB sticks.
- A new card has no cores. Put the cabinet online and use Cabinet > Maintenance > Update MiSTer and cores.
- The Windows program isn't signed, so Windows may warn about it: More info > Run anyway.
- Linux: 64-bit desktop. Unpack the `.tar.gz` and run the file. Formatting a card asks for your password (`pkexec`).
- No ROMs or cores are included.

## From source

Python 3.12:

    pip install PyQt5==5.15.11 PyQt5-sip==12.15.0 pillow paramiko py7zr
    pip install PyQt5-Qt5==5.15.2      # Windows
    pip install PyQt5-Qt5==5.15.16     # Linux (5.15.19 crashes at start)
    python run.py

To build the single-file program: `pip install pyinstaller`, then `pyinstaller manager.spec` in this folder.
`build_db.py` rebuilds the bundled MAME data.

## Releases

Manager releases are tagged `manager-v<version>` and must **not** be marked as the latest release: cabinets update
themselves from the latest one. For the same reason, don't attach a `.zip` whose name starts with "MisterOperator".
