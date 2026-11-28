import logging
import argparse
import multiprocessing
from dotenv import load_dotenv
import os, sys

# Load environment variables from .env
# In frozen (PyInstaller) builds, look next to the executable; otherwise use cwd default
if getattr(sys, 'frozen', False):
    dotenv_path = os.path.join(os.path.dirname(sys.executable), ".env")
    load_dotenv(dotenv_path=dotenv_path)
else:
    load_dotenv()


from shoggoth import files
from shoggoth.files import asset_dir, root_dir
from shoggoth import updater
from os import makedirs

logger = logging.getLogger('shoggoth')
log_file = root_dir / 'session.log'
if not log_file.exists():
    makedirs(root_dir, exist_ok=True)
logging.basicConfig(filename=log_file, level=logging.INFO)


def _cli_size(args):
    """ The render size --size/--trim ask for (see image_sizes). """
    from shoggoth import image_sizes
    value = str(args.size).strip().lower()
    if value in image_sizes.PRESETS:
        spec = image_sizes.preset_spec(value)
    elif value.isdigit() and int(value) < len(image_sizes.LEGACY_SIZES):
        spec = image_sizes.from_legacy_index(int(value))
    elif value.isdigit():
        spec = {'width_px': int(value), 'trim': args.trim}
    else:
        raise SystemExit(f'unknown --size {args.size!r}')
    spec = image_sizes.normalize(spec)
    if args.bleed and not image_sizes.has_bleed(spec):
        # -b with a size that has none: the bleed that goes with the cut
        spec['bleed_preset'] = image_sizes.default_bleed_preset(spec['trim'])
    return image_sizes.render_size(spec)


def run():
    # Required for multiprocessing to work with frozen executables (PyInstaller on Windows)
    multiprocessing.freeze_support()

    # Remove any leftover *_old.exe from a previous Windows in-place update
    updater.cleanup_old_binary()

    parser = argparse.ArgumentParser(description='Shoggoth Card Creator')
    parser.add_argument('-r', '--render', metavar='FILE', help='Render a specific file directly')
    parser.add_argument('-d', '--display', metavar='FILE', help='Display mode: watch FILE and show the last-edited card in the terminal (kitty graphics protocol, or chafa fallback)')
    parser.add_argument('-id', '--card_id', metavar='STRING', help='Only render the card with the given ID.')
    parser.add_argument('-o', '--out', metavar='FOLDER', help='Overwrite the default output folder for --render option.')
    parser.add_argument('-b', '--bleed', metavar='BOOL', help='--render mode option. If set, render will output with bleed.')
    parser.add_argument('-f', '--format', metavar='STRING', help='--render mode option. Should be one of jpeg, png or webp. Other formats might be supported, as per PIL documentation.', default='jpeg')
    parser.add_argument('-s', '--size', metavar='SIZE', default='0',
                        help='--render mode option: a preset (print_ffg, print_mpc, proof, tts, mini, photoshop), '
                             'a width in pixels of the cut card, or one of the old sizes 0-5 '
                             '(0, 1, 2: FFG full, half, quarter resolution; 3, 4, 5: the same in MTG size).')
    parser.add_argument('--trim', metavar='CUT', default='ffg',
                        help='--render mode option, with a width as --size: ffg, mtg or full (the uncut canvas).')
    parser.add_argument('-re', '--refresh', metavar='FLAG', help='Re-downloads the asset files. Use in case of corrupt asset folder, or in case of new version.')
    parser.add_argument('--test', help='Runs the test case, and exports the text project.', action='store_true')
    parser.add_argument('project', nargs='?', metavar='FILE', help='Project to open. If its folder has a frozen "shoggoth" folder, the assets in there are used.')
    args = parser.parse_args()

    # ensure directories exist
    root_dir.mkdir(parents=True, exist_ok=True)

    # --refresh clears the local state file so the next asset check triggers
    # a full re-download regardless of path.
    if args.refresh and not files.assets_unmanaged:
        (asset_dir / updater.ASSETS_STATE_FILE).unlink(missing_ok=True)

    # For CLI render/test paths, ensure assets are available before proceeding.
    # The UI path handles its own asset download with a proper progress dialog.
    if args.render or args.test:
        updater.ensure_assets_current()

    # display mode: watch a project file and show the last-edited card in the terminal.
    # Only hits the network for assets when none are present, to keep startup fast.
    if args.display:
        if not updater.assets_available():
            updater.ensure_assets_current()
        from shoggoth.display_mode import run_display_mode
        sys.exit(run_display_mode(args.display, card_id=args.card_id))

    # flag for using shoggoth as a cli tool
    if args.render:
        from time import time
        t = time()
        from shoggoth.renderer import CardRenderer, renderer_for_card
        from shoggoth.project import Project

        p = Project.load(args.render)
        from shoggoth import freeze
        for mismatch in freeze.mismatches(p):
            print(f'Warning: this project was {mismatch}. The cards may not look as intended.')
        r = CardRenderer(locale=p.language, hyphenation_enabled=p.auto_hyphenate,
                          french_punctuation=p.french_punctuation)
        if args.card_id:
            cards = [p.get_card(args.card_id)]
        else:
            cards = p.get_all_cards()

        target_folder = args.out or p.folder
        for card in cards:
            renderer_for_card(r, card).export_card_images(
                card,
                target_folder,
                _cli_size(args),
                False,
                bleed=bool(args.bleed),
                format=args.format,
                quality=100
            )
        logger.info(f'Tool.render took {time()-t} seconds.')
        return

    # run the test cases
    if args.test:
        from time import time
        t = time()
        from shoggoth.renderer import CardRenderer, renderer_for_card
        from shoggoth.project import Project

        p = Project.load('./test_case/test_case.json')
        r = CardRenderer(locale=p.language)
        if args.card_id:
            cards = [p.get_card(args.card_id)]
        else:
            cards = p.get_all_cards()

        target_folder = args.out or p.folder

        import threading
        threads = []
        for card in cards:
            # Export in thread
            thread = threading.Thread(
                target=renderer_for_card(r, card).export_card_images,
                args=(
                    card,
                    target_folder,
                    _cli_size(args),
                    False,
                ),
                kwargs={
                    'bleed': bool(args.bleed),
                    'format': args.format,
                    'quality': 100,
                }
            )
            threads.append(thread)
            thread.start()

        # Wait for all threads
        for thread in threads:
            thread.join()

        print(f'Tool.test took {time()-t} seconds.')
        return

    # Start in normal mode
    from shoggoth.ui.app import main
    main(open_path=args.project)


if __name__ == '__main__':
    logger.debug('tool main starting')
    run()
    logger.debug('tool main ending')