# Keeping a finished project from changing

[← Back to the manual](manual.md)

Shoggoth and its templates keep improving: a text box moves a little, a font is replaced, a frame is redrawn. While you're still designing that's welcome. When you are far along — the cards are proofread, a print order is next week — you want the opposite: every card should come out exactly as it does today, until *you* decide otherwise.

**Freezing** a project does that.

## Freezing a project

Open the project and choose **Project → Freeze Project...**. Shoggoth tells you how much it will copy (the template pack is around 1 GB) and then:

- writes into the project which **version of Shoggoth** and which **version of the templates** it is made with;
- copies those templates into a folder called **`shoggoth`** next to your project file — together with Prince, if you installed it for PDF export, and with Shoggoth itself if you run the standalone app;
- saves the project.

That folder is now part of the project. Keep it with the project file when you move, back up or zip the project.

```
My Campaign/
  my_campaign.json
  art/
  shoggoth/          ← the frozen copy
    assets/
    prince/
    app/             (standalone app only)
```

If you had changed any template files yourself, your versions are what gets copied, and the project notes which files they were.

## Freezing a copy for print

Often you want to keep working on the project while the version you sent to the printer stays exactly as it was. **Project → Freeze a Copy...** does that:

1. Shoggoth asks you to save, if there are unsaved changes.
2. Choose a **new, empty folder** (not inside the project's own folder).
3. Shoggoth copies the project's whole folder there — the project file, your art, guides, everything beside it — together with the templates (and Prince, and the standalone app) in a `shoggoth` folder, exactly as freezing does.

Files the project uses from *outside* its folder (an illustration picked from your Downloads folder, say) are copied into an `outside files` folder in the copy, and the copy points to them there. The project you have open isn't touched: it keeps following updates as before.

When it's done you can open the copy right away; it starts in a separate Shoggoth window that uses the copy's frozen files.

## Working on a frozen project

Shoggoth decides which templates to use when it starts, so a frozen project has to be *started* with its own files. There are three ways:

- **Open it as usual.** Shoggoth notices the project is frozen and offers to **restart with its frozen files**. Say yes.
- **Start the copy inside the folder**: run the Shoggoth in `shoggoth/app/` (if there is one) and open the project from there.
- **From the command line**: `shoggoth my_campaign.json`, or `shoggoth -r my_campaign.json` to render it.

While Shoggoth runs this way, the templates in the folder are never updated, and Shoggoth doesn't offer to update itself. Your settings, your other projects and your cloud login are the same as always.

If you choose **Continue anyway** instead of restarting, the project opens with your installed templates. Nothing is harmed, but the cards may not look the way they will when rendered from the frozen files.

## Projects that only record what they were made with

When you open a project that was made with a different Shoggoth or different templates than you are running now — a frozen project whose folder is missing, say, because someone sent you only the project file — Shoggoth shows a short note in the status bar. The project works as usual; the note is there so a small visual difference doesn't come as a surprise.

To see such a project exactly as its author did, install the Shoggoth version it names, or ask for the `shoggoth` folder.

## Unfreezing

**Project → Unfreeze Project...** lets the project follow your installed Shoggoth and template updates again. You can keep the frozen folder (to go back later) or delete it. What the project was made with stays written in the project file.

To move a frozen project to newer templates on purpose, start your installed Shoggoth, open the project with **Continue anyway**, check the cards, and freeze it again: the folder is replaced with the current files.

## Good to know

- A frozen folder made on Windows contains the Windows app, one made on a Mac the Mac app. The templates work everywhere; on another kind of computer, use an installed Shoggoth (ideally the version the project names) and let it restart with the frozen files.
- Cloud projects can't be frozen, because their folder is synced.
- Translations and other modifications can be frozen like any project; the folder goes next to the modification's own file.

---

Next: **[Working with the project file directly →](project-files.md)**
