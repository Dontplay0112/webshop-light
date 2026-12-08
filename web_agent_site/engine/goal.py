"""
Functions for specifying goals and reward calculations.
"""

import itertools
import random
from functools import lru_cache
from threading import Lock
from collections import defaultdict
from thefuzz import fuzz
from web_agent_site.engine.assets import reward_model_path
from web_agent_site.engine.normalize import normalize_color

_nlp = None
_model_lock = Lock()


@lru_cache(maxsize=8192)
def _title_nouns(title):
    global _nlp
    with _model_lock:
        if _nlp is None:
            import spacy

            _nlp = spacy.load(reward_model_path())
        return tuple(t.text.lower() for t in _nlp(title) if t.pos_ in ('PNOUN', 'NOUN', 'PROPN'))


PRICE_RANGE = [10.0 * i for i in range(1, 100)]


def get_goals(all_products, product_prices, human_goals=True, *, rng=random):
    if human_goals:
        return get_human_goals(all_products, product_prices, rng=rng)
    else:
        return get_synthetic_goals(all_products, product_prices, rng=rng)


def _price_constraint(price, rng):
    higher = [p for p in PRICE_RANGE if p > price][:4] if price is not None else []
    if len(higher) < 2:
        return 1000000, ''
    upper = max(rng.sample(higher, 2))
    return upper, f', and price lower than {upper:.2f} dollars'


def get_human_goals(all_products, product_prices, *, rng=random):
    goals = []
    for item in all_products:
        asin = item['asin']
        if 'instructions' not in item:
            continue
        for product in item['instructions']:
            attributes = product['instruction_attributes']
            if len(attributes) == 0:
                continue

            price = product_prices[asin] if product_prices is not None else None
            price_upper, price_text = _price_constraint(price, rng)
            goals.append(
                {
                    'asin': asin,
                    'category': item['category'],
                    'query': item['query'],
                    'name': item['name'],
                    'product_category': item['product_category'],
                    'instruction_text': product['instruction'].strip('.') + price_text,
                    'attributes': attributes,
                    'price_upper': price_upper,
                    'goal_options': product['instruction_options'],
                    'weight': 1,
                }
            )
    return goals


def get_synthetic_goals(all_products, product_prices, *, rng=random):
    goals = []
    cnt_atts = defaultdict(int)
    for product in all_products:
        if 'instruction_text' not in product or product['instruction_text'] is None:
            continue
        asin = product['asin']
        attributes = product['instruction_attributes']
        assert len(attributes) > 0

        price = product_prices[asin] if product_prices is not None else None
        price_upper, price_text = _price_constraint(price, rng)
        instruction_text = product['instruction_text']

        options = product['options']
        option_names = sorted(options)
        combinations = itertools.product(*(options[option_name] for option_name in option_names))
        for combination in combinations:
            goal_options = dict(zip(option_names, combination))
            option_text = ', and '.join([f'{k}: {v}' for k, v in goal_options.items()])
            option_text = ' with ' + option_text if option_text else ''
            goals.append(
                {
                    'asin': asin,
                    'category': product['category'],
                    'query': product['query'],
                    'name': product['Title'],
                    'product_category': product['product_category'],
                    'instruction_text': f'{instruction_text}{option_text}{price_text}',
                    'attributes': attributes,
                    'price_upper': price_upper,
                    'goal_options': goal_options,
                }
            )
            for att in attributes:
                cnt_atts[att] += 1
    for goal in goals:
        # Python 3.12 changed float sum(). Match the original task sampling weights.
        weight = 0.0
        for att in goal['attributes']:
            weight += 1.0 / cnt_atts[att]
        goal['weight'] = weight / len(goal['attributes'])
    return goals


def get_type_reward(purchased_product, goal):
    """Determines the type reward - captures whether chosen product is in the same category"""
    query_match = purchased_product['query'] == goal['query']

    # Check number of unique categories that match, ignoring order
    purchased_product_category = [
        x.strip() for x in purchased_product['product_category'].split('›')
    ]
    goal_product_category = [x.strip() for x in goal['product_category'].split('›')]
    category_match = len(set(purchased_product_category) & set(goal_product_category)) >= 2

    # Determine whether types align based on product name similarity
    purchased_type = purchased_product['name']
    desired_type = goal['name']

    purchased_type_parse = _title_nouns(purchased_type)
    desired_type_parse = _title_nouns(desired_type)

    n_intersect_type = len(set(purchased_type_parse) & set(desired_type_parse))
    if len(desired_type_parse) == 0:
        title_score = 0.2
    else:
        title_score = n_intersect_type / len(desired_type_parse)

    r_type = 1.0

    # Adjust r_type score based on query, category title matching/scores
    match = query_match or category_match or title_score > 0.2
    if not match:
        r_type = 0.5

    if title_score < 0.1:
        r_type = 0.1

    if title_score == 0.0:
        r_type = 0.0

    return dict(
        r_type=r_type,
        query_match=query_match,
        category_match=category_match,
        title_score=title_score,
    )


def get_attribute_reward(purchased_product, goal):
    """Determines whether purchased products shares same attributes as goal"""
    purchased_attrs = purchased_product['Attributes']
    goal_attrs = goal['attributes']

    num_attr_matches = 0
    for g_attr in goal_attrs:
        matched = False
        # Check whether goal attribute found in purchased product attribute list
        for p_attr in purchased_attrs:
            score = fuzz.token_set_ratio(p_attr, g_attr)
            if score > 85:
                num_attr_matches += 1
                matched = True
                break
        # If not in purchased attrs, check Title, Bullet Points (Features), Desc
        if not matched and (
            g_attr in purchased_product['Title'].lower()
            or g_attr in ' '.join(purchased_product['BulletPoints']).lower()
            or g_attr in purchased_product['Description'].lower()
        ):
            num_attr_matches += 1
            matched = True

    r_attr = num_attr_matches / len(goal_attrs)
    return r_attr, num_attr_matches


def get_option_reward(purchased_options, goal_options):
    """Calculate reward for purchased product's options w.r.t. goal options"""
    purchased_options = [normalize_color(o) for o in purchased_options]
    goal_options = [normalize_color(o) for o in goal_options]

    # Perform fuzzy matching of each purchased option against each goal option
    num_option_matches = 0
    for g_option in goal_options:
        for p_option in purchased_options:
            score = fuzz.token_set_ratio(p_option, g_option)
            if score > 85:
                num_option_matches += 1
                break

    # Calculate option reward as fraction of goal options hit
    r_option = num_option_matches / len(goal_options) if len(goal_options) > 0 else None
    return r_option, num_option_matches


def get_reward(purchased_product, goal, price, options, **kwargs):
    """Get cumulative reward score for purchased product and goal"""
    r_type_dict = get_type_reward(purchased_product, goal)

    r_price = (price <= goal['price_upper']) if goal['price_upper'] > 0 else None

    r_att, num_attr_matches = get_attribute_reward(purchased_product, goal)

    r_option, num_option_matches = get_option_reward(
        list(options.values()),
        goal['goal_options'].items()
        if isinstance(goal['goal_options'], dict)
        else goal['goal_options'],
    )

    total_reward = (num_attr_matches + num_option_matches + r_price) / (
        len(goal['attributes']) + len(goal['goal_options']) + 1
    )

    total_reward *= r_type_dict['r_type']

    # If verbose flag enabled, store score sub-components into dictionary
    if kwargs.get('verbose', False):
        info = {
            'r_type': r_type_dict['r_type'],
            'r_att': r_att,
            'w_att': len(goal['attributes'])
            / (len(goal['attributes']) + len(goal['goal_options']) + 1),
            'query_match': r_type_dict['query_match'],
            'category_match': r_type_dict['category_match'],
            'title_score': r_type_dict['title_score'],
        }
        if r_option is not None:
            info['r_option'] = r_option
            info['w_option'] = len(goal['goal_options']) / (
                len(goal['attributes']) + len(goal['goal_options']) + 1
            )
        if r_price is not None:
            info['r_price'] = r_price
            info['w_price'] = 1 / (len(goal['attributes']) + len(goal['goal_options']) + 1)
        return total_reward, info
    return total_reward
