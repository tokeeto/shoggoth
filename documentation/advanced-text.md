# Advanced text: references, dynamic values and snippets

[← Back to the manual](manual.md)

This chapter is for when basic formatting isn't enough: text that updates itself, typing common phrases in a few keystrokes, and exact control over layout. For basic formatting, see [Writing card text](writing-text.md).

## Referring to other cards

When one card mentions another, like a signature card saying *"Roland Banks deck only."* or a story card naming a location, you can **refer** to the other card instead of typing its name. If you rename the card later, every reference updates.

Press **Ctrl+L** (or **Edit → Insert Link**) in any text field. Pick a card, encounter set or the project from the search list, and Shoggoth inserts a reference like this:

```
<:3f2a9c1e-… >
```

The cursor is placed right before the `>`. Type what you want from the card:

| Reference | Shows |
|---|---|
| `<:id name>` | The card's (or encounter set's, or project's) name |
| `<:id front.traits>` | A field on the card's front |
| `<:id back.victory>` | A field on the card's back |

Leave out the ID to refer to *the card you're writing on*: `<: front.health>`.

References show values that are **set on that card**. They can't show a value the card only gets from its template's defaults.

The **Investigator template** (see [Your first project](first-project.md#getting-a-head-start-with-templates)) uses references this way: the investigator's deckbuilding requirements name the signature cards, and the signature card names its investigator.

## Dynamic values

These tags are replaced with information about the card when it's drawn:

| Tag | Becomes |
|---|---|
| `<name>` | The card's name |
| `<copy>` | The same field's value from the card's *other* side |
| `<exn>` | The card's collection number (its number in the whole project) |
| `<exi>` | The project's icon |
| `<esn>` | The card's number within its encounter set, like `4` or `4-6` |
| `<est>` | The total number of cards in the encounter set |
| `<esi>` | The encounter set's icon |
| `<copyright>` | The card's copyright text |

Most templates already use these. The name field is `<name>`, and the collection line is built from `<esn>/<est>` and `<exn>`. You can also use them in your own text, for example "*Search the encounter deck for a copy of `<name>`*". See also [Controlling card numbering](numbering.md).

## Snippets: whole phrases in a few keystrokes

Arkham cards repeat a lot of phrasing. **Snippets** type it for you. Press **Ctrl+Space** in a text field, and a small box shows which keys are available. Press them one after another:

| Keys | Inserts |
|---|---|
| Ctrl+Space, T, I, 3, F | `test <intellect> (3). If you fail ` |
| Ctrl+Space, U, C, 4 | `Uses (4 charges)` |
| Ctrl+Space, L, O, R, Space | `(Limit once per round.)` |
| Ctrl+Space, A, 1, 1 | `You get +1 <combat> for this attack. This attack deals +1 damage.` |
| Ctrl+Space, C, S, 2 | `Seeker cards (<seeker>) level 0-2.` |

The first key picks a group: **T**est, **C**lass (for deckbuilding), **L**imit, **E**lder sign effect, **A**ttack, **U**ses, **F**ast, **O**bjective, **P**ut into play, or **R**eminder (a collection of common phrases). You don't need to memorize anything, because the box always shows the next options.

### Your own snippets

**Tools → Show Snippet File** opens `snippets.py`, your personal snippet file. It comes with an example. Each snippet is a key sequence and a small Python function that returns the text to insert:

```python
def hello_world(face, card, project):
    """Hello world"""
    return "Hello, world! "

SNIPPETS = [
    (("z", "h"), hello_world),   # Ctrl+Space, Z, H
]
```

The function gets the side, card and project you're editing, so a snippet can insert text based on the card, like its name or its traits. It can even change the card directly. The first line of the docstring is the label shown in the key box. Your snippets are added to the built-in ones, and a snippet with the same keys as a built-in one replaces it.

> The snippet file is ordinary Python and runs with full access to your computer. Only put code in it that you understand, and don't paste in snippet files from people you don't trust.

## Fine-tuning layout

For when the automatic layout isn't quite right. There are two kinds of formatting:

- **Line styles** apply to whole lines: alignment, indenting, story text, rules and spacing. They're written on a line of their own that starts with `:::`.
- **Text styles** can apply to just a few characters: they're tags around the text, like `<size 60>small</size>`.

### Line styles

```
::: center
These lines are centered.
So is this one.
:::
Back to normal.
```

A `:::` line with options starts a block; a bare `:::` line ends it. Blocks can be nested, and one line can hold several options, separated by commas: `::: center, indent 40`. Lines with `:::` aren't drawn and take no space.

| Option | Effect |
|---|---|
| `::: center`, `::: right`, `::: left` | Alignment of the lines in the block |
| `::: indent 40` | Indent the lines of the block by that many pixels |
| `::: blockquote` (or `::: story`) | Story text style, as on story cards and act/agenda backs |
| `::: margin 20` | Add that much vertical space here |
| `::: hr` | A horizontal rule across the text box |
| `::: valign center`, `::: valign bottom` | Vertical position of the text from this line on. See [Vertical alignment](#vertical-alignment). |

`margin`, `hr` and `valign` happen once, where they are: they don't start a block, so they need no closing `:::`.

### Text styles

| Tag | Effect |
|---|---|
| `<size 60>` ... `</size>` | Font size for part of the text |
| `<spacing 1.1>` | Letter spacing. Values above 1 spread letters apart, below 1 squeeze them together. |
| `<u>` ... `</u>` | Underline |
| `<dbl>` ... `</dbl>` | Double underline, as used for headings on some story cards |
| `<s>` ... `</s>` | Strikethrough |
| `<br>` | Line break within a paragraph |

If you prefer typing `[b]bold[/b]` to `<b>bold</b>`, choose square brackets under **File → Settings → Display → Tag brackets**. Shoggoth then shows and accepts tags that way, but always saves them with `<` `>`, so the project file looks the same for everyone.

### Older projects

Before Shoggoth's project format 1, line styles were tags too (`<center>`, `<indent 40>`, `<blockquote>`, `<margin 20>`, `<hr>`, `<align bottom>`, `<valign>`). When you open an older project and choose **Upgrade**, Shoggoth rewrites them as `:::` lines, keeping every card's layout as it was. Two things look different afterwards:

- A tag in the middle of a line moves to a `:::` line above it. That's where it took effect anyway: a line is aligned and indented by whatever is in effect where it ends.
- `<center>Text</center>` followed by more lines drew `Text` *left*-aligned, because the closing tag came before the line ended. The upgrade keeps it that way, so the tags simply disappear. Wrap the line in a `::: center` block if you want it centered.

Shoggoth no longer reads the old tags: typed now, `<center>` shows up as text on the card. If you choose **Ignore** when opening an older project, its old line tags show up that way too until you upgrade. The same goes for your own templates (defaults files in a project folder): replace their old line tags with `:::` lines by hand.

Pixel values are in card pixels. A card is about 1500 pixels wide, and normal rules text is around 70 pixels tall. To see the exact text box a field is drawn in, turn on **Settings → Display → Show layout regions**.

Text boxes aren't always rectangles. Many templates wrap text around the art or around icons, and Shoggoth follows those shapes automatically.

## Vertical alignment

Text starts at the top of its text box. A `::: valign` line places the text from that line on somewhere else:

| Line | Effect |
|---|---|
| `::: valign top` | At the top of the text box. This is the default. |
| `::: valign center` | Centered in the rest of the text box. |
| `::: valign bottom` | At the bottom, so the last line sits as low as it can. |

You can use several in one text, to keep one part at the top and another at the bottom. They must come in the order top, center, bottom, and each is optional. The center part is then centered in the space left between the two others:

```
This stays at the top.
::: valign center
This is centered between the two.
::: valign bottom
This sits at the bottom.
```

Any other order or combination has no defined result.

## Colored text

```
<color "darkred">Forced</color> - When this card enters play...
```

Everything between `<color "...">` and `</color>` is drawn in that color, including icons and underlines. The color can be a name (`red`, `darkgreen`), a hex code (`#8b0000`) or `rgb(139, 0, 0)`. Colors can be nested: after an inner `</color>`, the text goes back to the outer color. An unknown color is ignored, and the text keeps its color.

## Images in text

```
Place 1 <image src="icons/key.png"> on this location.
```

The image is scaled to the height of the text. The path works like any other image path: relative to the project file, or absolute. Add `color="inverted"` to invert a black icon to white, or any color, like `color="#8b0000"` or `color="red"`, to tint a grayscale icon. The *Image* button above text fields inserts the tag for you. Use **Tools → Icon Browser** to preview icons in the active project's `icons` folder and copy or insert their references.

For custom fonts in text, see [Using your own fonts](fonts.md).

## Language-dependent text

- **Card language** is set per project (see [Your first project](first-project.md#project-settings)), and can be overridden for a single card with **Language Override** in the card's *Basic info*.
- **Hyphenation** and **French punctuation** are set per project, in the project editor.
- In [your own card types](custom-card-types.md), `%:KEY` looks up a translated word, like `%:ENEMY`, from the asset pack's translation files. That's how the built-in templates print "ENEMY" in the card's language.

---

Next: **[Using your own fonts →](fonts.md)**
