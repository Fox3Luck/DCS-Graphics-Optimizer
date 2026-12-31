# DCS Graphics Optimizer — User Guide

DCS Graphics Optimizer looks at your PC and your DCS World graphics settings, tests
them by actually running DCS, and recommends the best-looking settings your PC can
run smoothly. Nothing is changed until you press **Apply**, and **Undo** puts your old
settings back.

**Monitor (2D) only for now.** The tests and recommendations are for flying on a
monitor; VR settings are never changed. VR testing is in development.

- [Before you start](#before-you-start)
- [The scorecard](#the-scorecard)
- [The two tests and how long they take](#the-two-tests-and-how-long-they-take)
- [What happens during a test](#what-happens-during-a-test)
- [What is measured](#what-is-measured)
- [The result](#the-result)
- [A worked example](#a-worked-example)
- [What the tool changes, and what it never touches](#what-the-tool-changes-and-what-it-never-touches)
- [Safety](#safety)
- [Files it creates](#files-it-creates)
- [Removing it](#removing-it)
- [If something goes wrong](#if-something-goes-wrong)
- [Current limits](#current-limits)

## Before you start

You need:

- Windows 10 or 11.
- DCS World 2.9 with the free **Caucasus** map installed (it comes with DCS). No paid
  modules are needed; the test uses the free Su-25T flown by the computer.
- DCS set to log in automatically (the default once you have logged in and ticked
  "remember me"). If DCS stops at a login box, the test cannot continue.
- **DCS closed.** The tool refuses to start a test while DCS is running.
- **Nothing else using the graphics card.** Close other games, video renders, AI image
  or speech tools and browser videos. The tool checks before it starts and refuses to
  test if the graphics card is already busy, because the results would be wrong.

Download `DCSGraphicsOptimizer.exe` and double-click it. There is nothing to install.
The program is signed by **Fox3 Managed Solutions Inc.** If Windows still shows a blue
"Windows protected your PC" box the first time, check that the publisher shown is
Fox3 Managed Solutions Inc., then click **More info** and **Run anyway**.

## The scorecard

The window opens with a summary of your hardware (graphics card, video memory,
processor, memory, display, DCS drive and DCS version) and three grades, each from
A to F. DCS is **not** started for this.

**Overall** is one headline score: 40% what your PC can do and 60% how well your
settings use it. After a test, the result shows how the overall score would change.

**Your PC for DCS** rates the hardware: graphics card, video memory, processor and
memory. The processor is judged on single-thread speed, because that is what limits
DCS. This grade comes from a built-in table of hardware.

**Your current settings** rates how well your DCS settings fit that PC. It looks at:

- whether the frame rate holds up in the worst moments,
- whether performance is being left unused that could buy better image quality,
- whether video memory is close to full (a common cause of stutter),
- specific mismatches, for example low textures on a card with plenty of video memory.

Before you have run a test this grade is an **estimate**. After a test it is labeled
**measured**, and later visits use what the test learned about your PC
("estimated from your last test").

## The two tests and how long they take

Both tests start and close DCS by themselves, several times. **Leave the PC alone
until the window says it is finished**: moving the mouse into DCS, alt-tabbing, or
running other heavy programs changes the results.

| | Quick test | Thorough test |
|---|---|---|
| Button | Test and optimize | Thorough test |
| Typical time | **10–20 minutes** | **35–60 minutes** |
| DCS starts | 2 to 5 | about 10 |
| How it decides | Measures your current settings, predicts the best combination from built-in knowledge of what each setting costs, then tests that prediction and corrects it | Also measures what the expensive settings really cost **on your PC**, one at a time, before deciding |
| Best for | Most people | Unusual hardware, or when the quick result does not feel right |

Measured on a fast PC with DCS on an SSD (Ryzen 7 9800X3D, RTX 4080): a quick test of
four DCS starts took 12 minutes, and a thorough test took 37 minutes. A single DCS
start-to-finish measurement takes about 2.5 minutes there. Slower PCs, and DCS
installed on a hard disk, take longer because much of that time is DCS loading.

These times come from testing on one PC so far and will be refined.

## What happens during a test

For every DCS start, the same thing happens:

1. **Your settings file is saved** and a trial version is written in its place.
2. **DCS starts** (about 1 minute) and loads a small test mission on the Caucasus map.
   You will see DCS open on its own. Technically DCS hosts the mission as a private,
   unlisted, password-protected session on your own PC; nobody can see or join it.
3. **About 20 seconds of waiting** while textures finish loading, so loading does not
   pollute the measurement.
4. **Three scenes are flown by the computer**, each watched from a camera behind the
   aircraft, about 30 seconds each (about 12 seconds each for the shorter
   measurements in the thorough test):
   - **City** — a low pass along the coast over Batumi: buildings, trees and water.
   - **Airfield** — parked aircraft on the ramp at Batumi: detailed models and shadows.
   - **Clouds** — flying through a broken cloud layer.

   There is no combat and nothing random, so every run sees the same thing.
5. **Every frame is timed.** One screenshot is taken per scene.
6. **DCS closes by itself** and your original settings file is put back.

The quick test does this for your current settings, then for its recommendation, and
repeats with a corrected recommendation if the first one missed the goal.

The thorough test adds a measuring phase before that. It measures each expensive
setting at its lowest and highest level (shadows, clouds, visibility range, water,
ambient occlusion and so on), one change at a time:

- **Most settings are measured inside one long DCS session.** DCS stays open; the tool
  changes one setting, restarts only the mission (about a minute per setting) and
  flies the three scenes again in a shorter form. You will see the mission reload
  again and again; that is normal. The session begins with a warm-up that is thrown
  away, and it begins and ends with your own settings: if those two readings
  disagree, something else was using the PC and the whole session's numbers are
  discarded.
- **Textures and terrain textures get a DCS start each**, because DCS only applies
  them properly after a restart or a long reload.
- A few settings that cost almost nothing (anisotropic filtering, civilian traffic,
  heat blur, volumetric lights, cockpit lighting) are not measured one by one.

Then it searches and confirms as the quick test does. If one DCS start fails, the
test retries or skips that measurement and carries on. If measurements had to be
discarded, the result says so and suggests running the test again with other
programs closed.

## What is measured

- **Average frame rate** in each scene.
- **1% low** — the frame rate your PC holds 99% of the time. This is the number that
  decides whether DCS *feels* smooth, and it is the one the goal is set on.
- **Stutters** — single frames that took much longer than normal.
- **Video memory** in use on the graphics card at the peak (this includes whatever
  other programs are using).

During a test, vertical sync and the frame-rate cap are switched off so the numbers
show what the PC can really do. Your own choices for both come back afterwards.

**You choose what matters most** before the test starts:

| Choice | What you get |
|---|---|
| **Smoothness** | The highest frame rate your monitor can show (up to 120 FPS in the worst moments), even if the picture looks plainer. For competitive flying. |
| **Balanced** (recommended) | Never choppy and looks great: at least 60 FPS in the worst moments, and a higher rate (72, 90, up to your monitor's) only while about 80% of the best possible picture is kept. |
| **Quality** | The best-looking picture your PC can show while still holding 60 FPS in the worst moments. |

The tool then chooses the goal automatically from your monitor and PC, and tells you if
it settled for a lower frame rate. The report shows the goal and your choice. If the
result looks too plain, run the test again with **Quality**; if it does not feel smooth
enough, use **Smoothness**. (In VR every choice leans more toward smoothness, because a
missed frame is felt in a headset.)

**Your own frame-rate goal.** Under the three choices there is a **Frame-rate goal** list.
Leave it on *Automatic* and the tool aims for your monitor's refresh rate, as described
above. Pick a number (30, 40, 45, 50, 60, 75, 90, 100 or 120 FPS) and the tool works toward
that instead:

- **Lower than your monitor** (for example 30 or 45 on a 60 Hz screen) if you cap DCS there
  anyway. The tool then spends the spare performance on a better-looking picture.
- **Higher than your monitor** (for example 75 on a 60 Hz screen) if you want room to spare.
  Busy maps and multiplayer run slower than the test scenes, so settings that hold 75 in the
  test are more likely to stay at 60 there.

The scorecard is graded against your goal too, and the report says the goal was your own.
For goals above 60 the three choices still apply: Balanced and Quality may settle for a lower
step (90, 72 or 60) if holding your number would cost too much picture, and the test log says
so. Goals of 60 and below are held as they are. Your pick is remembered for this DCS profile.

**In a headset** the goal is the headset's refresh rate. If your headset can run at more than
one rate, a **Refresh rate you run the headset at** list appears under the profile name. Pick
the rate your headset is really set to (for example 72 Hz on a Quest 3); the scorecard and,
in the VR test builds, the test then aim for that. The tool does not change the headset's own
refresh rate; that stays in the headset's software.

### Comparing DLAA and DLSS side by side (optional)

Tick **Compare DLAA and DLSS side by side** before a test to choose between them by eye.
When the normal test is done, DCS also runs with DLAA, DLSS Quality and DLSS Balanced.
Only that choice changes; every other setting stays as you have it, including your
sharpness. A setup the test already measured is not run again, so this adds up to three
DCS starts.

The report then shows the frame rate of each and a screenshot of the same moment, next
to each other. Open the screenshots at full size to compare them. A still picture does
not show shimmer or ghosting in motion, so try your favorite in a flight too.

The comparison never changes the recommendation. It is offered when DLSS can be used
(an NVIDIA card, or a profile that already has DLSS or DLAA selected) and the test runs
on the monitor.

## The result

After a test the window shows:

- the change in overall score, for example **Overall B (80) → A (93)**, with the test
  date, how long it took and how many times DCS was started,
- one table comparing **Before** and **Recommended** as measured in DCS: grade, frame
  rate in the worst moments, average frame rate, video memory and image quality,
- every setting that would change, in plain words, with what you get for it and what
  it costs on your PC. A cost marked *measured* was timed on your PC; one marked
  *estimate* comes from the tool's model,
- after a thorough test, a table of what each expensive setting costs on your PC,
- before and recommended screenshots of the same moment in each scene,
- anything still worth knowing that the tool does not change, such as a DCS
  resolution larger than your monitor.

### The saved report

Every test also saves this result as a page you can keep or share. Press **Open the
saved report** to see it in your browser. It is in
`Saved Games\<your DCS profile>\DCS Graphics Optimizer Reports\report-<date>-<time>\`
as `report.html` with the screenshots beside it; send the whole folder if you want to
show someone. The result stays in the window after you press Apply, marked as applied.

### If multiplayer still stutters

The tool tunes your PC. A stutter you only get in multiplayer can also come from the mission or the
server. One line under the result links to [MissionRX](https://fox3servers.com/mission-reliability),
which checks a mission file, and to [Fox3 dedicated servers](https://fox3servers.com/servers/dcs).
The links only open those pages in your browser; the tool sends nothing to them.

A saved report looks like this:

![A saved test report](img/sample-report.png)

If your settings are already the best match, it says so and offers nothing to apply.
If your PC cannot reach even the lowest goal, it recommends the smoothest result it
measured and says the goal was not reached.

Press **Apply these settings** to use the recommendation (DCS must be closed). Press
**Undo last change** at any later time to go back.

Each change has a tick box. Untick any you'd rather keep as they are, for example
visibility range if you need it for spotting, and the button changes to **Apply the
ticked settings**. Unticked settings are left exactly as they were. The test measured the
recommendation as a whole, so a partial mix can come out a little faster or slower than
the report says. The "Cost on this PC" column shows each change as a share of your frame
rate. Where the cost was measured, it also gives frames per second on your average frame
rate (for example "About 8% of frame rate, -14 FPS (measured)"). When there's only one
change, it shows what DCS really measured before and after.

**What limits your frame rate** shows how busy your graphics card was in each scene of
your own settings. During the test vertical sync is off and there is no frame cap, so a
graphics card that isn't kept busy is waiting for the processor. Near 100% means the
graphics card is the limit: picture settings (resolution and upscaling, shadows, clouds)
move your frame rate. Well below that means the processor is the limit: settings that add
things to draw (visibility range, civilian traffic, trees and scenery detail) help more,
and busy multiplayer servers and detailed aircraft will run slower than the test.

A change is only recommended when it is clearly better looking and still holds the
goal. The tool never recommends something that measured worse than what you have.

## A worked example

A real thorough test, run on 10 November 2026 with nothing else using the PC.

**The PC:** Ryzen 7 9800X3D, GeForce RTX 4080 (16 GB), 62 GB memory, DCS 2.9.31,
rendering at 3840 x 2160 with DLSS on a 143 Hz monitor. The goal was therefore
120 FPS in the worst moments.

**The test:** 37 minutes, 10 DCS starts. One of those starts was the long session
that measured 16 setting changes without restarting DCS (17 minutes).

**The result:**

| | Before | Recommended |
|---|---|---|
| Overall score | B (80) | A (93) |
| Settings grade | B (72) | A (94) |
| Image quality (share of maximum) | 53% | 89% |
| Average frame rate | 260 FPS | 171 FPS |
| 1% low (worst moments) | 166 FPS | 123 FPS |
| Video memory at peak | 6.2 GB | 7.7 GB |

The "before" settings were leaving performance unused: they ran far above what the
monitor can show while textures, shadows and view distance were turned down. The
recommendation spends that spare performance on image quality and still holds the
goal.

Per scene (average / 1% low, in FPS):

| Scene | Before | Recommended |
|---|---|---|
| City | 274 / 204 | 181 / 144 |
| Airfield | 280 / 216 | 178 / 144 |
| Clouds | 225 / 166 | 155 / 123 |

**What it changed:**

| Setting | Before | Recommended |
|---|---|---|
| Upscaling | DLSS Balanced | DLSS Quality |
| Textures | Medium | High |
| Terrain textures | Low | High |
| Shadows | Medium | High |
| Terrain object shadows | Flat | Default |
| Visibility range | Medium | Extreme |
| Forest distance | 50% | 100% |
| Grass / clutter distance | 750 m | 1500 m |
| Anisotropic filtering | 2x | 16x |
| Screen-space reflections | Off | On |
| Screen-space shadows | Off | On |
| Cockpit global illumination | Off | On |
| Civilian traffic | Low | High |
| Heat blur | Off | Low |

It left clouds on Ultra, and deliberately left ambient occlusion off and water on
Medium, because the measurements below showed those are the most expensive settings
on this PC for what they add.

**What each setting cost on this PC** (extra frame time at its highest level compared
with its lowest):

| Setting at its highest level | Cost |
|---|---|
| Ambient occlusion (High) | 14.7% |
| Clouds (Ultra) | 9.9% |
| Water (High) | 8.2% |
| Visibility range (Extreme) | 6.6% |
| Terrain object shadows (Default) | 5.4% |
| Shadows (High) | 4.2% |
| Screen-space shadows (On) | 3.9% |
| Grass / clutter distance (1500 m) | 2.4% |
| Screen-space reflections (On) | 2.3% |
| Terrain textures (High) | 1.8% |
| Forest distance (100%) | 1.8% |
| Textures (High) | 0.4% |

Repeated measurements of the same settings differ by about 1–2%, so the bottom of this
table is within measuring noise. These costs belong to this PC, this resolution and
these scenes; yours will differ, which is the reason to measure.

The same moment of the city scene, before and after:

![City scene before](img/sample-city-before.jpg)

![City scene with the recommended settings](img/sample-city-after.jpg)

## What the tool changes, and what it never touches

It may change: textures, terrain textures, shadows, terrain object shadows, clouds,
visibility range, water, ambient occlusion, screen-space reflections and shadows,
cockpit lighting, anisotropic filtering, volumetric lights, forest and grass
distance, civilian traffic, heat blur, and the anti-aliasing / upscaling mode
(DLAA, DLSS, MSAA, TAA, FSR).

It never changes: resolution, monitor setup, full-screen mode, vertical sync, your
frame-rate cap, field of view, gamma, color grading, lens effects, motion blur,
VR settings, controls, sound, gameplay or module options.

## Safety

- Your original settings are restored after **every** DCS start during a test.
- If the PC crashes, DCS hangs, or you close the tool mid-test, your original settings
  are restored the next time you open the tool. A DCS start that takes longer than
  10 minutes is closed automatically.
- **Apply** keeps a dated copy of your previous settings; **Undo** restores it.
- Nothing inside the DCS installation folder is modified, so DCS's file check stays
  clean and multiplayer is unaffected.
- The tool never runs while you are flying and does nothing in multiplayer.
- The tool sends nothing about you, your PC or your results over the internet (see "Reporting a
  problem"). The one thing it does ask for is the update check: when the window opens, the tool asks GitHub for this
  project's list of releases, the same as opening the releases page in a browser. Nothing about
  you, your PC or your settings goes with it. If a newer version is out, a notice with a
  **Download** button appears at the top; the button opens the release page in your browser.
  The version you have is shown at the bottom of the window.

## Files it creates

All inside your `Saved Games\DCS` (or `DCS.openbeta`) folder.

Only while a test is running, removed afterwards:

- `Scripts\Hooks\dcstune_bench.lua` — the script that flies the camera and times frames
- `Missions\dcstune_bench.miz` — the test mission
- `Config\dcstune_directive.json`, `Config\dcstune_result.json`
- `Config\options.lua.dcstune-original`, `Config\dcstune-journal.json` — your saved
  settings and the note that lets them be restored after a crash

Kept:

- `Config\dcstune-report.json` — the last test result
- `DCS Graphics Optimizer Reports\report-<date>-<time>\` — one folder per test: the report page
  and its before and recommended screenshots
  and `audit.json`, a plain list of what the tool saw and measured (hardware, DCS version,
  VR headset and software, graphics and VR settings, results). It has no names, folder paths or
  account details, and the tool never sends it anywhere; it is there for you to share if asked
- `Config\dcstune-calibration.json` — what tests learned about your PC, one set for each test setup (map, aircraft, cockpit scene, headset)
- `Config\dcstune-prefs.json` — what you picked in the window, if anything: your headset, the
  refresh rate you run it at, and your own frame-rate goal
- `Config\options.lua.dcstune-bak-<date>-<time>` — your settings from before each Apply
- `Config\dcstune-last-failure.log` — a copy of DCS's log, only if a test run failed (the tool never sends it; see "Reporting a problem")

Outside that folder:

- `%APPDATA%\DCS Graphics Optimizer\folders.json` — only if you used Browse or Change: the DCS and
  Saved Games folders you picked
- `%TEMP%\dcsgo-restarted-by-explorer` — a tiny marker, only if the tool had to restart itself
  through File Explorer (see "If something goes wrong")

The tool writes nothing to the Windows registry and nothing inside the DCS World install folder.

## Removing it

There is nothing to uninstall: the tool is a single program file and is not installed, so it does
not appear in Windows' list of apps. To remove it:

1. Delete `DCSGraphicsOptimizer.exe`.
2. Optional, to remove every trace: in `Saved Games\DCS\Config` (and `DCS.openbeta` if you have it)
   delete the files starting with `dcstune`; delete the `DCS Graphics Optimizer Reports` folder in
   `Saved Games\DCS`; and delete the `%APPDATA%\DCS Graphics Optimizer` folder if it exists.
3. If you want your settings from before you first pressed Apply, use **Undo last change** before
   deleting anything, or rename the oldest `options.lua.dcstune-bak-<date>-<time>` to `options.lua`.
   Otherwise you can delete those backup files too.

Your DCS settings stay as they are: if you applied a recommendation, it remains in `options.lua`.
The test script and mission (`Scripts\Hooks\dcstune_bench.lua`, `Missions\dcstune_bench.miz`) are
only there while a test runs. If a test was interrupted, the tool removes them the next time it
starts, and the script also deletes itself the next time DCS starts; you can delete both by hand.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Where is DCS World installed?" | The tool looked in the registry, your Steam libraries and the usual folders on every drive and did not find DCS. Press **Browse** (or paste the path) and pick the main DCS World folder, the one that contains `bin`. Steam: `...\steamapps\common\DCSWorld`. The choice is remembered. |
| "Where are your DCS settings?" | Your `Saved Games\DCS` folder was not found, for example because Saved Games is on another drive. Press **Browse** and pick the `DCS` folder inside Saved Games (the one that contains `Config\options.lua`). If there is none, start DCS once and close it. |
| The tool rates the wrong settings folder (for example a backup copy, or `DCS` instead of `DCS.openbeta`) | The folder in use is shown at the top of the window. Open the **Change** list next to it and pick the right one, or **Other folder...** to browse to it. The tool remembers your choice. |
| The optimizer closes and opens again right after you start it | It was started from a web browser (Firefox and browsers built on it) with a setting that would stop DCS from starting. It restarts itself once through File Explorer to drop that setting. Nothing to do. |
| "Windows started this program with a setting from your web browser ..." | Close the optimizer and start `DCSGraphicsOptimizer.exe` by double-clicking it in File Explorer, not from the browser's download list. |
| "This is the Steam edition of DCS, and Steam is not open" | Open Steam and sign in (tick "Remember me"), then try again. DCS gets its licenses from Steam. |
| Steam asks whether to launch DCS with custom arguments | This should no longer appear. If it does, click **Continue**: the test needs those options, and they only apply to this test run. The tool waits up to 5 minutes for you, then follows the DCS that Steam starts. |
| "DCS is running. Close it first" | Close DCS completely, then try again. |
| DCS opens and sits at a login box | Log in once in DCS with auto-login on, close DCS, run the test again. |
| "Windows only starts your DCS as administrator ..." (older versions: "[WinError 740] The requested operation requires elevation") | Your DCS.exe is set to always run as administrator, and the optimizer was started normally, so Windows would not let it start DCS. Either close the optimizer, right-click it and choose **Run as administrator**, or switch the setting off for DCS: right-click `DCS.exe` in the `bin-mt` folder of your DCS install, **Properties**, **Compatibility**, untick **Run this program as an administrator**. Nothing was changed by the failed try. |
| "Another program is using your graphics card" | Close other games, video renders, AI tools and browser videos, then try again. |
| "Another program was using the PC during part of this test" | The result is still safe to use, but some measurements were discarded. For the best result, close other programs and run the test again. |
| "DCS closed without writing a benchmark result" | DCS crashed or was closed. A copy of its log is saved as `Config\dcstune-last-failure.log`. Start DCS normally once, then try again. |
| "DCS crashed during startup" (or "during the test") | DCS wrote a crash report, so the test stopped at once and your settings were put back. A copy of its log is saved as `Config\dcstune-last-failure.log`. Check that DCS starts normally on its own; if it does, please send us that log. |
| "WARNING: DCS loaded the Microsoft Visual C++ runtime ... from this program's own temporary folder" in the test log | The problem behind GitHub issue #58. Please tell us in that issue. |
| "DCS is taking longer than usual but is still working ..." in the test log | Nothing to do. An add-on is doing one-time work and DCS is frozen until it finishes. The usual case is Tacview building its terrain files the first time it records on a map, which can take several minutes. The test waits up to 15 extra minutes as long as DCS keeps writing to its log, then carries on. It only happens once per map. |
| "DCS did not finish the benchmark in time" | Start DCS normally once to check it reaches the main menu (an update or a first-time shader build may be pending), then try again. On versions before 0.1.0-beta.21 this also happened when Tacview built its terrain files during the test; get the newest version, or simply run the test again. |
| "An earlier test was interrupted. Your original settings have been restored." | Nothing to do; this is the safety net working. |
| "An earlier test was interrupted, and your DCS settings file was damaged. Your settings from before that test have been put back…" | The settings file was cut short, for example by a power loss. Check your settings in DCS; the damaged file is kept next to it as `options.lua.dcstune-damaged-…`. |
| "An earlier test was interrupted, and your DCS settings have changed since then. Your current settings were kept; only values left over from the test were taken out." | Nothing to do. Everything you changed in DCS since that test is still there, unless you picked a value the test had also tried; the tool can't tell those apart, so they go back to what you had before the test. **Undo last change** brings the settings file back exactly as the tool found it. |
| The window shows the wrong DCS profile | The tool uses the profile your DCS install uses. Other profiles are listed in `Saved Games`; profile choice in the window is not available yet. |
| DCS feels worse after Apply | Press **Undo last change**. |

Details of each run are written to `Saved Games\DCS\Logs\dcs.log` on lines containing
`DCSTUNE`.

## Current limits

- VR is partly supported. If VR is switched on in DCS, the scorecard is rated for your
  headset: it names the headset it found, aims at the headset's refresh rate instead of
  the monitor's, and lists VR-specific advice (pixel density, quad views, effects that
  do not work well in a headset). That frame rate is a rough estimate, and it says so.
  The tests still run on the monitor and no VR setting is changed; testing inside the
  headset is in development. Pimax Crystal headsets are recognized by name so far;
  other headsets are rated as a typical headset.
- Tested so far on one PC with an NVIDIA card. AMD and Intel graphics cards are
  supported in the code but not yet tested.
- The image-quality scores behind the recommendation are a judgment of what each
  setting adds visually. If you care more about one thing (for example long
  visibility for spotting), adjust that setting yourself after applying.

## Reporting a problem

The tool does not send your results anywhere. To tell us about a problem, a result that feels
wrong or an idea, use either of these (both have a button at the bottom of the window):

- [GitHub issues](https://github.com/Fox3Luck/DCS-Graphics-Optimizer/issues) — best for problems, so everyone can follow the fix
- the [DCS channel on the Fox3 Discord](https://discord.com/channels/814940459134484511/1571736773682274427) — best for questions and quick feedback

What helps most:

- The report folder of the test (see "Files it creates"), zipped. Its `audit.json` lists what the
  tool saw and measured: processor, graphics card and driver, memory, monitor resolution, DCS
  version, VR headset and software, your graphics and VR settings and the measured frame rates.
  It has no names, folder paths or account details.
- **When a test fails**, the window shows a short extract of DCS's log for that run: the lines
  the benchmark wrote, DCS's errors and warnings, and the end of the log. Your Windows user name
  and folder paths are replaced by `<USER>`, `<SAVED>` and `<DCS>`, and lines that mention
  logins, passwords, tokens, serials or e-mail addresses are left out. Mod and module names stay
  in, because they are often the cause. Press **Copy the failure log** and paste it into your
  issue or Discord message.

Versions 0.1.0-beta.6 to beta.21 could send anonymous results if you agreed to it. That has been
removed: newer versions do not ask and send nothing.
