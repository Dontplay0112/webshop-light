"""Build and query indexes with the same Anserini backend as Pyserini 0.17."""

import hashlib
import json
import os
import subprocess
import threading
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

import jpype

from web_agent_site.engine.assets import build_lock, cache_dir, download_verified
from web_agent_site.engine.catalog import iter_products
from web_agent_site.utils import DEFAULT_FILE_PATH

_JAR = 'anserini-0.14.3-fatjar.jar'
_JAR_SHA256 = 'e7bb590eae31cfa074b17174471d31f8d97053bc19d7332b946a855f0f66b230'
_URL = f'https://repo.maven.apache.org/maven2/io/anserini/anserini/0.14.3/{_JAR}'
_jvm_lock = threading.Lock()


def anserini_jar():
    override = os.environ.get('WEBSHOP_ANSERINI_JAR')
    if override:
        path = Path(override).resolve(strict=True)
        return path
    path = cache_dir() / _JAR
    with build_lock(path):
        if not path.is_file():
            with TemporaryDirectory(dir=path.parent) as directory:
                temp = Path(directory) / _JAR
                download_verified(_URL, temp, _JAR_SHA256)
                temp.replace(path)
    return path


def _document(product):
    options = ', and '.join(
        f"{name}: {', '.join(values)}" for name, values in product['options'].items()
    )
    contents = ' '.join(
        [product['Title'], product['Description'], product['BulletPoints'][0], options]
    )
    return {'id': product['asin'], 'contents': contents.lower()}


def prepare_index(filepath, num_products=None):
    path = Path(filepath).resolve()
    stat = path.stat()
    # Include the input identity and document format version. Each dataset/limit gets its own index.
    key = hashlib.sha256(
        f'v1:{path}:{stat.st_size}:{stat.st_mtime_ns}:{num_products}'.encode()
    ).hexdigest()[:20]
    target = cache_dir() / 'indexes' / key
    with build_lock(target):
        if target.exists():
            if not any(target.glob('segments_*')):
                raise RuntimeError(f'Incomplete index at {target}. Remove it and retry prepare.')
            return target
        jar = anserini_jar()
        with TemporaryDirectory(dir=target.parent) as directory:
            work = Path(directory)
            docs = work / 'input'
            docs.mkdir()
            with (docs / 'documents.jsonl').open('w') as output:
                # Original indexer took the first N *valid* documents.
                for product in islice(iter_products(path), num_products):
                    print(json.dumps(_document(product)), file=output)
            index = work / 'index'
            subprocess.run(
                [
                    'java',
                    '-Xmx1g',
                    '-cp',
                    str(jar),
                    'io.anserini.index.IndexCollection',
                    '-collection',
                    'JsonCollection',
                    '-input',
                    str(docs),
                    '-index',
                    str(index),
                    '-generator',
                    'DefaultLuceneDocumentGenerator',
                    '-threads',
                    '1',
                    '-storePositions',
                ],
                check=True,
            )
            if not any(index.glob('segments_*')):
                raise RuntimeError(f'Indexing failed for {path}')
            index.rename(target)
    return target


class LuceneSearcher:
    def __init__(self, directory):
        if not any(Path(directory).glob('segments_*')):
            raise FileNotFoundError(f'Missing Lucene index in {directory}')
        jar = anserini_jar()
        with _jvm_lock:
            jpype.addClassPath(str(jar))
            if not jpype.isJVMStarted():
                jpype.startJVM('-Xrs', '-Xmx1g')
        self._searcher = jpype.JClass('io.anserini.search.SimpleSearcher')(str(directory))

    def search(self, query, k):
        return self._searcher.search(query, k)

    def close(self):
        if jpype.isJVMStarted():
            self._searcher.close()


def init_search_engine(num_products=None, *, filepath=DEFAULT_FILE_PATH, index_dir=None):
    directory = index_dir if index_dir is not None else prepare_index(filepath, num_products)
    return LuceneSearcher(directory)
