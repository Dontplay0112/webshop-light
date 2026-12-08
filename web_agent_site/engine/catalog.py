"""Read and normalize WebShop records in dataset order."""

import json
import random
import re
from collections import defaultdict
from decimal import Decimal
from itertools import islice
from pathlib import Path

import ijson

from web_agent_site.utils import DEFAULT_ATTR_PATH, DEFAULT_FILE_PATH, HUMAN_ATTR_PATH

_UNUSED_KEYS = (
    'product_information',
    'brand',
    'brand_url',
    'list_price',
    'availability_quantity',
    'availability_status',
    'total_reviews',
    'total_answered_questions',
    'seller_id',
    'seller_name',
    'fulfilled_by_amazon',
    'fast_track_message',
    'aplus_present',
    'small_description_old',
)


def product_path(data_dir, size):
    filenames = {'small': 'items_shuffle_1000.json', 'all': 'items_shuffle.json'}
    if size not in filenames:
        raise ValueError("size must be 'small' or 'all'")
    return Path(data_dir) / filenames[size]


def attribute_path(filepath):
    name = (
        'items_ins_v2.json'
        if Path(filepath).name == 'items_shuffle.json'
        else 'items_ins_v2_1000.json'
    )
    return Path(filepath).with_name(name)


def clean_product_keys(products):
    for product in products:
        for key in _UNUSED_KEYS:
            product.pop(key, None)
    return products


def iter_products(filepath, num_products=None):
    """The historical limit counts input rows, before duplicate/invalid ASIN removal."""
    seen = set()
    with open(filepath, 'rb') as source:
        for p in islice(ijson.items(source, 'item', use_float=True), num_products):
            asin = p['asin']
            if asin == 'nan' or len(asin) > 10 or asin in seen:
                continue
            seen.add(asin)
            clean_product_keys((p,))
            p['Title'] = p['name']
            p['Description'] = p['full_description']
            p['Reviews'] = []
            p['Rating'] = 'N.A.'
            points = p['small_description']
            p['BulletPoints'] = points if isinstance(points, list) else [points]

            pricing = p.get('pricing')
            prices = (
                [float(Decimal(re.sub(r'[^\d.]', '', price))) for price in pricing.split('$')[1:3]]
                if pricing
                else [100.0]
            )
            p['pricing'] = prices
            p['Price'] = f"${prices[0]}" if len(prices) == 1 else f"${prices[0]} to ${prices[1]}"

            options, images = {}, {}
            for name, entries in (p['customization_options'] or {}).items():
                if entries is None:
                    continue
                values = []
                for entry in entries:
                    value = entry['value'].strip().replace('/', ' | ').lower()
                    values.append(value)
                    images[value] = entry.get('image')
                options[name.lower()] = values
            p['options'] = options
            p['option_to_image'] = images
            p['query'] = p['query'].lower().strip()
            yield p


def generate_product_prices(all_products, rng=random):
    prices = {}
    for p in all_products:
        values = p['pricing']
        prices[p['asin']] = rng.uniform(*values[:2]) if len(values) > 1 else (values or [100.0])[0]
    return prices


def load_products(filepath=DEFAULT_FILE_PATH, num_products=None, human_goals=True, *, rng=random):
    path = Path(filepath)
    attr_file = attribute_path(path)
    human_file = path.with_name('items_human_ins.json')
    if path.name not in ('items_shuffle_1000.json', 'items_shuffle.json'):
        # Legacy callers could supply a stand-alone custom product file.
        if not attr_file.exists():
            attr_file = Path(DEFAULT_ATTR_PATH)
        if not human_file.exists():
            human_file = Path(HUMAN_ATTR_PATH)
    with attr_file.open() as f:
        attributes = json.load(f)
    if human_goals:
        with human_file.open() as f:
            human = json.load(f)

    products, by_asin = [], {}
    by_attribute = defaultdict(set)
    for p in iter_products(path, num_products):
        asin = p['asin']
        attrs = attributes.get(asin, {})
        p['Attributes'] = attrs.get('attributes', ['DUMMY_ATTR'])
        if human_goals:
            if asin in human:
                p['instructions'] = human[asin]
        else:
            p['instruction_text'] = attrs.get('instruction')
            p['instruction_attributes'] = attrs.get('instruction_attributes')
        p['MainImage'] = p['images'][0]
        products.append(p)
        by_asin[asin] = p
        for attr in p['Attributes']:
            by_attribute[attr].add(asin)
    return products, by_asin, generate_product_prices(products, rng), by_attribute
