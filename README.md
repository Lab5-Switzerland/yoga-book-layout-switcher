# Yoga Book Layout Switcher

A manual display-layout selector for the Lenovo Yoga Book 9/9i on KDE Plasma Wayland. Tested on the Gen 8 (`82YQ`, `13IRU8`) with Kubuntu 26.10 and Plasma/KWin 6.7.5. Moving or folding the device does not trigger a layout change.

**Trying another generation?** The app checks for the Yoga Book 9/9i family, not a specific generation or machine type. Gen 9 and 10 are welcome to try the setup below; neither has been verified on real hardware with this app. It stops if the expected displays or separate touch and pen devices are missing or incorrectly mapped. Kubuntu 26.04 LTS is also untested. The full path expects `kscreen-doctor` from libkscreen 6.7 or newer; older versions can lack the command to change the automatic rotation policy, even when mirroring is available.

## Usage

Open **Yoga Book Layouts** from Plasma's application launcher, search for it with KRunner, or click its system tray icon. The name is localized on non-English desktops. Pin the application entry to the Plasma Task Manager if you want a permanent launcher button. Set your own key in **System Settings → Keyboard → Shortcuts** and assign it to the application or to `yoga-layout menu`; there is no preset global hotkey or key listener. Inside the window, **1**, **2**, **3** select the rows. Opening the menu does not modify outputs.

- **Stacked**: both landscape, original upper panel on top. The lower panel remains primary.
- **Book mode**: both portrait. Choose **Rotated left** (`book`) or **Rotated right** (`book-right`). The directions refer to the primary display in the stacked layout, so the names stay consistent no matter which mode is currently active. Both panels rotate and move so the pointer crosses at the physical hinge.
- **Tent mode**: choose the upper panel, lower panel, or **Mirror both displays (Presentation)**. A single-panel choice disables the other panel and its input devices. In presentation mode both faces show the same logical desktop in readable orientation; it does not create a second extended desktop or reflect letters. No automatic tent detection.

A change is a 10-second preview. Select **Keep** to keep it or **Undo** to restore the previous layout. If unconfirmed, a separate process in the same desktop session reapplies the previous layout even if the menu process exits. A logout/reboot during a preview may interrupt that process; after signing in, open the selector to undo the pending preview or run `./yoga-layout undo`. No rotation sensor is used; applying a profile switches off native rotation policy for both internal outputs. The app handles internal KWin replication, but refuses unknown replication arrangements and external connected monitors rather than overwriting them.

## Languages

English is the source language and fallback. The app uses the session's message-language preferences (`LANGUAGE`, then `LC_ALL`, `LC_MESSAGES`, and `LANG`). To try a language just for one process, run `LANGUAGE=fr ./yoga-layout --help` or `LANGUAGE=en ./yoga-layout menu`. Restart the chooser or tray after changing its language. KDE selects the language of the application and autostart entry independently when displaying them.

Translations are bundled for Bulgarian, Czech, Danish, Dutch, Finnish, French, German, Greek, Hindi, Hungarian, Icelandic, Italian, Japanese, Norwegian (Bokmål and Nynorsk), Polish, Portuguese, Romanian, Russian, Spanish, Swedish, and Chinese (Simplified and Traditional). Command names, layout IDs, and JSON keys do not change with the language. Messages from the operating system and external tools may still appear in their own language.

## Install from this checkout

If you downloaded a ZIP, extract it to a folder you plan to keep. The desktop entries point to the extracted launcher, not the archive.

Packages for the tested target: `python3`, `python3-gi`, `python3-pyqt6`, `kscreen`, `libkscreen-bin` (provides `kscreen-doctor`), and a Plasma/KWin Wayland session. The system tray is optional. GNOME and other compositors need a different backend.

Before the first switch, disconnect external displays. Use Plasma's display identification and verify the stacked picture on the hardware: `eDP-1` is the physical top panel (180°), `eDP-2` is the bottom panel (normal and primary). In Plasma's Touchscreen and Graphics Tablet settings, map each panel's INGENIC Touchscreen and Stylus to its own output and try both inputs on both panels. If these checks do not match your hardware, do not use profiles intended for this setup. The app does not change your calibration matrices.

```sh
chmod u+x yoga-layout
./yoga-layout configure                 # save local panel identities; display unchanged
./yoga-layout plan book                  # preview commands only; display unchanged
/usr/bin/python3 install-desktop.py     # user-level menu and Plasma XDG autostart
./yoga-layout menu
```

The tray starts at the next login. For the current session, start `./yoga-layout tray` once. The menu and CLI work without the tray. Quit the tray via its context menu before uninstalling via `/usr/bin/python3 install-desktop.py --uninstall`. Neither install nor uninstall changes monitor configuration.

## CLI and tests

```sh
./yoga-layout status
./yoga-layout plan book
./yoga-layout apply tent-mirror         # native display duplication; still requires a keep
./yoga-layout keep                      # or: ./yoga-layout undo
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest discover -s tests -v
```

`profiles.py` defines the layouts, `plasma.py` talks to KScreen and KWin, `transaction.py` handles preview and rollback, and `ui.py` provides the selector and tray. Local display fingerprints, preview state, and the recovery log are kept under `$XDG_CONFIG_HOME/yogabook-layouts` (default `~/.config/yogabook-layouts`). The launcher and autostart entry are installed for the current user and do not require `sudo`.

### Update a translation

Edit the language's GNU gettext `.po` file in `po/`. Keep named placeholders such as `{profile}` unchanged and check the translator comments. For source-string changes, run `/usr/bin/python3 -B -m tools.i18n --extract` from the checkout and use `msgmerge --update po/<locale>.po po/yoga-book-layout-switcher.pot`. Then rebuild and verify:

```sh
/usr/bin/python3 -B -m tools.i18n
/usr/bin/python3 -B -m tools.i18n --check
```

These contributor commands need GNU gettext tools (`gettext` on Ubuntu/Kubuntu). The app itself uses Python's standard library and the bundled `.mo` files in `yoga_layouts/locale/`; users do not need to build translations or install extra gettext tools.

## Acknowledgments

Special thanks to [carvsdriver](https://github.com/carvsdriver) for the [Yoga Book 9 Linux setup guide](https://github.com/carvsdriver/yoga-book-9-linux) and the [dual-screen rotation project](https://github.com/carvsdriver/yoga-book9-rotation). The Gen 10 notes on KWin's per-panel touch and pen mapping gave us a useful starting point for investigating the input devices on Gen 8. The rotation project showed how to send both display changes in one KScreen call. This switcher is a separate tool: it changes layouts only when asked and does not install the Gen 10 setup or rotation daemon.

Thanks also to [Tellinq](https://github.com/Tellinq/lenovo-yoga-book-9i-linux) for documenting Gen 10 Linux quirks, [blhoward2](https://github.com/blhoward2/yogabook_patches/blob/main/kde_issue.md) for documenting a KWin input-device naming issue, and [Andrew Godwin](https://github.com/andrewgodwin/lenovo-yoga-book-9) for the Gen 9 touchscreen and rotation notes.
