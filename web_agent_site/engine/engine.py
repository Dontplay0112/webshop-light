"""WebShop actions, rendering and search result selection."""

import random
import re
from ast import literal_eval

from flask import render_template

# Keep the upstream engine imports available to external callers.
from web_agent_site.engine.catalog import (
    clean_product_keys as clean_product_keys,
    generate_product_prices as generate_product_prices,
    load_products as load_products,
)
from web_agent_site.engine.search import init_search_engine as init_search_engine

SEARCH_RETURN_N = 50
PRODUCT_WINDOW = 10

END_BUTTON = 'Buy Now'
NEXT_PAGE = 'Next >'
PREV_PAGE = '< Prev'
BACK_TO_SEARCH = 'Back to Search'

ACTION_TO_TEMPLATE = {
    'Description': 'description_page.html',
    'Features': 'features_page.html',
    'Reviews': 'review_page.html',
    'Attributes': 'attributes_page.html',
}


def map_action_to_html(action, **kwargs):
    name, arg = parse_action(action)
    if name == 'start':
        template = 'search_page.html'
    elif name == 'search':
        template = 'results_page.html'
    elif name == 'click' and arg == END_BUTTON:
        template = 'done_page.html'
        # Legacy simulator supplies only the score. Templates render None for other fields.
        for key in (
            'reward_info',
            'goal_attrs',
            'purchased_attrs',
            'goal',
            'mturk_code',
            'query',
            'category',
            'product_category',
        ):
            kwargs.setdefault(key, None)
    elif name == 'click':
        template = ACTION_TO_TEMPLATE.get(arg, 'item_page.html')
    else:
        raise ValueError('Action name not recognized.')
    return render_template(template, **kwargs)


def parse_action(action):
    match = re.match(r'(.+)\[(.+)\]', action)
    return match.groups() if match else (action, None)


def convert_web_app_string_to_var(name, string):
    if name == 'keywords':
        return literal_eval(string) if string.startswith('[') else [string]
    if name == 'page':
        return int(string)
    raise ValueError('Name of variable not recognized.')


def get_top_n_product_from_keywords(
    keywords,
    search_engine,
    all_products,
    product_item_dict,
    attribute_to_asins=None,
    rng=random,
):
    if keywords[0] == '<r>':
        top_n_products = rng.sample(all_products, k=SEARCH_RETURN_N)
    elif keywords[0] == '<a>':
        attribute = ' '.join(keywords[1:]).strip()
        asins = attribute_to_asins.get(attribute, ())
        top_n_products = [p for p in all_products if p['asin'] in asins]
    elif keywords[0] == '<c>':
        category = keywords[1].strip()
        top_n_products = [p for p in all_products if p['category'] == category]
    elif keywords[0] == '<q>':
        query = ' '.join(keywords[1:]).strip()
        top_n_products = [p for p in all_products if p['query'] == query]
    else:
        keywords = ' '.join(keywords)
        hits = search_engine.search(keywords, k=SEARCH_RETURN_N)
        top_n_asins = [str(hit.docid) for hit in hits]
        top_n_products = [
            product_item_dict[asin] for asin in top_n_asins if asin in product_item_dict
        ]
    return top_n_products


def get_product_per_page(top_n_products, page):
    return top_n_products[(page - 1) * PRODUCT_WINDOW : page * PRODUCT_WINDOW]
