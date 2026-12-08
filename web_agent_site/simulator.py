"""In-process WebShop page transitions, with a private session store per environment."""

import copy
import json
import random
import time
from collections import defaultdict
from itertools import accumulate

from web_agent_site.rendering import WebShopFlask

from web_agent_site.engine.engine import (
    ACTION_TO_TEMPLATE,
    BACK_TO_SEARCH,
    END_BUTTON,
    NEXT_PAGE,
    PREV_PAGE,
    get_product_per_page,
    get_top_n_product_from_keywords,
    map_action_to_html,
)
from web_agent_site.engine.goal import get_reward
from web_agent_site.resources import WebShopResources
from web_agent_site.utils import random_idx

# The original simulated browser generates form actions as query strings on '/'.
app = WebShopFlask('web_agent_site')
for endpoint in ('index', 'search_results', 'item_page', 'item_sub_page', 'done'):
    app.add_url_rule('/', endpoint=endpoint, methods=['GET', 'POST'])


class SimServer:
    def __init__(
        self,
        base_url,
        file_path,
        filter_goals=None,
        limit_goals=-1,
        num_products=None,
        human_goals=False,
        show_attrs=False,
        *,
        index_dir=None,
        seed=None,
    ):
        self.base_url = base_url
        self.resources = WebShopResources.acquire(
            file_path, num_products, human_goals, index_dir, seed
        )
        self.all_products = self.resources.all_products
        self.product_item_dict = self.resources.product_item_dict
        self.product_prices = self.resources.product_prices
        self.search_engine = self.resources.search_engine
        self.goals = self.resources.goals
        self.weights = self.resources.weights
        self.cum_weights = self.resources.cum_weights
        self.show_attrs = show_attrs
        self.rng = self.resources.new_rng()
        if seed is not None:
            self.rng.setstate(self.resources.shuffle_state)

        if filter_goals is not None or limit_goals != -1:
            goals = [
                g for i, g in enumerate(self.goals) if filter_goals is None or filter_goals(i, g)
            ]
            if 0 <= limit_goals < len(goals):
                rng = random.Random()
                rng.setstate(self.resources.shuffle_state)
                cumulative = [0, *accumulate(g['weight'] for g in goals)]
                indexes = {}
                while len(indexes) < limit_goals:
                    indexes[random_idx(cumulative, rng)] = None
                goals = [goals[i] for i in indexes]
                self.rng.setstate(rng.getstate())
            self.goals = goals
            self.weights = [goal['weight'] for goal in goals]
            self.cum_weights = [0, *accumulate(self.weights)]
        if not self.goals:
            raise ValueError("No tasks match the selected products, goal type and filter")
        self.user_sessions = {}
        self.search_time = self.render_time = self.sample_time = 0
        self.assigned_instruction_text = None

    def branch(self, *, keep_session):
        server = copy.copy(self)
        server.user_sessions = copy.deepcopy(self.user_sessions) if keep_session else {}
        server.rng = copy.deepcopy(self.rng) if keep_session else self.resources.new_rng()
        return server

    def index(self, session_id, **kwargs):
        """Redirect to the search page with the given session ID"""
        html = map_action_to_html(
            'start',
            session_id=session_id,
            instruction_text=kwargs['instruction_text'],
        )
        url = f'{self.base_url}/{session_id}'
        return html, url

    def search_results(self, session_id, **kwargs):
        """Initialize session and return the search results page"""
        session = self.user_sessions[session_id]
        keywords = kwargs['keywords']
        assert isinstance(keywords, list)
        page = 1 if 'page' not in kwargs else kwargs['page']
        session["page"] = page
        session["keywords"] = keywords
        session["actions"]["search"] += 1
        session["asin"] = None
        session["options"] = {}

        # Perform search on keywords from items and record amount of time it takes
        old_time = time.time()
        top_n_products = get_top_n_product_from_keywords(
            keywords,
            self.search_engine,
            self.all_products,
            self.product_item_dict,
            self.resources.attribute_to_asins,
            self.rng,
        )
        self.search_time += time.time() - old_time

        # Get product list from search result asins and get list of corresponding URLs
        products = get_product_per_page(top_n_products, page)

        keywords_url_string = '+'.join(keywords)
        url = f'{self.base_url}/search_results/{session_id}/{keywords_url_string}/{page}'

        # Render HTML search page and record amount of time taken
        old_time = time.time()
        html = map_action_to_html(
            'search',
            session_id=session_id,
            products=products,
            keywords=session["keywords"],
            page=page,
            total=len(top_n_products),
            instruction_text=session["goal"]["instruction_text"],
        )
        self.render_time += time.time() - old_time
        return html, url

    def item_page(self, session_id, **kwargs):
        """Render and return the HTML for a product item page"""
        session = self.user_sessions[session_id]
        clickable_name = kwargs['clickable_name']
        text_to_clickable = kwargs['text_to_clickable']
        clickable = text_to_clickable[clickable_name]

        # Update session logs with information of last product asin selected
        if clickable.get('class') is not None and clickable.get('class')[0] == 'product-link':
            session["asin"] = clickable_name.upper()
            session["actions"]["asin"] += 1
            session["asins"].add(session["asin"])
        elif clickable.get('name') is not None:
            clickable_key = clickable['name'].lower()
            session["options"][clickable_key] = clickable_name
            session["actions"]["options"] += 1

        # Set fields + url of page, then render page's HTML
        product_info = self.product_item_dict[session["asin"]]
        keywords_url_string = '+'.join(session["keywords"])
        option_string = json.dumps(session['options'])

        url = (
            f'{self.base_url}/item_page/{session_id}/'
            f'{session["asin"]}/{keywords_url_string}/'
            f'{session["page"]}/{option_string}'
        )

        html = map_action_to_html(
            'click',
            session_id=session_id,
            product_info=product_info,
            keywords=session["keywords"],
            page=session["page"],
            asin=session["asin"],
            options=session["options"],
            instruction_text=session["goal"]["instruction_text"],
            show_attrs=self.show_attrs,
        )
        return html, url

    def item_sub_page(self, session_id, **kwargs):
        """Render and return the HTML for a product's sub page (i.e. description, features)"""
        session = self.user_sessions[session_id]
        clickable_name = kwargs['clickable_name']
        for k in ACTION_TO_TEMPLATE:
            if clickable_name.lower() == k.lower():
                clickable_name = k
                break

        # Set fields + url of page, then render page's HTML
        product_info = self.product_item_dict[session["asin"]]
        session["actions"][clickable_name] += 1
        keywords_url_string = '+'.join(session["keywords"])
        url = (
            f'{self.base_url}/item_sub_page/{session_id}/'
            f'{session["asin"]}/{keywords_url_string}/{session["page"]}/'
            f'{clickable_name}/{session["options"]}'
        )
        html = map_action_to_html(
            f'click[{clickable_name}]',
            session_id=session_id,
            product_info=product_info,
            keywords=session["keywords"],
            page=session["page"],
            asin=session["asin"],
            options=session["options"],
            instruction_text=session["goal"]["instruction_text"],
        )
        return html, url

    def done(self, session_id, **kwargs):
        """Render and return HTML for done page"""
        session = self.user_sessions[session_id]
        goal = session['goal']
        purchased_product = self.product_item_dict[session["asin"]]
        session["actions"]["purchase"] += 1
        price = self.product_prices.get(session["asin"])

        # Calculate reward for selected product and set variables for page details
        reward, info = get_reward(
            purchased_product, goal, price=price, options=session["options"], verbose=True
        )

        session['verbose_info'] = info
        session['done'] = True
        session['reward'] = reward

        url = f'{self.base_url}/done/{session_id}/{session["asin"]}/{session["options"]}'
        html = map_action_to_html(
            f'click[{END_BUTTON}]',
            session_id=session_id,
            reward=reward,
            asin=session["asin"],
            options=session["options"],
            instruction_text=session["goal"]["instruction_text"],
        )
        return html, url, reward

    def receive(self, session_id, current_url, session_int=None, **kwargs):
        """Map action to the corresponding page"""
        status = dict(reward=0.0, done=False)

        if session_id not in self.user_sessions:
            idx = (
                session_int
                if isinstance(session_int, int)
                else random_idx(self.cum_weights, self.rng)
            )
            self.goal_index = idx
            self.user_sessions[session_id] = {'goal': copy.deepcopy(self.goals[idx]), 'done': False}
        session = self.user_sessions[session_id]
        if self.assigned_instruction_text is not None:
            session['goal']['instruction_text'] = self.assigned_instruction_text

        clicked = kwargs.get('clickable_name', '').lower()
        page_name = self.get_page_name(current_url)
        with app.test_request_context():
            if not kwargs or clicked == BACK_TO_SEARCH.lower():
                html, url = self.index(
                    session_id, instruction_text=session['goal']['instruction_text']
                )
                session.update(
                    keywords=None,
                    page=None,
                    asin=None,
                    asins=set(),
                    options={},
                    actions=defaultdict(int),
                )
            elif 'keywords' in kwargs:
                html, url = self.search_results(session_id, **kwargs)
            elif clicked == END_BUTTON.lower():
                html, url, reward = self.done(session_id)
                status.update(reward=reward, done=True)
            elif page_name == 'search_results' and clicked in (
                NEXT_PAGE.lower(),
                PREV_PAGE.lower(),
            ):
                offset = 1 if clicked == NEXT_PAGE.lower() else -1
                html, url = self.search_results(
                    session_id, keywords=session['keywords'], page=session['page'] + offset
                )
            elif page_name == 'item_page' and clicked == PREV_PAGE.lower():
                html, url = self.search_results(
                    session_id, keywords=session['keywords'], page=session['page']
                )
            elif clicked in (name.lower() for name in ACTION_TO_TEMPLATE):
                html, url = self.item_sub_page(session_id, **kwargs)
            else:
                html, url = self.item_page(session_id, **kwargs)
        return html, url, status

    def get_page_name(self, url):
        """Determine which page (i.e. item_page, search_results) the given URL is pointing at"""
        if url is None:
            return None
        page_names = ['search_results', 'item_page', 'item_sub_page', 'done']
        for page_name in page_names:
            if page_name in url:
                return page_name
        return ''  # index page


class SimBrowser:
    """Simulated browser for rendering the HTML source of WebShop environment pages"""

    def __init__(self, server):
        self.server = server
        self.current_url = None
        self.page_source = None
        self.session_id = None

    def get(self, url, session_id=None, session_int=None):
        """Set browser variables to corresponding link, page HTML for URL"""
        self.session_id = url.split('/')[-1] if session_id is None else session_id
        self.page_source, _, _ = self.server.receive(
            self.session_id, self.current_url, session_int=session_int
        )
        self.current_url = url

    def click(self, clickable_name, text_to_clickable):
        """Wrapper for `receive` handler for performing click action on current page"""
        self.page_source, self.current_url, status = self.server.receive(
            self.session_id,
            current_url=self.current_url,
            clickable_name=clickable_name,
            text_to_clickable=text_to_clickable,
        )
        return status

    def search(self, keywords):
        """Wrapper for `receive` handler for performing search action on current page"""
        if isinstance(keywords, str):
            keywords = keywords.split(' ')
        self.page_source, self.current_url, status = self.server.receive(
            self.session_id,
            current_url=self.current_url,
            keywords=keywords,
        )
        return status
