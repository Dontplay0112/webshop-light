"""Prepare WebShop data or run a text or web session."""

import argparse
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import CalledProcessError

import ijson

from web_agent_site.engine.assets import reward_model_path
from web_agent_site.engine.catalog import attribute_path, product_path
from web_agent_site.engine.search import prepare_index
from web_agent_site.utils import DATA_DIR

_DRIVE_IDS = {
    'items_shuffle_1000.json': '1EgHdxQ_YxqIQlvvq5iKlCrkEKR6-j0Ib',
    'items_ins_v2_1000.json': '1IduG0xl544V_A_jv3tHXC0kyFi7PnyBu',
    'items_shuffle.json': '1A2whVgOO0euk5O13n2iYDM0bQRkkRduB',
    'items_ins_v2.json': '1s2j6NgHljiZzQNL3veZaAiyW_qDEgBNi',
    'items_human_ins.json': '14Kb5SPBk_jfdLZ_CDBNitW98QLDlKR5O',
}


def _download(path):
    import gdown

    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / path.name
        try:
            result = gdown.download(
                id=_DRIVE_IDS[path.name], output=str(temp), timeout=(10, 60), retries=2
            )
            if not result:
                raise OSError('Google Drive did not return a file')
            with temp.open('rb') as f:
                # Validate the complete stream before publishing a possibly multi-GB download.
                events = ijson.basic_parse(f)
                expected = 'start_array' if path.name.startswith('items_shuffle') else 'start_map'
                if next(events, (None,))[0] != expected:
                    raise ValueError(f'Expected a JSON {expected[6:]}')
                for _ in events:
                    pass
            temp.replace(path)
        except Exception as exc:
            raise RuntimeError(
                f'Download of {path.name} failed: {exc}. Supply the dataset with --data-dir and retry.'
            ) from exc


def _play_text(options):
    from web_agent_site import WebShopEnv

    with WebShopEnv(
        data_dir=options.data_dir,
        size=options.size,
        human_goals=options.human_goals,
        show_attrs=options.attrs,
        seed=options.seed,
        observation_mode='text_rich' if options.view == 'terminal' else options.view,
    ) as env:
        observation, _ = env.reset(options.task)
        print('Enter search[...] or click[...]. Type quit to exit.')
        done = False
        while True:
            if options.view == 'terminal':
                # Hide action markers on screen, keeping literal brackets in product text.
                observation = re.sub(
                    r'(?m)^([ \t]*)\[(button|clicked button)\] (.*?) \[\2_\]$',
                    r'\1\3',
                    observation,
                )
            print(observation)
            if done:
                return
            print('Available actions:', env.get_available_actions())
            try:
                action = input('webshop> ').strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return
            if action == 'quit':
                return
            observation, reward, done, _ = env.step(action)
            print(f'Taking action "{action}" -> Reward = {reward}')


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ['serve']:
        from web_agent_site.app import main as serve

        return serve(args[1:])

    parser = argparse.ArgumentParser(prog='webshop')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('serve', help='Start the Flask shopping website')
    prepare = commands.add_parser(
        'prepare', help='Check dataset files and build a reusable Lucene index'
    )
    text = commands.add_parser('text', help='Play a shopping task in the terminal')
    for command in (prepare, text):
        command.add_argument('--data-dir', type=Path, default=Path(DATA_DIR))
        command.add_argument('--size', choices=['small', 'all'], default='small')
    text.add_argument('--task', type=int, help='Select a task by index (default: sample a task)')
    text.add_argument('--human-goals', action='store_true', help='Use human-written tasks')
    text.add_argument('--seed', type=int, help='Seed the catalog and session')
    text.add_argument('--attrs', action='store_true', help='Show the product Attributes tab')
    text.add_argument(
        '--view', choices=['terminal', 'text_rich', 'text', 'html', 'url'], default='terminal',
        help='Use the terminal display (default) or print a raw environment observation',
    )
    prepare.add_argument('--num-products', type=int)
    prepare.add_argument(
        '--download', action='store_true', help='Fetch missing files from Google Drive'
    )
    options = parser.parse_args(args)
    try:
        if options.command == 'text':
            return _play_text(options)
        path = product_path(options.data_dir, options.size)
        for file in (path, attribute_path(path), path.with_name('items_human_ins.json')):
            if file.is_file():
                continue
            if not options.download:
                raise FileNotFoundError(
                    f'Missing {file}. Supply --data-dir or use --download with the download extra.'
                )
            _download(file)
        index = prepare_index(path, options.num_products)
        reward_model_path()
    except (
        OSError,
        RuntimeError,
        ValueError,
        IndexError,
        CalledProcessError,
        ImportError,
        ijson.JSONError,
    ) as error:
        parser.exit(1, f'webshop: {error}\n')
    print(index)


if __name__ == '__main__':
    main()
