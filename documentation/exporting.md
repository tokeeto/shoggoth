# Exporting card images

[← Back to the manual](manual.md)

Card images are the starting point for almost everything else: printing, Tabletop Simulator, sharing online. Shoggoth has several ways to get them, from a single card to a saved export setup that runs your whole pipeline.

Exports go to a folder called `Export of <project name>` next to your project file, unless you choose another folder.

## One card, right now

**Export → Quick Export Current Card** (**Ctrl+E**) saves the front and back of the card you're looking at. There's no dialog. It uses the size and format from **File → Settings → Export**.

To export a single encounter set, right-click it and choose **Export Set** (or use the _Export Set_ button in the encounter set editor). That opens a one-time image export already limited to that set.

## The whole project: export setups

**Export → Export Project** (**Ctrl+Shift+E**) opens the export dialog. It's built around **export setups**: named, saved recipes such as "Print shop", "TTS playtest" or "Everything". They're saved _inside the project_, so they're there next time, and they travel with the project if you share it.

A setup is a list of **entries** that run from top to bottom. Each entry is one kind of export:

| Entry                  | What it makes                                                                      |
| ---------------------- | ---------------------------------------------------------------------------------- |
| **Images**             | Card image files                                                                   |
| **PDF**                | A printable PDF (see [Printing your cards](printing.md))                           |
| **Tabletop Simulator** | A TTS deck/bag (see [Playing digitally](playing-digitally.md))                     |
| **arkham.build**       | A JSON file for the arkham.build deck builder                                      |
| **Guides**             | PDF and/or HTML versions of your campaign guides                                   |
| **Submit to cloud**    | Uploads what the earlier entries produced (see [Sharing your project](sharing.md)) |

To make one:

1. Click **Add New...** next to _Export setup_ and give it a name.
2. Click **Add Entry** for each export you want, and set its options. Use ▲ and ▼ to reorder entries.
3. For images, PDF, TTS and arkham.build, choose the **scope**: all cards, player cards, campaign cards, specific encounter sets, or specific hand-picked cards.
4. Click **Export**. The setup is saved and run.

Once saved, a setup can be run straight from **Export → Setups** without opening the dialog. Change something on a card, then run "Print shop" again.

For a one-off export that you don't want to keep as a setup, use **Export → One-Time Export**. It's the same dialog, and its button is _Export (Don't Save)_.

## Sizes for every use

Wherever you pick an image size (quick exports, export setups, the PDF images and the preview), you can choose a preset for what the images are for, or set your own width and bleed:

| Use | Size | Format |
|---|---|---|
| **Print, FFG format** | Full resolution, cut to official cards, with bleed (1595 × 2221 px) | JPEG 95% |
| **Print, MPC format** | Full resolution in the slightly wider size most print shops such as MakePlayingCards use, with bleed (1644 × 2223 px) | JPEG 95% |
| **MPC Chrome extension** | The same size as Print, MPC format (1500 × 2079 px cut, 1644 × 2223 px with bleed), lossless, for the MPC Chrome extension | PNG |
| **Proof read** | Half resolution, without bleed (726 × 1039 px) | JPEG 80% |
| **Tabletop Simulator** | What the TTS export uses: the full card, without bleed (1500 × 2100 px) | WebP 80% |
| **Mini** | Quarter resolution, without bleed (363 × 519 px), for thumbnails and chat | JPEG 80% |
| **Photoshop** | The full template canvas with bleed (1644 × 2244 px) | PNG |

The print presets use JPEG at 95%: in print it looks the same as PNG, and the files are a fraction of the size, which is what print shops recommend. The size shown under the choice is what you'll get, bleed included. The Tabletop Simulator and arkham.build exports always use the sizes those platforms need, whatever you pick here.

## Image options

| Option                 | What it does                                                                                                                                                                                                                                          |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Destination folder** | Where the files go. Relative paths are relative to the project folder.                                                                                                                                                                                |
| **Use**                | A preset for a common use, which fills in the size, bleed, format and quality below (see [Sizes for every use](#sizes-for-every-use)). Change any of them and it becomes **Custom**. |
| **Width**              | The width of the cut card in pixels, without bleed; the height follows. Next to it, the **cut**: **FFG** (the official card size, 61.5×88 mm), **MTG** (63.5×88 mm, which most print shops use) or the **full template canvas**. |
| **Format**             | **PNG** is lossless, with the best quality and the biggest files. **JPEG** gives small files, and 90–95% quality looks great. **WebP** is small and lossless at 100%, but not every program opens it.                                                 |
| **Bleed**              | The extra margin of art around the card that print shops cut off, in pixels: left and right, then top and bottom. Type your own numbers, or pick a **Bleed preset**. |
| **Bleed preset**       | **FFG** (3 mm, what Fantasy Flight's printer uses), **MPC** (what MakePlayingCards and most print shops ask for: 1/8 inch, as near as the card template allows), **Shuffled Ink** (1/16 inch), **Full** (all the bleed the card template has; the same as MPC) or **None** (for screens). The pixels follow the width. A card only has so much art around it: if you ask for more bleed than that, Shoggoth says how much fits and won't export until you lower it or pick a wider cut. |
| **Rounded corners**    | Cuts the corners round, like a real card. The card is then exported without bleed.                                                                                                                                                                   |
| **Include backs**      | Exports every card's back. Without it, the shared player and encounter backs are exported only once.                                                                                                                                                  |
| **Separate versions**  | Exports one image per copy. A treachery with 3 copies becomes three files numbered `4/20`, `5/20` and `6/20`, instead of one file numbered `4-6/20`. Use it for print-and-play and anything that needs every physical card.                           |
| **Rotate**             | Turns horizontal cards (acts, agendas, some investigators) upright, which makes print layouts simpler. Leave it off for digital use.                                                                                                                  |
| **File name format**   | See below.                                                                                                                                                                                                                                            |

### File names

| Format       | Example                          | Good for                                                                       |
| ------------ | -------------------------------- | ------------------------------------------------------------------------------ |
| UUID         | `3f2a…_ghoul_priest_front_0.png` | Default. Names never clash, even between projects.                             |
| Code + name  | `tdl_mm_12_front.png`            | Readable names built from the project and encounter set codes.                 |
| Order number | `012-card-a.png`                 | Print services that want files numbered in order, with `a`/`b` for front/back. |
| Name only    | `12_ghoul_priest_front.png`      | Browsing the folder by hand.                                                   |
| MPC Chrome extension | `012 Ghoul Priest-x2-a.png` | The MPC Chrome extension, which fills a MakePlayingCards order from a folder of images. |

The **MPC Chrome extension** names are `<number> <name>-<copies>-<side>`: the card's number in three digits (`000` without one), its name, `x2`, `x3`… when there's more than one copy (left out for one copy, and with *Separate versions*, where every file is one copy), and `a` for the front, `b` for the back. Acts and agendas are named by their number instead, like `003 Agenda 1-a.png`, with the letter only when it isn't `a` (`007 Act 2c-a.png`). Old-style rules cards, cards simply named *Rules*, become `000 Rules p 1-2-a.png`, `000 Rules p 3-4-a.png` and so on, in export order. When two cards in the export would get the same name, each gets a number after it (`000 Ghoul-1-a.png`, `000 Ghoul-2-a.png`).

### Ready-made image entries

**Add Entry → Images for the MPC Chrome extension** adds an Images entry with everything that extension needs already set: the **MPC Chrome extension** size (PNG, MPC cut, with MPC bleed), the matching file names, **Rotate** on and **Separate versions** off. Shops that want less bleed, such as Shuffled Ink, just need the bleed preset changed.

## arkham.build uploads

The **arkham.build** entry can upload its images and data to the Library of Celaeno for you, or leave the files for you to host yourself. See [arkham.build](playing-digitally.md#arkhambuild) in *Playing digitally*.

## Default settings

**File → Settings → Export** sets the size, format, quality and options for quick exports. The command palette has toggles for the most common ones ("Toggle: Export Separate Versions", "Set Export Size: Print, FFG format" and the other presets).

---

Next: **[Printing your cards →](printing.md)**
