import argparse
import json
import logging
import os
from threading import Lock
from pathlib import Path
from ast import literal_eval

from flask import request, redirect, url_for

from web_agent_site.rendering import WebShopFlask
from web_agent_site.resources import WebShopResources
from web_agent_site.engine.catalog import product_path

from web_agent_site.engine.engine import (
    convert_web_app_string_to_var,
    get_top_n_product_from_keywords,
    get_product_per_page,
    map_action_to_html,
    END_BUTTON,
)
from web_agent_site.engine.goal import get_reward
from web_agent_site.utils import (
    generate_mturk_code,
    setup_logger,
    DATA_DIR,
)

app = WebShopFlask(__name__)

app.config.update(DATA_DIR=DATA_DIR, SIZE=os.environ.get('WEBSHOP_SIZE', 'small'), INDEX_DIR=None)
user_sessions = {}
user_log_dir = None
SHOW_ATTRS_TAB = False
_session_lock = Lock()


def _start_session(session_id):
    with _session_lock:
        if 'catalog' not in app.extensions:
            path = product_path(app.config['DATA_DIR'], app.config['SIZE'])
            resources = WebShopResources.acquire(path, None, True, app.config['INDEX_DIR'])
            app.extensions.update(catalog=resources, rng=resources.new_rng())
        if session_id not in user_sessions:
            catalog = app.extensions['catalog']
            if 'fixed' in session_id:
                goal = catalog.goals[int(session_id.split('_')[-1])]
            else:
                goal = app.extensions['rng'].choices(catalog.goals, catalog.weights)[0]
            user_sessions[session_id] = {'goal': goal, 'done': False}
            if user_log_dir is not None:
                setup_logger(session_id, user_log_dir)
        return user_sessions[session_id]['goal']['instruction_text']


@app.route('/')
def home():
    return redirect(url_for('index', session_id="abc"))


@app.route('/<session_id>', methods=['GET', 'POST'])
def index(session_id):
    instruction_text = _start_session(session_id)

    if request.method == 'POST' and 'search_query' in request.form:
        keywords = request.form['search_query'].lower().split(' ')
        return redirect(
            url_for(
                'search_results',
                session_id=session_id,
                keywords=keywords,
                page=1,
            )
        )
    if user_log_dir is not None:
        logger = logging.getLogger(session_id)
        logger.info(
            json.dumps(
                dict(
                    page='index',
                    url=request.url,
                    goal=user_sessions[session_id]['goal'],
                )
            )
        )
    return map_action_to_html(
        'start',
        session_id=session_id,
        instruction_text=instruction_text,
    )


@app.route('/search_results/<session_id>/<keywords>/<page>', methods=['GET', 'POST'])
def search_results(session_id, keywords, page):
    instruction_text = user_sessions[session_id]['goal']['instruction_text']
    page = convert_web_app_string_to_var('page', page)
    keywords = convert_web_app_string_to_var('keywords', keywords)
    catalog = app.extensions['catalog']
    top_n_products = get_top_n_product_from_keywords(
        keywords,
        catalog.search_engine,
        catalog.all_products,
        catalog.product_item_dict,
        catalog.attribute_to_asins,
        app.extensions['rng'],
    )
    products = get_product_per_page(top_n_products, page)
    html = map_action_to_html(
        'search',
        session_id=session_id,
        products=products,
        keywords=keywords,
        page=page,
        total=len(top_n_products),
        instruction_text=instruction_text,
    )
    logger = logging.getLogger(session_id)
    logger.info(
        json.dumps(
            dict(
                page='search_results',
                url=request.url,
                goal=user_sessions[session_id]['goal'],
                content=dict(
                    keywords=keywords,
                    search_result_asins=[p['asin'] for p in products],
                    page=page,
                ),
            )
        )
    )
    return html


@app.route('/item_page/<session_id>/<asin>/<keywords>/<page>/<options>', methods=['GET', 'POST'])
def item_page(session_id, asin, keywords, page, options):
    options = literal_eval(options)
    product_info = app.extensions['catalog'].product_item_dict[asin]

    goal_instruction = user_sessions[session_id]['goal']['instruction_text']

    html = map_action_to_html(
        'click',
        session_id=session_id,
        product_info=product_info,
        keywords=keywords,
        page=page,
        asin=asin,
        options=options,
        instruction_text=goal_instruction,
        show_attrs=SHOW_ATTRS_TAB,
    )
    logger = logging.getLogger(session_id)
    logger.info(
        json.dumps(
            dict(
                page='item_page',
                url=request.url,
                goal=user_sessions[session_id]['goal'],
                content=dict(
                    keywords=keywords,
                    page=page,
                    asin=asin,
                    options=options,
                ),
            )
        )
    )
    return html


@app.route(
    '/item_sub_page/<session_id>/<asin>/<keywords>/<page>/<sub_page>/<options>',
    methods=['GET', 'POST'],
)
def item_sub_page(session_id, asin, keywords, page, sub_page, options):
    options = literal_eval(options)
    product_info = app.extensions['catalog'].product_item_dict[asin]

    goal_instruction = user_sessions[session_id]['goal']['instruction_text']

    html = map_action_to_html(
        f'click[{sub_page}]',
        session_id=session_id,
        product_info=product_info,
        keywords=keywords,
        page=page,
        asin=asin,
        options=options,
        instruction_text=goal_instruction,
    )
    logger = logging.getLogger(session_id)
    logger.info(
        json.dumps(
            dict(
                page='item_sub_page',
                url=request.url,
                goal=user_sessions[session_id]['goal'],
                content=dict(
                    keywords=keywords,
                    page=page,
                    asin=asin,
                    options=options,
                ),
            )
        )
    )
    return html


@app.route('/done/<session_id>/<asin>/<options>', methods=['GET', 'POST'])
def done(session_id, asin, options):
    options = literal_eval(options)
    goal = user_sessions[session_id]['goal']
    purchased_product = app.extensions['catalog'].product_item_dict[asin]
    price = app.extensions['catalog'].product_prices[asin]

    reward, reward_info = get_reward(
        purchased_product, goal, price=price, options=options, verbose=True
    )
    user_sessions[session_id]['done'] = True
    user_sessions[session_id]['reward'] = reward

    logger = logging.getLogger(session_id)
    logger.info(
        json.dumps(
            dict(
                page='done',
                url=request.url,
                goal=goal,
                content=dict(
                    asin=asin,
                    options=options,
                    price=price,
                ),
                reward=reward,
                reward_info=reward_info,
            )
        )
    )
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()

    return map_action_to_html(
        f'click[{END_BUTTON}]',
        session_id=session_id,
        reward=reward,
        asin=asin,
        options=options,
        reward_info=reward_info,
        query=purchased_product['query'],
        category=purchased_product['category'],
        product_category=purchased_product['product_category'],
        goal_attrs=user_sessions[session_id]['goal']['attributes'],
        purchased_attrs=purchased_product['Attributes'],
        goal=goal,
        mturk_code=generate_mturk_code(session_id),
    )


def main(argv=None):
    global user_log_dir, SHOW_ATTRS_TAB
    parser = argparse.ArgumentParser(description="WebShop flask app backend configuration")
    parser.add_argument(
        "--log", action='store_true', help="Log actions on WebShop in trajectory file"
    )
    parser.add_argument("--attrs", action='store_true', help="Show attributes tab in item page")

    parser.add_argument("--data-dir", default=app.config['DATA_DIR'])
    parser.add_argument("--size", choices=["small", "all"], default=app.config['SIZE'])
    parser.add_argument("--index-dir", help="Reuse an existing compatible Lucene index")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args(argv)
    app.config.update(DATA_DIR=args.data_dir, SIZE=args.size, INDEX_DIR=args.index_dir)
    if args.log:
        user_log_dir = Path('user_session_logs/mturk')
        user_log_dir.mkdir(parents=True, exist_ok=True)
    SHOW_ATTRS_TAB = args.attrs

    app.run(host=args.host, port=args.port)


if __name__ == '__main__':
    main()
