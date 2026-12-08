"""Public, in-process environment API."""

import copy
import string
from collections import deque

from bs4 import BeautifulSoup
from bs4.element import Comment

from web_agent_site.engine.catalog import product_path
from web_agent_site.engine.engine import parse_action
from web_agent_site.simulator import SimBrowser, SimServer
from web_agent_site.utils import DATA_DIR, random_idx


class WebShopEnv:
    """An independent shopping session. Compatible instances share expensive resources."""

    def __init__(
        self,
        observation_mode='html',
        file_path=None,
        server=None,
        *,
        data_dir=None,
        size='small',
        num_products=None,
        human_goals=False,
        filter_goals=None,
        limit_goals=-1,
        show_attrs=False,
        seed=None,
        index_dir=None,
        session=None,
        session_prefix=None,
        get_image=False,
        num_prev_obs=0,
        num_prev_actions=0,
    ):
        if file_path is not None and data_dir is not None:
            raise ValueError('Specify either file_path or data_dir')
        self.file_path = file_path or product_path(data_dir or DATA_DIR, size)
        self.base_url = server.base_url if server is not None else 'http://127.0.0.1:3000'
        self.observation_mode = observation_mode
        self.server = (
            SimServer(
                self.base_url,
                self.file_path,
                filter_goals,
                limit_goals,
                num_products,
                human_goals,
                show_attrs,
                index_dir=index_dir,
                seed=seed,
            )
            if server is None
            else server.branch(keep_session=False)
        )
        self.browser = SimBrowser(self.server)
        self.session = None
        self._session_goals = {}
        self._session_goals_shared = False
        self.session_prefix = session_prefix
        self.feats, self.ids = self.server.resources.image_features() if get_image else (None, {})
        self.num_prev_obs = num_prev_obs
        self.num_prev_actions = num_prev_actions
        self._parsed_source = self._parsed_html = None
        self.reset(session)

    @property
    def num_tasks(self):
        return len(self.server.goals)

    def fork(self):
        """Branch at the current page, without loading resources or consuming randomness."""
        env = copy.copy(self)
        env.server = self.server.branch(keep_session=True)
        env.browser = copy.copy(self.browser)
        env.browser.server = env.server
        # Branches can reuse every existing binding until one records a new assignment.
        self._session_goals_shared = env._session_goals_shared = True
        env.prev_obs = self.prev_obs.copy()
        env.prev_actions = self.prev_actions.copy()
        env.text_to_clickable = None
        env._parsed_source = env._parsed_html = None
        return env

    def step(self, action):
        """
        Takes an action, updates WebShop environment, and returns (observation, reward, done, info)

        Arguments:
        action (`str`): An action should be of the following structure:
          - search[keywords]
          - click[value]
        If action not valid, perform nothing.
        """
        self.get_available_actions()

        # Determine action type (click, search) and argument
        action_name, action_arg = parse_action(action)
        if action_arg is not None:
            action_arg = action_arg.lower()
        if action_name == 'search' and action_arg:
            status = self.browser.search(action_arg)
        elif (
            action_name == 'click'
            and action_arg in self.text_to_clickable
            and action_arg != 'search'
        ):
            status = self.browser.click(action_arg, self.text_to_clickable)
        else:
            status = dict(reward=0, done=False)

        # Update observation, state with the new action
        ob = self.observation
        text_list = [ob]
        self.prev_actions.append(action)
        for i in range(1, 1 + max(self.num_prev_obs, self.num_prev_actions)):
            if len(self.prev_actions) >= i:
                text_list.append(self.prev_actions[-i])
            if len(self.prev_obs) >= i:
                text_list.append(self.prev_obs[-i])
        state = ' [SEP] '.join(text_list[::-1])
        self.prev_obs.append(ob)
        return state, status['reward'], status['done'], None

    def get_available_actions(self):
        """Returns list of available actions at the current step"""
        html_obj = self._parse_html()

        # Collect search bar, buttons, links, and options as clickables
        search_bar = html_obj.find(id='search_input')
        has_search_bar = search_bar is not None
        buttons = html_obj.find_all(class_='btn')
        product_links = html_obj.find_all(class_='product-link')
        buying_options = html_obj.select('input[type="radio"]')

        self.text_to_clickable = {f'{b.get_text()}'.lower(): b for b in buttons + product_links}
        for opt in buying_options:
            opt_value = opt.get('value')
            self.text_to_clickable[f'{opt_value}'] = opt
        return dict(
            has_search_bar=has_search_bar,
            clickables=list(self.text_to_clickable.keys()),
        )

    def get_image(self):
        """Return the current product image feature vector, or a zero vector."""
        import torch

        html_obj = self._parse_html(self.browser.page_source)
        image_url = html_obj.find(id='product-image')
        if image_url is not None:
            image_url = image_url['src']
            if image_url in self.ids:
                image_idx = self.ids[image_url]
                image = self.feats[image_idx]
                return image
        return torch.zeros(512)

    def get_instruction_text(self):
        """Get corresponding instruction text for current environment session"""
        html_obj = self._parse_html(self.browser.page_source)
        instruction_text = html_obj.find(id='instruction-text').h4.text
        return instruction_text

    def _parse_html(self, html=None):
        """Parse the page once for actions and observations."""
        if html is None:
            html = self.browser.page_source
        if html is not self._parsed_source:
            self._parsed_html = BeautifulSoup(html, 'html.parser')
            self._parsed_source = html
        return self._parsed_html

    @property
    def observation(self):
        """Compiles state into either the `html` or `text` observation mode"""
        html = self.state['html']
        if self.observation_mode == 'html':
            return html
        elif self.observation_mode == 'text':
            return self.convert_html_to_text(html, simple=True)
        elif self.observation_mode == 'text_rich':
            return self.convert_html_to_text(html, simple=False)
        elif self.observation_mode == 'url':
            return self.state['url']
        else:
            raise ValueError(f'Observation mode {self.observation_mode} not supported.')

    @property
    def state(self):
        """
        State that includes all information. The actual observation are
        likely to be a subset or reduced form of the state.
        """
        return dict(
            url=self.browser.current_url,
            html=self.browser.page_source,
            instruction_text=self.instruction_text,
        )

    def convert_html_to_text(self, html, simple=False):
        """Strip HTML of tags and add separators to convert observation into simple mode"""
        texts = self._parse_html(html).find_all(string=True)
        visible_texts = filter(tag_visible, texts)
        if simple:
            # For `simple` mode, return just [SEP] separators
            return ' [SEP] '.join(t.strip() for t in visible_texts if t != '\n')
        else:
            # Otherwise, return an observation with tags mapped to specific, unique separators
            observation = ''
            for t in visible_texts:
                if t == '\n':
                    continue
                if t.parent.name == 'button':  # button
                    processed_t = f'[button] {t} [button_]'
                elif t.parent.name == 'label':  # options
                    if f'"{t}"' in self.state['url']:
                        processed_t = f'  [clicked button] {t} [clicked button_]'
                        observation = f'You have clicked {t}.\n' + observation
                    else:
                        processed_t = f'  [button] {t} [button_]'
                elif t.parent.get('class') == ["product-link"]:  # product asins
                    if f'{t}' in self.server.user_sessions[self.session]['asins']:
                        processed_t = f'\n[clicked button] {t} [clicked button_]'
                    else:
                        processed_t = f'\n[button] {t} [button_]'
                else:  # regular, unclickable text
                    processed_t = str(t)
                observation += processed_t + '\n'
            return observation

    def reset(self, session=None, instruction_text=None, *, seed=None):
        """Restart a session, keeping its first assigned goal when its name is reused."""
        return self._reset(session, instruction_text, seed=seed, reuse_session=True)

    def _reset(self, session, instruction_text=None, *, seed=None, reuse_session):
        if seed is not None:
            self.server.rng.seed(seed)
        session_id = (
            str(session)
            if session is not None
            else ''.join(self.server.rng.choices(string.ascii_lowercase, k=10))
        )
        session_name = (self.session_prefix or '') + session_id
        task = session if isinstance(session, int) else None
        if session is None and seed is not None:
            # Reseeding can regenerate a known name. Replay the draw for subsequent actions.
            task = random_idx(self.server.cum_weights, self.server.rng)
        if reuse_session:
            task = self._session_goals.get(session_name, task)
        if task is not None and not -self.num_tasks <= task < self.num_tasks:
            raise IndexError(f'Task {task} outside the {self.num_tasks} available tasks')

        self.session = session_name
        self.server.user_sessions.clear()
        init_url = f'{self.base_url}/{self.session}'
        self.browser.get(init_url, session_id=self.session, session_int=task)
        if self._session_goals.get(session_name) != self.server.goal_index:
            if self._session_goals_shared:
                self._session_goals = self._session_goals.copy()
                self._session_goals_shared = False
            self._session_goals[session_name] = self.server.goal_index

        self.text_to_clickable = None
        self.instruction_text = (
            self.get_instruction_text() if instruction_text is None else instruction_text
        )
        obs = self.observation
        self.prev_obs = deque([obs], maxlen=self.num_prev_obs)
        self.prev_actions = deque(maxlen=self.num_prev_actions)
        return obs, None

    def render(self, mode='human'):
        pass

    def close(self):
        if self.server is not None:
            self.server.user_sessions.clear()
        self.browser = self.server = None
        self.feats = self.ids = self.text_to_clickable = None
        self._parsed_source = self._parsed_html = None
        self._session_goals = {}
        self.prev_obs.clear()
        self.prev_actions.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def tag_visible(element):
    ignore = {'style', 'script', 'head', 'title', 'meta', '[document]'}
    return element.parent.name not in ignore and not isinstance(element, Comment)
