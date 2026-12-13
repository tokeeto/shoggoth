import json
import shoggoth
from shoggoth import files
from shoggoth.export_helpers import build_gm_notes_string
from copy import deepcopy
from pathlib import Path
import re
from shoggoth import renderer
from shoggoth import tts_sync

# TTS requires the untrimmed canvas at an exact multiple of 750x1050, never
# with bleed (trim=None skips the FFG/MTG trim crop entirely -- see
# renderer.TRIM_SIZES). Do NOT reuse the 'mtg' trim here: it crops to
# 1500x2079 at full scale, which is not a valid TTS card image size.
TTS_IMAGE_SIZE = {'width': 1500, 'height': 2100, 'bleed': 72, 'trim': None}
TTS_IMAGE_FORMAT = 'webp'
TTS_IMAGE_QUALITY = 80

wrapper_template = {
    "SaveName": "",
    "Date": "",
    "VersionNumber": "",
    "GameMode": "",
    "GameType": "",
    "GameComplexity": "",
    "Tags": [],
    "Gravity": 0.5,
    "PlayArea": 0.5,
    "Table": "",
    "Sky": "",
    "Note": "",
    "TabStates": {},
    "LuaScript": "",
    "LuaScriptState": "",
    "XmlUI": "",
    "ObjectStates": [{
        "Name": "Bag",
        "Nickname": "Shoggoth bag",
        "Transform": {
            "posX": 0.0,
            "posY": 0.0,
            "posZ": 0.0,
            "rotX": 0.0,
            "rotY": 270.0,
            "rotZ": 0.0,
            "scaleX": 1.0,
            "scaleY": 1.0,
            "scaleZ": 1.0
        },
        "Locked": False,
        "Grid": True,
        "Snap": True,
        "IgnoreFoW": False,
        "MeasureMovement": False,
        "DragSelectable": True,
        "Autoraise": True,
        "Sticky": True,
        "Tooltip": True,
        "GridProjection": False,
        "Hands": True,
        "DeckIDs": [],
        "ContainedObjects": []
    }],
}

encounter_template = {
    "Name": "Bag",
    "Nickname": "",
    "Transform": {
        "posX": 0.0,
        "posY": 0.0,
        "posZ": 0.0,
        "rotX": 0.0,
        "rotY": 270.0,
        "rotZ": 0.0,
        "scaleX": 1.0,
        "scaleY": 1.0,
        "scaleZ": 1.0
    },
    "Locked": False,
    "Grid": True,
    "Snap": True,
    "IgnoreFoW": False,
    "MeasureMovement": False,
    "DragSelectable": True,
    "Autoraise": True,
    "Sticky": True,
    "Tooltip": True,
    "GridProjection": False,
    "Hands": True,
    "ContainedObjects": [],
}

inner_card_template = {
    "BackIsHidden": True,
    "BackURL": "https://steamusercontent-a.akamaihd.net/ugc/2342503777940352139/A2D42E7E5C43D045D72CE5CFC907E4F886C8C690/",
    "FaceURL": "",
    "NumHeight": 1,
    "NumWidth": 1,
    "Type": 0,
    "UniqueBack": True
}

card_template = {
    "CardID": 100,
    "CustomDeck": {},
    "Description": "",
    "GMNotes": "",
    "Name": "Card",
    "Nickname": "A card",
    "Tags": ["Asset", "PlayerCard"],
    "Transform": {
        "posX": 0,
        "posY": 0,
        "posZ": 0,
        "rotX": 0,
        "rotY": 270,
        "rotZ": 0,
        "scaleX": 1,
        "scaleY": 1,
        "scaleZ": 1
    }
}

# SCED's box models (see tts_covers for their textures): a campaign box for
# the project and a scenario pack box per encounter set, both bags.
BOX_MESH_URL = "https://steamusercontent-a.akamaihd.net/ugc/62583916778515295/AFB8F257CE1E4973F4C06160A2E156C147AEE1E3/"
PACK_MESH_URL = "https://steamusercontent-a.akamaihd.net/ugc/62583916778515333/9F0BE0C211BE3BD1725B4B855F5D3C9C0D020394/"
COVER_FORMAT = 'jpg'
COVER_QUALITY = 90


def _cover_bag(bag, mesh_url, diffuse_url, scale):
    """Turn a plain Bag into a box-shaped one wearing the cover texture."""
    bag['Name'] = 'Custom_Model_Bag'
    bag['ColorDiffuse'] = {'r': 1, 'g': 1, 'b': 1}
    bag['CustomMesh'] = {
        'MeshURL': mesh_url,
        'DiffuseURL': diffuse_url,
        'NormalURL': '',
        'ColliderURL': '',
        'Convex': True,
        'MaterialIndex': 3,
        'TypeIndex': 6,
        'CastShadows': True,
        'CustomShader': {
            'SpecularColor': {'r': 1, 'g': 1, 'b': 1},
            'SpecularIntensity': 0,
            'SpecularSharpness': 2,
            'FresnelStrength': 0,
        },
    }
    bag['Transform'].update(zip(('scaleX', 'scaleY', 'scaleZ'), scale))
    bag['Hands'] = False


def export_covers(project, renderer, folder):
    """Render the box cover and every encounter set's pack cover into
    `folder`. Returns {'box': path, 'packs': {encounter set id: path}}."""
    from shoggoth import tts_covers
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    def save(image, name):
        path = folder / f'{name}.{COVER_FORMAT}'
        image.save(path, quality=COVER_QUALITY)
        return str(path)

    return {
        'box': save(tts_covers.render_box_cover(project, renderer), 'box_cover'),
        'packs': {
            es.id: save(tts_covers.render_pack_cover(es, renderer), f'pack_cover_{es.id}')
            for es in project.encounter_sets
        },
    }


def cover_paths(covers):
    """Every image file in an export_covers result."""
    if not covers:
        return []
    return [covers['box'], *covers['packs'].values()]


def _apply_box(wrapper, project, covers):
    if not covers:
        return
    bag = wrapper['ObjectStates'][0]
    bag['Nickname'] = project.name
    _cover_bag(bag, BOX_MESH_URL, f"file:///{covers['box']}", (1, 0.14, 1))


def _apply_pack(bag, encounter, covers):
    path = (covers or {}).get('packs', {}).get(encounter.id)
    if path:
        _cover_bag(bag, PACK_MESH_URL, f'file:///{path}', (2.21, 0.46, 2.42))


DEFAULT_IMAGES = {
    'player': 'https://steamusercontent-a.akamaihd.net/ugc/2342503777940352139/A2D42E7E5C43D045D72CE5CFC907E4F886C8C690/',
    'encounter': 'https://steamusercontent-a.akamaihd.net/ugc/2342503777940351785/F64D8EFB75A9E15446D24343DA0A6EEF5B3E43DB/',
    'upgradesheet': 'https://steamusercontent-a.akamaihd.net/ugc/1814412497119682452/BD224FCE1980DBA38E5A687FABFD146AA1A30D0E/',
}

TYPE_TAG_MAP = {
    'location': 'Location',
    'asset': 'Asset',
    'act': 'Act',
    'agenda': 'Agenda',
    'chaos': 'ScenarioReference',
    'player': 'PlayerCard',
    'encounter': 'ScenarioCard',
    'investigator': 'Investigator',
    'mini_investigator': 'Minicard',
}


def remove_formatting_tags(text: str) -> str:
    return re.sub(r"</?[^>]+>", "", text)


def card_to_tts(card, id, image_folder):
    data = deepcopy(card_template)
    data['CustomDeck'][id] = deepcopy(inner_card_template)
    data['Tags'] = []

    front_type = card.front.get('type', '').lower()
    back_type = card.back.get('type', '').lower()

    expected_front, expected_back = renderer.CardRenderer.expected_export_paths(card, image_folder, separate_versions=False, include_backs=True, format='webp')

    # Set the front / back image
    data['CustomDeck'][id]['FaceURL'] = DEFAULT_IMAGES.get(front_type, f'file:///{expected_front}')
    data['CustomDeck'][id]['BackURL'] = DEFAULT_IMAGES.get(back_type, f'file:///{expected_back}')

    # Add tags based on type
    for card_type in card.card_types + [card.back.card_type]:
        tag = TYPE_TAG_MAP.get(card_type)
        if tag and tag not in data['Tags']:
            data['Tags'].append(tag)

    # Handle rotated cards and cards with different orientation
    if card.front.get('orientation', 'vertical') == 'horizontal':
        data['Tags'].append('Sideways')
    if card.front.get('orientation', 'vertical') != card.back.get('orientation', 'vertical'):
        data['Tags'].append('DynamicAltView')

    # Handle horizontal cards (since they get scaled differently by TTS)
    if card.card_type in ['act', 'agenda', 'investigator']:
        data['Transform']['scaleX'] *= 0.8214 / 1.15
        data['Transform']['scaleZ'] *= 0.8214 / 1.15

    # Handle investigators (since they are larger in TTS for clarity)
    if card.card_type == 'investigator':
        data['Transform']['scaleX'] *= 1.15
        data['Transform']['scaleZ'] *= 1.15
    elif card.card_type == 'mini_investigator':
        data['Transform']['scaleX'] *= 0.6
        data['Transform']['scaleZ'] *= 0.6

    subtitle = card.get('subtitle')
    if subtitle is not None:
        data['Description'] = subtitle

    # Handle double-sided locations (enable hiding if different back name)
    if card.front.card_type == 'location' and card.back.card_type == 'location' and card.front.get('name') != card.back.get('name'):
        data['HideWhenFaceDown'] = True

    # Handle cards with regular backs
    if back_type in DEFAULT_IMAGES:
        data['HideWhenFaceDown'] = True

    data['Nickname'] = remove_formatting_tags(card.name)
    data['CardID'] = id * 100
    data['GMNotes'] = build_gm_notes_string(card)
    return data


def _resolve_included_sets(project, encounter):
    """encounter.data['meta']['tts']['included_sets'] stores other encounter
    sets' *ids* (see ui/encounter_editor.py's "required sets" field), not
    EncounterSet objects -- resolve them, dropping any that no longer exist."""
    ids = encounter.data.get('meta', {}).get('tts', {}).get('included_sets', [])
    resolved = [project.get_encounter_set(i) for i in ids]
    return [es for es in resolved if es is not None]


def export_all(project, image_folder, sync=True, covers=None):
    wrapper = deepcopy(wrapper_template)
    _apply_box(wrapper, project, covers)
    image_id = 0
    for encounter in project.encounter_sets:
        encounter_wrapper = deepcopy(encounter_template)
        wrapper['ObjectStates'][0]['ContainedObjects'].append(encounter_wrapper)
        encounter_wrapper['DeckIDs'] = []
        encounter_wrapper['Nickname'] = encounter.name
        _apply_pack(encounter_wrapper, encounter, covers)

        other_sets = _resolve_included_sets(project, encounter)
        for enc_set in [encounter] + other_sets:
            for card in enc_set.cards:
                image_id += 1
                for _ in range(card.amount):
                    encounter_wrapper['ContainedObjects'].append(card_to_tts(card, image_id, image_folder))
                    encounter_wrapper['DeckIDs'].append(image_id)

    for card in project.player_cards:
        image_id += 1
        for _ in range(card.amount):
            wrapper['ObjectStates'][0]['ContainedObjects'].append(card_to_tts(card, image_id, image_folder))

    return_status = 0
    if files.tts_dir:
        return_status = 1
        output_path = files.tts_dir / f"{shoggoth.app.current_project.name} combined.json"
    else:
        output_path = Path(shoggoth.app.current_project.file_path).parent / f"{shoggoth.app.current_project.name} combined.json"

    with open(output_path, 'w', encoding='utf-8') as file:
        json.dump(wrapper, file, indent=2)

    if sync:
        tts_sync.push_to_tts(wrapper)
    return return_status, output_path


def export_card(card, image_folder, sync=True):
    wrapper = deepcopy(wrapper_template)
    data = card_to_tts(card, 8000, image_folder)
    wrapper['ObjectStates'].append(data)

    if files.tts_dir:
        output_path = files.tts_dir / f"{card.name}.json"
    else:
        output_path = Path(shoggoth.app.current_project.file_path).parent / f"{card.name}.json"

    with open(output_path, 'w', encoding='utf-8') as file:
        json.dump(wrapper, file, indent=2)
    if sync:
        tts_sync.push_to_tts(wrapper)


def export_campaign(project, image_folder, sync=True, covers=None):
    wrapper = deepcopy(wrapper_template)
    _apply_box(wrapper, project, covers)
    image_id = 0
    for encounter in project.encounter_sets:
        encounter_wrapper = deepcopy(encounter_template)
        wrapper['ObjectStates'][0]['ContainedObjects'].append(encounter_wrapper)
        encounter_wrapper['DeckIDs'] = []
        encounter_wrapper['Nickname'] = encounter.name
        _apply_pack(encounter_wrapper, encounter, covers)

        other_sets = _resolve_included_sets(project, encounter)
        for enc_set in [encounter] + other_sets:
            for card in enc_set.cards:
                image_id += 1
                for _ in range(card.amount):
                    encounter_wrapper['ContainedObjects'].append(card_to_tts(card, image_id, image_folder))
                    encounter_wrapper['DeckIDs'].append(image_id)

    return_status = 0
    if files.tts_dir:
        return_status = 1
        output_path = files.tts_dir / f"{shoggoth.app.current_project.name} campaign.json"
    else:
        output_path = Path(shoggoth.app.current_project.file_path).parent / f"{shoggoth.app.current_project.name} campaign.json"

    with open(output_path, 'w', encoding='utf-8') as file:
        json.dump(wrapper, file, indent=2)

    if sync:
        tts_sync.push_to_tts(wrapper)
    return return_status, output_path


def export_player_cards(cards, image_folder, sync=True, project=None, covers=None):
    wrapper = deepcopy(wrapper_template)
    if project is not None:
        _apply_box(wrapper, project, covers)
    image_id = 0
    for card in cards:
        image_id += 1
        for _ in range(card.amount):
            wrapper['ObjectStates'][0]['ContainedObjects'].append(card_to_tts(card, image_id, image_folder))

    return_status = 0
    if files.tts_dir:
        return_status = 1
        output_path = files.tts_dir / f"{shoggoth.app.current_project.name} player cards.json"
    else:
        output_path = Path(shoggoth.app.current_project.file_path).parent / f"{shoggoth.app.current_project.name} player cards.json"

    with open(output_path, 'w', encoding='utf-8') as file:
        json.dump(wrapper, file, indent=2)

    if sync:
        tts_sync.push_to_tts(wrapper)
    return return_status, output_path


def update_file(cards, image_folder, file_path_str, export_images):
    """Update the cards found in an existing TTS file. Cards it doesn't contain are
    written to a separate "unused cards" file. Returns (status, path of that file,
    or None when every card was found)."""
    return_status = 0
    unused_path = None

    # ------------------------------------------------------------
    # Generate lookup map of cards
    # ------------------------------------------------------------

    id_to_card = {}
    id_to_amount = {}

    image_id = 0
    for card in cards:
        image_id += 1

        # special handling for ID since the TTS mod uses that to match mini-card and investigator
        card_id = card.id
        if card.card_type == 'mini_investigator':
            card_id = card.get('investigator_id', '00000') + '-m'

        id_to_card[card_id] = card_to_tts(card, image_id, image_folder)
        id_to_amount[card_id] = card.amount

    # ------------------------------------------------------------
    # Load existing file
    # ------------------------------------------------------------

    file_path = Path(file_path_str)
    with open(file_path, "r", encoding="utf-8") as f:
        file_data = json.load(f)

    # ------------------------------------------------------------
    # Tracking
    # ------------------------------------------------------------

    stats = {
        "objects_with_id": 0,
        "updated": 0,
        "not_found": 0,
        "invalid_gmnotes": 0,
    }

    # IDs from id_to_card that were actually found and updated
    used_ids = set()

    # ------------------------------------------------------------
    # Recursively update objects
    # ------------------------------------------------------------

    fields_to_preserve = ["GUID", "Transform", "LuaScript", "LuaScriptState"]

    # Keep existing image info if images weren't part of this export
    if not export_images:
        fields_to_preserve.append("CardID")
        fields_to_preserve.append("CustomDeck")

    def update_object(obj):
        """
        Recursively search a TTS object tree and replace cards
        whose metadata ID exists in id_to_card.

        Returns the updated object.
        """

        if not isinstance(obj, dict):
            return obj

        # --------------------------------------------------------
        # Check whether this object has a matching ID
        # --------------------------------------------------------

        gmnotes = obj.get("GMNotes")

        if gmnotes:
            try:
                metadata = json.loads(gmnotes)
            except (json.JSONDecodeError, TypeError):
                metadata = None
                stats["invalid_gmnotes"] += 1

            if isinstance(metadata, dict):
                card_id = metadata.get("id")

                if card_id is not None:
                    stats["objects_with_id"] += 1

                    if card_id in id_to_card:
                        # Mark this card as used
                        used_ids.add(card_id)

                        # Replace with newly generated card
                        new_obj = deepcopy(id_to_card[card_id])

                        # Preserve some data
                        for field in fields_to_preserve:
                            if field in obj:
                                new_obj[field] = obj[field]

                        stats["updated"] += 1

                        return new_obj

                    stats["not_found"] += 1

        # --------------------------------------------------------
        # Recursively process ObjectStates
        # --------------------------------------------------------

        object_states = obj.get("ObjectStates")

        if isinstance(object_states, list):
            obj["ObjectStates"] = [
                update_object(child)
                for child in object_states
            ]

        # --------------------------------------------------------
        # Recursively process contained objects
        # --------------------------------------------------------

        contained_objects = obj.get("ContainedObjects")

        if isinstance(contained_objects, list):
            obj["ContainedObjects"] = [
                update_object(child)
                for child in contained_objects
            ]

        # --------------------------------------------------------
        # Recursively process states
        # --------------------------------------------------------

        state_objects = obj.get("States")

        if isinstance(state_objects, dict):
            obj["States"] = {
                state_key: update_object(state_object)
                for state_key, state_object in state_objects.items()
            }

        # --------------------------------------------------------
        # Rebuild deck data
        # --------------------------------------------------------

        # Only rebuild decks if images were part of this export
        if obj.get("Name") == "Deck" and export_images:
            rebuild_deck_data(obj)

        return obj

    # ------------------------------------------------------------
    # Start recursive traversal
    # ------------------------------------------------------------

    file_data = update_object(file_data)

    # ------------------------------------------------------------
    # Save updated file
    # ------------------------------------------------------------

    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(file_data, f, indent=2, ensure_ascii=False)
        f.write("\n")

    # ------------------------------------------------------------
    # Export unused cards
    # ------------------------------------------------------------

    unused_ids = [
        card_id
        for card_id in id_to_card
        if card_id not in used_ids
    ]

    if len(unused_ids) > 0:
        wrapper = deepcopy(wrapper_template)
        for unused_id in unused_ids:
            amount = id_to_amount[unused_id]
            card = id_to_card[unused_id]

            for _ in range(amount):
                wrapper['ObjectStates'][0]['ContainedObjects'].append(card)

        if files.tts_dir:
            unused_path = files.tts_dir / f"{shoggoth.app.current_project.name} unused cards.json"
        else:
            unused_path = Path(shoggoth.app.current_project.file_path).parent / f"{shoggoth.app.current_project.name} unused cards.json"

        with open(unused_path, 'w', encoding='utf-8') as file:
            json.dump(wrapper, file, indent=2)

    # ------------------------------------------------------------
    # Report results
    # ------------------------------------------------------------

    print(f"Objects with ID:  {stats['objects_with_id']}")
    print(f"Objects updated:  {stats['updated']}")
    print(f"IDs not found:    {stats['not_found']}")
    print(f"Invalid GMNotes:  {stats['invalid_gmnotes']}")
    print(f"Unused cards:     {len(unused_ids)}")
    print(f"Unused file:      {unused_path or 'none'}")

    return return_status, unused_path


def rebuild_deck_data(deck):
    """Rebuild the CustomDeck and CardID data of a TTS deck."""

    urls_to_canon_id = {}
    custom_deck_registry = {}
    deck_ids = []
    
    contained_objects = deck.get("ContainedObjects", [])

    if not isinstance(contained_objects, list):
        return deck

    for card in contained_objects:
        if not isinstance(card, dict):
            continue

        card_custom_deck = card.get("CustomDeck", {})
        if not isinstance(card_custom_deck, dict) or not card_custom_deck:
            if "CardID" in card:
                deck_ids.append(card.get("CardID"))

            continue

        # A card should have exactly one CustomDeck entry
        orig_id = next(iter(card_custom_deck))
        info = card_custom_deck[orig_id]
        fingerprint = (
            info.get("FaceURL"),
            info.get("BackURL"),
        )

        # --------------------------------------------------------
        # Determine canonical deck ID
        # --------------------------------------------------------

        if fingerprint not in urls_to_canon_id:
            if orig_id in custom_deck_registry:
                # Same ID, but different artwork -> collision
                existing_ids = [
                    int(k) for k in custom_deck_registry
                    if str(k).isdigit()
                ]

                new_id = str(max(existing_ids) + 1) if existing_ids else orig_id
                canon_id = new_id
            else:
                canon_id = orig_id

            urls_to_canon_id[fingerprint] = canon_id
            custom_deck_registry[canon_id] = info
        else:
            canon_id = urls_to_canon_id[fingerprint]

        # --------------------------------------------------------
        # Update the card's CardID
        # --------------------------------------------------------

        old_card_id = str(card.get("CardID", 100))
        new_card_id = int(f"{canon_id}{old_card_id[-2:]}")
        card["CardID"] = new_card_id

        # Track CardID in the same order as ContainedObjects
        deck_ids.append(new_card_id)

        # --------------------------------------------------------
        # Make the card's CustomDeck canonical as well
        # --------------------------------------------------------

        card["CustomDeck"] = { canon_id: custom_deck_registry[canon_id] }

    # ------------------------------------------------------------
    # Update deck-level data
    # ------------------------------------------------------------
    
    deck["DeckIDs"] = deck_ids
    deck["CustomDeck"] = {
        key: custom_deck_registry[key]
        for key in sorted(custom_deck_registry, key=int)
    }

    return deck