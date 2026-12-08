"""Shared on-disk assets for search and purchase scoring."""

import fcntl
import hashlib
import os
from contextlib import contextmanager
from http.client import HTTPException
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

_MODEL = 'en_core_web_sm-3.3.0'
_MODEL_URL = (
    f'https://github.com/explosion/spacy-models/releases/download/{_MODEL}/{_MODEL}-py3-none-any.whl'
)
_MODEL_SHA256 = '84d7d8059bfbf53c09b39139782f76cd6ac7064851e7799dcc685c06ebf5fd4f'


def cache_dir():
    default = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'webshop'
    return Path(os.environ.get('WEBSHOP_CACHE_DIR', default)).expanduser()


@contextmanager
def build_lock(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_suffix('.lock').open('a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def download_verified(url, path, sha256):
    """Write a verified download into the caller's temporary directory."""
    digest = hashlib.sha256()
    try:
        with urlopen(url, timeout=60) as response, path.open('wb') as dest:
            for chunk in iter(lambda: response.read(1024 * 1024), b''):
                dest.write(chunk)
                digest.update(chunk)
    except (OSError, HTTPException) as error:
        raise RuntimeError(f'Could not download {url}. Retry webshop prepare. {error}') from error
    if digest.hexdigest() != sha256:
        raise ValueError(f'Incomplete or incorrect download from {url}. Retry webshop prepare.')


def reward_model_path():
    prefix = f'en_core_web_sm/{_MODEL}/'
    try:
        package = distribution('en-core-web-sm')
    except PackageNotFoundError:
        pass
    else:
        if package.version == '3.3.0':
            return Path(package.locate_file(prefix))

    # Later interpreters can use the original weights without installing the
    # wheel, whose package metadata pins the training-time spaCy version.
    target = cache_dir() / _MODEL
    if target.is_dir():
        return target
    with build_lock(target):
        if target.is_dir():
            return target
        with TemporaryDirectory(dir=target.parent) as directory:
            work = Path(directory)
            archive = work / 'model.whl'
            download_verified(_MODEL_URL, archive, _MODEL_SHA256)
            with ZipFile(archive) as wheel:
                wheel.extractall(work, (p for p in wheel.namelist() if p.startswith(prefix)))
            (work / prefix).rename(target)
    return target
