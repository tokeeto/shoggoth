import uuid
import subprocess
import sys
import re
import json
import html as html_module
from io import BytesIO
from pathlib import Path
from shoggoth import files, url_images
from shoggoth.pdf_exporter import _resolve_prince
from PIL import Image
import markdown as md_lib


SECTION_TYPES = ['cover', 'intro', 'prelude', 'interlude', 'scenario', 'blank']

# guide 'format' field → CSS @page size (the template itself is A4)
GUIDE_FORMATS = {
    'a4': 'A4',
    'letter': 'US-Letter',
    '75x95': '7.5in 9.5in',
}

# guide 'chapter' field -> which asset-pack manifest (shoggoth_assets/guide/<chapter>.json)
# supplies the HTML template and its image/font assets. Chapters are otherwise
# interchangeable -- everything but the template and its assets (and thus the
# resulting PDF layout) stays the same regardless of which is selected.
CHAPTER_TYPES = ['ch1', 'ch2']

# manifest keys that are consumed specially by html_format() (paper-format
# art override, template lookup) rather than being substituted generically.
_RESERVED_MANIFEST_KEYS = {'template', 'frontpage', 'a4_empty', 'a4_title'}


def _load_chapter_manifest(chapter: str, locale: str) -> dict:
    """Load a guide chapter's asset manifest: the HTML template plus a flat
    map of placeholder-name -> file path (relative to the asset pack root)
    for every image/font it needs. `guide/translations/<locale>.json`, if
    present, overwrites individual values (paths or, in principle, plain
    strings) from that base manifest for the given project language --
    mirroring how card rendering applies a locale's translation file."""
    manifest: dict = {}
    try:
        with open(files.guide_dir / f'{chapter}.json', 'r', encoding='utf-8') as f:
            manifest = json.load(f)
    except Exception as e:
        print(f'error while loading guide manifest for chapter {chapter!r}:', e)

    try:
        with open(files.guide_dir / 'translations' / f'{locale}.json', 'r', encoding='utf-8') as f:
            overrides = json.load(f)
        manifest.update({k: v for k, v in overrides.items() if not k.startswith('_')})
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f'error while loading guide translation {locale!r}:', e)

    return manifest


def _manifest_asset_uri(rel_path: str) -> str | None:
    if not rel_path:
        return None
    return (files.asset_dir / rel_path).resolve().as_uri()

_SECTION_CSS = {
    'cover': 'chapter cover',
    'intro': 'chapter intro',
    'prelude': 'chapter prelude',
    'interlude': 'chapter interlude',
    'scenario': 'chapter scenario',
    'blank': 'chapter',
}

_RESOLUTION_TEMPLATE = (
    ":::resolution\n"
    "## DO NOT READ<br>until end of scenario\n\n"
    "**If no resolution was reached (each investigator resigned or was defeated):** You all died. Tough luck.\n\n"
    "- The investigators lost the campaign.\n\n"
    "**Resolution 1**: *Huraa!*\n\n"
    "- Each investigator earns experience equal to the Victory X value of each card in the victory display.\n"
    "- The investigators win the campaign. Proceed to **Interlude 1 - Title Here**.\n"
    ":::\n"
)


def _scenario_markdown(es_id: str | None = None) -> str:
    if es_id:
        return (
            f"# [encounter:{es_id}:name]\n\n"
            ":::story\n*Flavor text.*\n:::\n\n"
            "## Setup\n\n"
            f"- Gather the [encounter:{es_id}:name] set.\n\n"
            ":::center\n"
            f"[encounter:{es_id}:icon]\n"
            ":::\n\n"
            "## Location layout\n"
            f"[encounter:{es_id}:location_overview:0]\n\n"
            "## Resolution\n\n"
            + _RESOLUTION_TEMPLATE
        )
    return (
        "# Title\n\n"
        ":::story\n*Flavor text.*\n:::\n\n"
        "## Setup\n\n"
        "- \n\n"
        "## Location layout\n"
        "[encounter:SET_ID:location_overview:0]\n\n"
        "## Resolution\n\n"
        + _RESOLUTION_TEMPLATE
    )


_DEFAULT_MARKDOWN = {
    'intro': (
        "# Campaign Tag Line\n"
        ":::story\n"
        "Awesome quote goes here\n"
        ":::right\n"
        "\\- Author, book\n"
        ":::\n"
        ":::\n"
        "\n"
        "[project:name] is a game for 1-4 investigators and their pets, to undertake a mission to find some missing girls, and maybe avoid getting bit in the process. Thread carefully.\n"
        "\n"
        "*[project:name]* is a fan made campaign for *Arkham Horror: The Card\n"
        "Game* for 1–4 players. *[project:name]* contains [project:number_of_scenarios] scenarios: [project:scenario_names]. Each of these scenarios may also be played on its own in Standalone Mode.\n"
        "\n"
        "## Contents\n"
        ":::toc\n"
        ":::\n"
        "\n"
        "## Expansion Icon\n"
        "The cards in the *[project:name]* campaign expansion can be identified by this symbol before each cards's collector number:\n"
        ":::center\n"
        "[project:icon]\n"
        ":::\n"
        "\n"
        "## Campaign Setup\n"
        "To set up the [project:name] campaign, perform the following steps in order.\n"
        "\n"
        "**1\\. Choose investigator(s).**\n"
        "\n"
        "**2\\. Each player assembles his or her investigator deck.**\n"
        "\n"
        "**3\\. Choose difficulty level.**\n"
        "\n"
        "**4\\. Assemble the campaign chaos bag.**\n"
        "\n"
        ":::indent\n"
        "<bullet> **Easy (I want to experience the story):**  \n"
        "+1, +1, 0, 0, 0, \u20131, \u20131, \u20131, \u20132, \u20132, <skull>, <skull>, <cultist>, <auto_fail>, <elder_sign>  \n"
        "<bullet> **Standard (I want a challenge):**  \n"
        "+1, 0, 0, \u20131, \u20131, \u20131, \u20132, \u20132, \u20133, \u20134, <skull>, <skull>, <cultist>, <auto_fail>, <elder_sign>  \n"
        "<bullet> **Hard (I want a true nightmare):**  \n"
        "0, 0, 0, \u20131, \u20131, \u20132, \u20132, \u20133, \u20133, \u20134, \u20135, <skull>, <skull>, <cultist>, <auto_fail>, <elder_sign>  \n"
        "<bullet> **Expert (I want Arkham Horror):**  \n"
        "0, \u20131, \u20131, \u20132, \u20132, \u20133, \u20133, \u20134, \u20134, \u20135, \u20136, \u20138, <skull>, <skull>, <cultist>, <auto_fail>, <elder_sign>\n"
        ":::\n"
        "\n"
        "You're ready to begin at the **Prologue**.\n"
    ),
    'prelude': (
        "# Prelude\n\n"
        ":::story\n*Flavor text.*\n:::\n\n"
    ),
    'interlude': (
        "# Interlude\n\n"
        ":::story\n*Flavor text.*\n:::\n\n"
    ),
    'scenario': None,  # generated by _scenario_markdown()
    'cover': "",
    'blank': "",
}

# Icon tag → AHLCGSymbol glyph character (from renderer.richtext.tags FONT_ICON_TAGS).
# Bracket-style tags must be pre-processed before markdown sees them as links.
_ICON_TAGS: dict[str, str] = {
    '<codex>': '#',
    '<star>': '*',
    '<dash>': '-',
    '<sign_1>': '1',
    '<sign_2>': '2',
    '<sign_3>': '3',
    '<sign_4>': '4',
    '<sign_5>': '5',
    '<question>': '?',
    '<tablet>': 'A',
    '<entry>': 'B',
    '<cultist>': 'C',
    '<blessing>': 'D',
    '<elder_sign>': 'E',
    '<fleur>': 'F',
    '<guardian>': 'G',
    '<frost>': 'H',
    '<seeker>': 'K',
    '<elder_thing>': 'L',
    '<mystic>': 'M',
    '<rogue>': 'R',
    '<skull>': 'S',
    '<auto_fail>': 'T',
    '<curse>': 'U',
    '<survivor>': 'V',
    '<agility>': 'a',
    '<agi>': 'a',
    '[agility]': 'a',
    '<bullet>': 'b',
    '<com>': 'c',
    '<combat>': 'c',
    '[combat]': 'c',
    '<horror>': 'd',
    '<resolution>': 'e',
    '<free>': 'f',
    '[fast]': 'f',
    '<damage>': 'h',
    '<intellect>': 'i',
    '[intellect]': 'i',
    '<int>': 'i',
    '<resource>': 'm',
    '<act>': 'n',
    '<action>': 'n',
    '[action]': 'n',
    '<open>': 'o',
    '<per>': 'p',
    '<per_large>': 'q',
    '<investigator>': 'q',
    '[per_investigator]': 'p',
    '<reaction>': 'r',
    '<unique>': 'u',
    '<willpower>': 'w',
    '<wil>': 'w',
    '[willpower]': 'w',
    '<day>': '<',
    '<night>': '>',
}

_REPLACEMENT_TAGS: dict[str, str] = {
    '<quote>': '\u2018',
    '<dquote>': '\u201c',
    '<quoteend>': '\u2019',
    '<dquoteend>': '\u201d',
    '---': '\u2014',
    '--': '\u2013',
    '[[': '<span class="trait">',
    ']]': '</span>',
}

# Pre-sorted longest-first so shorter aliases don't shadow longer ones.
_ICON_TAGS_SORTED = sorted(_ICON_TAGS.items(), key=lambda kv: len(kv[0]), reverse=True)


def _image_uri(project, path_str: str) -> str:
    """Resolve a guide-stored image path (absolute, or relative to the
    project folder) to a file:// URI. The guide HTML is piped to Prince over
    stdin with no base URL, so a bare filesystem path -- especially a
    relative one, which would otherwise resolve against the app's cwd
    instead of the project folder -- won't reliably load; a file:// URI
    always will."""
    if not path_str:
        return ''
    resolved = project.find_file(path_str)
    if resolved is None and url_images.is_url(path_str):
        return url_images.as_url(path_str)   # not downloaded (yet): Prince can fetch it
    if resolved is None:
        try:
            resolved = Path(path_str).resolve()
        except OSError:
            return path_str
    return resolved.as_uri()


# :::image-free header params -> inline CSS. Restricted to a fixed set of
# positioning properties so the block stays a simple freeform-placement tool
# rather than an arbitrary style-injection point.
_FREE_STYLE_PROPS = {
    'top': 'top',
    'bottom': 'bottom',
    'left': 'left',
    'right': 'right',
    'width': 'width',
    'z-index': 'z-index',
    'zindex': 'z-index',
}


def _parse_free_style(param_str: str | None) -> str:
    """Parse 'top=10mm left=5mm width=50mm z-index=2' header params from an
    :::image-free block into an inline CSS style string."""
    if not param_str:
        return ''
    declarations = []
    for key, value in re.findall(r'([\w-]+)=(\S+)', param_str):
        prop = _FREE_STYLE_PROPS.get(key.lower())
        if prop:
            declarations.append(f'{prop}: {value};')
    return ' '.join(declarations)


_RELATIVE_PATH_RE = re.compile(r'\{(\.\.?/[^{}\n]+)\}')


def _apply_relative_paths(text: str, guide=None) -> str:
    """Replace {./relative/path} / {../relative/path} with a file:// URI
    resolved against the project folder, so hand-written HTML such as
    <img src="{./images/image1.png}"> keeps working when the project folder
    is shared with someone else (whose project lives at a different path)."""
    if guide is None or '{.' not in text:
        return text

    def _replace(m):
        return _image_uri(guide.project, m.group(1))

    return _RELATIVE_PATH_RE.sub(_replace, text)


def _apply_icons(text: str) -> str:
    """Replace icon tags with AHLCGSymbol spans before markdown processing."""
    for tag, char in _ICON_TAGS_SORTED:
        span = f'<span class="icon">{html_module.escape(char)}</span>'
        text = text.replace(tag, span)
    for tag, repl in _REPLACEMENT_TAGS.items():
        text = text.replace(tag, repl)
    return text


def _apply_encounter_refs(text: str, guide=None) -> str:
    """Replace [enc:…] / [encounter:…] tags.

    New format: [enc:id:property] — id-based lookup, icon renders as <img>.
    Legacy format: [enc:Name] — name-based lookup, always renders the icon.
    """
    if guide is None or ('[enc:' not in text and '[encounter:' not in text):
        return text

    def _replace(m):
        args = m.group(1)
        parts = args.split(':', 1)
        try:
            # Shorthand: [enc:SetName] — look up by name, show icon
            if len(parts) == 1:
                name = parts[0].strip()
                for es in guide.project.encounter_sets:
                    if es.name.lower() == name.lower() and es.icon:
                        icon_uri = _image_uri(guide.project, es.icon)
                        return f'<img src="{icon_uri}" class="encounter-icon" title="{html_module.escape(name)}">'
                return m.group(0)

            es_id, rest = parts[0].strip(), parts[1].strip()
            rest_parts = rest.split(':')
            prop = rest_parts[0].strip()
            es = guide.project.get_encounter_set(es_id)
            if es is None:
                return m.group(0)
            if prop == 'icon':
                icon_uri = _image_uri(guide.project, es.icon)
                return f'<img src="{icon_uri}" class="encounter-icon" title="{html_module.escape(es.name)}">'

            if prop == 'location_overview':
                index = 0
                if len(rest_parts) > 1 and rest_parts[1].strip():
                    try:
                        index = int(rest_parts[1].strip())
                    except ValueError:
                        index = 0
                export_folder = files.default_export_folder(guide.project)
                img_path = (export_folder / f'{es_id}_location_overview_{index}.png').resolve()
                return f'<img src="{img_path.as_uri()}" class="location-overview">'

            try:
                value = getattr(es, prop)
                return html_module.escape(str(value))
            except AttributeError:
                value = es.data.get(prop, '')
                return html_module.escape(str(value))
        except Exception:
            return m.group(0)

    return re.sub(r'\[(?:enc|encounter):([^\]]+)\]', _replace, text)


def _generate_toc_html(guide) -> str:
    if guide is None:
        return '<div class="toc"></div>'
    items = [
        f'<a href="#{s.id}"><span class="title">{html_module.escape(s.name)}</span></a>'
        for s in guide.sections
        if s.type not in ('cover', 'blank')
    ]
    return '<div class="toc">\n' + '\n'.join(items) + '\n</div>'


def _collect_block(lines: list, start: int) -> tuple:
    """Return (inner_lines, closing_index), counting depth for nested ::: blocks."""
    depth = 1
    inner = []
    i = start
    while i < len(lines):
        line = lines[i]
        if re.match(r'^:::([\w][\w-]*)$', line.rstrip()):
            depth += 1
            inner.append(line)
        elif line.rstrip() == ':::':
            depth -= 1
            if depth == 0:
                return inner, i
            inner.append(line)
        else:
            inner.append(line)
        i += 1
    return inner, i  # unclosed block — treat rest of input as inner content


def _render_block(block_type: str, inner_html: str) -> str:
    if block_type == 'resolution':
        return (
            '<div class="resolution_box">\n'
            '<img class="glyph top" src="file://{{resolution_glyph_top}}">\n'
            f'<div class="content">\n{inner_html}\n</div>\n'
            '<img class="glyph bottom" src="file://{{resolution_glyph_bottom}}">\n'
            '</div>'
        )
    if block_type == 'standalone':
        return (
            '<div class="standalone_box">\n'
            '<img class="glyph top" src="file://{{text_glyph_top}}">\n'
            f'<div class="content">\n{inner_html}\n</div>\n'
            '<img class="glyph bottom" src="file://{{text_glyph_bottom}}">\n'
            '</div>'
        )
    return f'<div class="{block_type}">\n{inner_html}\n</div>'


def _process_lines(lines: list, guide) -> str:
    """Recursively convert ::: blocks and render remaining text as markdown."""
    result = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r'^:::([\w\-\_]*)\s?(.*)?$', line.rstrip())
        if m:
            block_type = m.group(1)
            inner_lines, end_i = _collect_block(lines, i + 1)

            if block_type == 'toc':
                block_html = _generate_toc_html(guide)

            elif block_type in ('image-top', 'image-bottom', 'image-block', 'image-column', 'image-free'):
                css = block_type.split('-')[1]
                src = '\n'.join(inner_lines).strip()
                src = _image_uri(guide.project, src)
                style_attr = ''
                if block_type == 'image-free':
                    style = _parse_free_style(m.group(2))
                    if style:
                        style_attr = f' style="{html_module.escape(style)}"'
                block_html = f'<image class="{css}" src="{html_module.escape(src)}"{style_attr}>'

            elif block_type in ('image-fade-top', 'image-fade-bottom', 'image-fade-block', 'image-fade-column'):
                css = block_type.split('-')[2]
                src = '\n'.join(inner_lines).strip()
                src = _image_uri(guide.project, src)

                params = m.group(2).split(' ')
                height_param = '100mm'
                width_param = '100%'
                alignment = 'xMidYMid'
                if len(params) == 1:
                    height_param = params[0]
                if len(params) > 1:
                    width_param = params[0]
                    height_param = params[1]
                if len(params) == 3:
                    align = params[2]
                    x, y = 'Mid', 'Mid'
                    if align.startswith('top'):
                        y = 'Min'
                    if align.startswith('center'):
                        y = 'Mid'
                    if align.startswith('bottom'):
                        y = 'Max'
                    if align.endswith('left'):
                        x = 'Min'
                    if align.endswith('center'):
                        x = 'Mid'
                    if align.endswith('right'):
                        x = 'Max'
                    alignment = f'x{x}Y{y}'

                block_html = f"""
<svg class="{css}" width="{width_param}" height="{height_param}">
  <defs>
    <filter id="fade-blur" filterUnits="objectBoundingBox" primitiveUnits="objectBoundingBox">
      <feGaussianBlur stdDeviation="0.03"/>
    </filter>
    <mask id="fade-mask" maskContentUnits="objectBoundingBox">
      <rect x="0.05" y="0.05" width="0.9" height="0.9" rx="0.05" ry="0.05" fill="white" filter="url(#fade-blur)"/>
    </mask>
  </defs>
  <image href="{html_module.escape(src)}" width="100%" height="100%" preserveAspectRatio="{alignment} slice" mask="url(#fade-mask)"/>
</svg>
                """
            else:
                inner_html = _process_lines(inner_lines, guide)
                block_html = _render_block(block_type, inner_html)

            # Blank lines ensure markdown treats the HTML block as block-level.
            result.append('')
            result.append(block_html)
            result.append('')
            i = end_i + 1
        else:
            result.append(line)
            i += 1

    return md_lib.markdown('\n'.join(result), extensions=['extra'])


def _apply_traits(text: str) -> str:
    """Replace [[trait]] with <t>trait</t> before markdown processing."""
    return re.sub(r'\[\[([^\]\n]+)\]\]', r'<span class="trait">\1</span>', text)


def _apply_project_refs(text: str, guide=None) -> str:
    """Replace [project:property] tags. icon renders as <img>, others as escaped text."""
    if guide is None or '[project:' not in text:
        return text

    def _replace(m):
        prop = m.group(1).strip()
        try:
            if prop == 'icon':
                icon_uri = _image_uri(guide.project, guide.project.icon)
                return f'<img src="{icon_uri}" class="project-icon">'
            value = getattr(guide.project, prop, None)
            if value is None:
                value = guide.project.data.get(prop, '')
            return html_module.escape(str(value))
        except Exception:
            return m.group(0)

    return re.sub(r'\[project:([^\]]+)\]', _replace, text)


def _apply_card_refs(text: str, guide=None) -> str:
    if guide is None or '[card:' not in text:
        return text

    def _replace(m):
        parts = m.group(1).split(':')
        card_id = parts[0]
        prop_parts = parts[1:]
        try:
            card = guide.project.get_card(card_id)
            if card is None:
                return m.group(0)
            if len(prop_parts) == 2 and prop_parts[0] in ('front', 'back'):
                value = getattr(card, prop_parts[0]).get(prop_parts[1], '')
            elif prop_parts[0] == 'name':
                value = card.name
            else:
                value = card.front.get(prop_parts[0], '')
            return html_module.escape(str(value))
        except Exception:
            return m.group(0)

    return re.sub(r'\[card:([^\]]+)\]', _replace, text)


def _apply_replacements(text: str, guide) -> str:
    text = text.replace('[pagebreak]', '<div class="pagebreak"></div>')
    return text


def markdown_to_html(md_text: str, guide=None) -> str:
    """Convert guide markdown (with ::: fenced blocks and icon tags) to HTML."""
    text = _apply_encounter_refs(md_text, guide)
    text = _apply_icons(text)
    text = _apply_traits(text)
    text = _apply_project_refs(text, guide)
    text = _apply_card_refs(text, guide)
    text = _apply_relative_paths(text, guide)
    text = _apply_replacements(text, guide)
    return _process_lines(text.splitlines(), guide)


class GuideSection:
    def __init__(self, section_type: str, name: str, markdown_content: str = '',
                 section_id=None, encounter_set_id=None):
        self.type = section_type
        self.name = name
        self.markdown = markdown_content
        self.id = section_id or uuid.uuid4().hex[:8]
        self.encounter_set_id = encounter_set_id

    @classmethod
    def new(cls, section_type: str, name: str, encounter_set_id: str | None = None) -> 'GuideSection':
        if section_type == 'scenario':
            content = _scenario_markdown(encounter_set_id)
        else:
            content = _DEFAULT_MARKDOWN.get(section_type,  f'# {name}\n\n')
        return cls(section_type, name, content, encounter_set_id=encounter_set_id)

    def change_type(self, section_type: str, encounter_set_id: str | None = None):
        """Turn this section into another type, keeping its text. Only scenarios
        link an encounter set; relinking a scenario to another set rewrites the
        markdown's references to the old set so they follow."""
        old_es_id = self.encounter_set_id
        self.type = section_type
        if section_type != 'scenario':
            self.encounter_set_id = None
            return
        self.encounter_set_id = encounter_set_id
        if old_es_id and encounter_set_id and old_es_id != encounter_set_id:
            self.markdown = re.sub(
                r'\[(enc|encounter):' + re.escape(old_es_id) + r'(?=[:\]])',
                lambda m: f'[{m.group(1)}:{encounter_set_id}',
                self.markdown,
            )

    def to_dict(self, with_id=True) -> dict:
        d = {'id': self.id} if with_id else {}
        d.update({'type': self.type, 'name': self.name, 'markdown': self.markdown})
        if self.encounter_set_id:
            d['encounter_set_id'] = self.encounter_set_id
        return d

    @classmethod
    def from_dict(cls, data: dict) -> 'GuideSection':
        return cls(
            data.get('type', 'blank'),
            data.get('name', ''),
            data.get('markdown', ''),
            data.get('id'),
            data.get('encounter_set_id'),
        )

    def to_html(self, guide=None) -> str:
        css_class = _SECTION_CSS.get(self.type, 'chapter')
        attrs = f'id="{self.id}" data-shoggoth-id="{self.id}"'
        if self.encounter_set_id:
            attrs += f' data-shoggoth-encounter="{self.encounter_set_id}"'
        inner = markdown_to_html(self.markdown, guide)
        return f'<div class="{css_class}" {attrs}>\n{inner}\n</div>'


class Guide:
    def __init__(self, data: dict, project):
        self.project = project
        self.id = data['id']
        self.data = data
        if 'sections' not in self.data:
            self.data['sections'] = []

    def _set(self, key, value):
        if self.data.get(key) != value:
            self.data[key] = value
            self.dirty = True

    @property
    def dirty(self):
        return self.project.is_dirty(self.id)

    @dirty.setter
    def dirty(self, value):
        # Also stamps the guide, which is how cloud sync knows it changed
        self.project.set_dirty(self.id, value)

    @property
    def name(self) -> str:
        return self.data.get('name', 'Unnamed Guide')

    @name.setter
    def name(self, value: str):
        self._set('name', value)

    @property
    def front_page(self) -> str:
        return self.data.get('front_page', '')

    @front_page.setter
    def front_page(self, value: str):
        self._set('front_page', value)

    @property
    def format(self) -> str:
        value = self.data.get('format', 'a4')
        return value if value in GUIDE_FORMATS else 'a4'

    @format.setter
    def format(self, value: str):
        self._set('format', value)

    @property
    def chapter(self) -> str:
        value = self.data.get('chapter', 'ch1')
        return value if value in CHAPTER_TYPES else 'ch1'

    @chapter.setter
    def chapter(self, value: str):
        self._set('chapter', value)

    @property
    def is_in_file(self) -> bool:
        """Whether the guide is stored in its own file (see shoggoth.guide_file)."""
        return bool(self.data.get('file'))

    @property
    def sections(self) -> list:
        # A section without a stored id (all of them, in a guide file) is
        # identified by its position
        return [GuideSection.from_dict({'id': f's{index + 1}', **s})
                for index, s in enumerate(self.data.get('sections', []))]

    def save_sections(self, sections: list):
        if self.is_in_file:
            # Not stored: renumbered here so callers holding these sections
            # (e.g. to open the one just added) see the ids they'll have
            for index, section in enumerate(sections):
                section.id = f's{index + 1}'
        stored = [s.to_dict(with_id=not self.is_in_file) for s in sections]
        if stored == self.data.get('sections'):
            return
        self.data['sections'] = stored
        self.dirty = True
        self.project.save_all()

    @property
    def target_path(self) -> Path:
        return self.project.folder / 'guide.pdf'

    def html_format(self, html: str, manifest: 'dict | None' = None) -> str:
        if manifest is None:
            manifest = _load_chapter_manifest(self.chapter, self.project.language or 'en')

        frontpage_uri = _image_uri(self.project, self.front_page) if self.front_page else None
        if not frontpage_uri:
            frontpage_uri = _manifest_asset_uri(manifest.get('frontpage'))
        if frontpage_uri:
            html = html.replace("file://{{frontpage}}", frontpage_uri)

        # the template is written for A4; other paper sizes override @page
        # and use their own background art when the asset pack provides it
        if self.format != 'a4':
            size = GUIDE_FORMATS[self.format]
            html = html.replace(
                '</head>',
                f'<style>@page {{ size: {size}; }}</style>\n</head>',
                1,
            )
        empty_art = files.asset_dir / manifest.get('a4_empty', 'guide/guide_a4_empty.webp')
        title_art = files.asset_dir / manifest.get('a4_title', 'guide/guide_a4_title.webp')
        if self.format == 'letter':
            letter_empty = files.guide_dir / 'guide_letter_empty.png'
            letter_title = files.guide_dir / 'guide_letter_title.png'
            if letter_empty.exists():
                empty_art = letter_empty
            if letter_title.exists():
                title_art = letter_title
        html = html.replace("file://{{a4_empty}}", empty_art.as_uri())
        html = html.replace("file://{{a4_title}}", title_art.as_uri())

        # remaining chapter-manifest placeholders (fonts, glyphs, and any
        # chapter-specific extras, e.g. ch2's "fette" font) -- fully
        # data-driven, so a new chapter type never needs a code change here.
        for key, rel_path in manifest.items():
            if key in _RESERVED_MANIFEST_KEYS or key.startswith('_') or not rel_path:
                continue
            html = html.replace(f"file://{{{{{key}}}}}", (files.asset_dir / rel_path).as_uri())

        html = html.replace("{{project.name}}", self.project.name)
        try:
            html = html.replace("file:///{{project.icon}}", (self.project.find_file(self.project.icon) or self.project.folder / self.project.icon).resolve().as_uri())
        except Exception:
            pass
        return html

    def to_html(self) -> str:
        """Generate complete guide HTML from template + section content."""
        manifest = _load_chapter_manifest(self.chapter, self.project.language or 'en')
        template_path = files.asset_dir / manifest.get('template', 'guide/guide_template.html')
        with open(template_path, 'r', encoding='utf-8') as f:
            template = f.read()
        sections_html = '\n'.join(s.to_html(self) for s in self.sections)
        html = re.sub(
            r'(<body[^>]*>).*?(</body>)',
            lambda m: m.group(1) + '\n' + sections_html + '\n' + m.group(2),
            template,
            flags=re.DOTALL,
        )
        return self.html_format(html, manifest)

    def get_page(self, page: int, html: str = '') -> Image.Image:
        prince_cmd, prince_cwd = _resolve_prince()
        if not prince_cmd:
            raise RuntimeError("Prince is not installed")
        if not html:
            html = self.to_html()
        kwargs = {'input': html.encode(), 'stdout': subprocess.PIPE, 'stderr': subprocess.DEVNULL}
        try:
            if sys.platform == 'win32':
                kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
            p = subprocess.run(
                [prince_cmd, '-', '--raster-output=-', '--raster-format=jpg', f'--raster-pages={page}'],
                cwd=prince_cwd,
                **kwargs,
            )
            if p.returncode != 0 or not p.stdout:
                return None
            buffer = BytesIO(p.stdout)
            buffer.seek(0)
            return Image.open(buffer)
        except Exception as e:
            print('subprocess failed:')
            print(e)
            return None

    def render_to_file(self, html: str = '', output_path: 'Path | None' = None):
        prince_cmd, prince_cwd = _resolve_prince()
        if not prince_cmd:
            raise RuntimeError("Prince is not installed")
        if not html:
            html = self.to_html()
        if output_path is None:
            output_path = self.target_path
        kwargs = {'input': html.encode(), 'stderr': subprocess.DEVNULL}
        if sys.platform == 'win32':
            kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
        subprocess.run(
            [prince_cmd, '-', '-o', str(output_path)],
            cwd=prince_cwd,
            **kwargs,
        )


# ── Page map (which page each section starts on) ─────────────────────────────

# Injected into preview HTML only. Prince's box tracking reports the page each
# section's first box landed on once layout is complete; the result goes to
# the log (stderr with --structured-log) so stdout stays the raster image.
_PAGE_MAP_MARKER = 'SHOGGOTH_PAGES '
_PAGE_MAP_SCRIPT = """<script>
Prince.trackBoxes = true;
Prince.addEventListener("complete", function () {
  var out = {pages: (typeof PDF !== "undefined" && PDF.pages) ? PDF.pages.length : null, sections: {}};
  var els = document.querySelectorAll("[data-shoggoth-id]");
  for (var i = 0; i < els.length; i++) {
    var boxes = els[i].getPrinceBoxes();
    if (boxes.length) out.sections[els[i].getAttribute("data-shoggoth-id")] = boxes[0].pageNum;
  }
  console.log("%s" + JSON.stringify(out));
}, false);
</script>""" % _PAGE_MAP_MARKER

# Prince flags needed for the page map script to run and report.
PAGE_MAP_PRINCE_ARGS = ['--javascript', '--structured-log=normal']


def with_page_map_script(html: str) -> str:
    """Return html with the page map script added at the end of <body>."""
    head, sep, tail = html.rpartition('</body>')
    if not sep:
        return html + _PAGE_MAP_SCRIPT
    return head + _PAGE_MAP_SCRIPT + sep + tail


def parse_page_map(log: str) -> 'tuple[int | None, dict[str, int]] | None':
    """Parse Prince's structured log for the page map script's output.

    Returns (page_count, {section_id: start_page}), or None if the script
    reported nothing (old Prince, JavaScript failure)."""
    for line in log.splitlines():
        _, sep, payload = line.partition(_PAGE_MAP_MARKER)
        if not sep:
            continue
        try:
            data = json.loads(payload)
        except ValueError:
            return None
        pages = data.get('pages')
        sections = {str(k): int(v) for k, v in (data.get('sections') or {}).items()}
        return (int(pages) if pages else None), sections
    return None
