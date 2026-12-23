# Translating a project

[← Back to the manual](manual.md)

You can translate a project, yours or someone else's, **without copying it**. A translation is a small separate file that stores only what you changed. The original project is never touched. When its author fixes a typo or changes a card, the translation picks up the change automatically.

The same mechanism works for other changes too, like replacement art, different templates, or house-rule tweaks. Shoggoth calls all of these **modifications**. A translation is just the most common kind.

## Starting a translation

1. Open the original project.
2. Choose **Project → New Modification / Translation...**.
3. Choose **Translation** as the kind and pick (or type) the **language**. Choosing a language also sets the card language, so the text Shoggoth prints by itself, such as "ENEMY" or "Revelation –", is translated too.
4. Choose where to save the translation's file. Keep it next to the original project if you can.
5. Choose what to **populate the file with**:
   - **Nothing** (the usual choice): the file starts empty and only stores what you change.
   - **IDs only**: the file lists every card, encounter set and guide by its id, with no values yet. Handy when you want to fill it in by hand.
   - **Strings**: the file starts with all the text of the original project: names, traits, rules and flavor text, checkbox entries, encounter set names, guides and so on. File paths, stats, skill icons, card types and classes are left out. Pick this when a translator wants to work directly in the file with a text editor instead of in Shoggoth.
   - **Everything**: the file starts with every value stored in the original project, including illustration paths, pan and scale, stats and templates.

   Only values written in the original project are copied, never the card type's built-in defaults. Copied values stay in the file, even if you change them back to the original text, and they no longer follow the original project: if its author later fixes a typo in a copied text, the translation keeps its own copy.

The translation appears in the tree as *Project name [language]*. The original project must stay where it is, because the translation looks it up every time it's opened.

To continue later, open the original project and choose **Project → Open Modification / Translation...**. You can also open the translation file directly with **File → Open Project**.

## Translating cards

Select a card. In the **Translation View** (**View → Translation View**, the default for translations), you see each text field twice: the **original** on the left (read-only) and **your translation** on the right. It covers the name, subtitle, traits, rules text, flavor text, victory text and so on, for both sides of the card.

- Fields you haven't translated yet are marked, and a counter shows how many fields of the card you've changed.
- The reset button next to a field puts the original text back.
- In the preview, the **Original** toggle switches between your translated card and the original, for comparison.

For changes beyond text, like art, stats or templates, switch to **View → Modification View**. It shows the full card editor for your version next to a locked editor showing the original.

Encounter set names, the project name and campaign guides can be translated the same way. Select them in the tree as usual.

## Card numbers

Cards keep the collection and encounter set numbers they have in the original project, even when the translated names would sort them differently. To use another number, type it in the card's number fields in the **Modification View**. See [Controlling card numbering](numbering.md#numbers-in-translations-and-modifications).

If you numbered the cards of a translation with an older version of Shoggoth, those numbers are stored in the translation's file and still win over the original's. Remove the `project_number` and `encounter_number` lines under `cards` (and `card_amount` under `encounter_sets`) from the file to go back to the original's numbers.

## What you can't do in a modification

A modification changes what's *in* the original. It can't add or remove cards, encounter sets or guides. If your translation needs an extra card, ask the original author, or make a copy of the project instead.

## Replacement art

In a modification, image paths are looked up in the modification's own folder first, then in the original project's folder. To replace an image, for example art with text painted into it, put a file with the same relative path next to your translation file.

## Exporting a translation

Every export works on a translation exactly as on a normal project: images, PDFs, Tabletop Simulator and export setups. The exported cards contain the translated text, the translated automatic labels, and any replaced art.

Because a translation only stores text, the translator doesn't even need the original art. The original author can open your translation file next to their own project and export it with all their images.

## Sharing a translation

Send the translation file, and any replacement images, to people who have the original project. They open it next to their copy of the original.

To publish a translation to the Library of Celaeno, use a *Submit to cloud* export entry from the translation, like any other project (see [Sharing your project](sharing.md#publishing-to-the-library-of-celaeno)). The original project has to be published first. The translation is then listed on the original's page.

> Older versions of Shoggoth stored translations in a different format. Those files still open, and are converted to the new format the next time you save them.

---

Next: **[Advanced text →](advanced-text.md)**
