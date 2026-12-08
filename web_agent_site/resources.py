"""Process-local catalog, search index and task resources shared by live environments."""

import random
from functools import cached_property
from itertools import accumulate
from pathlib import Path
from threading import Lock
from weakref import WeakValueDictionary, finalize

from web_agent_site.engine.catalog import load_products
from web_agent_site.engine.goal import get_goals
from web_agent_site.engine.search import init_search_engine

_pool = WeakValueDictionary()
_pool_lock = Lock()


class WebShopResources:
    @classmethod
    def acquire(cls, filepath, num_products, human_goals, index_dir=None, seed=None):
        file = Path(filepath).expanduser()
        # Attributes and optional image features belong to the selected dataset directory.
        path = file.parent.resolve() / file.name
        index = Path(index_dir).expanduser().resolve() if index_dir is not None else None
        key = (path, num_products, bool(human_goals), index, seed)
        with _pool_lock:
            resources = _pool.get(key)
            if resources is None:
                resources = cls(*key)
                _pool[key] = resources
            return resources

    def __init__(self, path, num_products, human_goals, index_dir, seed):
        self.path = path
        rng = random.Random(seed)
        if seed is None:
            rng.setstate(random.getstate())
        self.all_products, self.product_item_dict, self.product_prices, self.attribute_to_asins = (
            load_products(path, num_products, human_goals, rng=rng)
        )
        self.goals = get_goals(self.all_products, self.product_prices, human_goals, rng=rng)
        rng.seed(233)
        rng.shuffle(self.goals)
        self.weights = [goal['weight'] for goal in self.goals]
        self.cum_weights = [0, *accumulate(self.weights)]
        self.shuffle_state = rng.getstate()
        self._streams = rng
        self._lock = Lock()
        self._images = None
        self.search_engine = init_search_engine(num_products, filepath=path, index_dir=index_dir)
        finalize(self, self.search_engine.close)

    def new_rng(self):
        with self._lock:
            rng = random.Random()
            rng.setstate(self._streams.getstate())
            self._streams.seed(self._streams.getrandbits(128))
            return rng

    @cached_property
    def max_product_options(self):
        """Largest number of option buttons any product in this catalog can render."""
        return max(sum(map(len, product['options'].values())) for product in self.all_products)

    def image_features(self):
        with self._lock:
            if self._images is None:
                import torch

                data_dir = self.path.parent
                features = torch.load(data_dir / 'feat_conv.pt', map_location='cpu')
                ids = torch.load(data_dir / 'feat_ids.pt', map_location='cpu')
                self._images = features, {url: idx for idx, url in enumerate(ids)}
            return self._images
