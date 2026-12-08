"""Gymnasium interface for policies that consume fixed-size arrays and integer actions."""

import operator

import gymnasium as gym
import numpy as np
from gymnasium import spaces
from gymnasium.error import ResetNeeded

from web_agent_site.engine.engine import ACTION_TO_TEMPLATE, PRODUCT_WINDOW
from web_agent_site.environment import WebShopEnv


class WebShopGymEnv(gym.Env):
    """Encode a WebShop session as a byte observation and a menu of available commands."""

    metadata = {"render_modes": ["ansi"], "render_fps": 4}

    def __init__(
        self, *, search_queries=(), observation_bytes=2048, render_mode=None,
        observation_mode="text_rich", seed=0, **kwargs,
    ):
        if render_mode not in (None, "ansi"):
            # SB3 probes for video support and retries without it on TypeError.
            raise TypeError(f"Unsupported render mode {render_mode!r}. Use 'ansi' for text.")
        observation_bytes = operator.index(observation_bytes)
        if observation_bytes < 1:
            raise ValueError("observation_bytes must be positive")
        if isinstance(search_queries, str):
            raise TypeError("search_queries must be a sequence of query strings")
        self.search_queries = tuple(search_queries)
        if any(
            not isinstance(q, str) or not q.strip() or "\n" in q or "\r" in q
            for q in self.search_queries
        ):
            raise ValueError("each search query must be a nonempty single line")
        self.render_mode = render_mode
        self.observation_space = spaces.Box(0, 255, shape=(observation_bytes,), dtype=np.uint8)
        self._default_session = kwargs.get("session")
        self.webshop = WebShopEnv(observation_mode=observation_mode, seed=seed, **kwargs)
        # Results have up to three navigation buttons. Items have Back, Prev,
        # Buy Now, the detail tabs and their product-specific option buttons.
        max_options = self.webshop.server.resources.max_product_options
        capacity = max(
            1 + len(self.search_queries), PRODUCT_WINDOW + 3, 3 + len(ACTION_TO_TEMPLATE) + max_options
        )
        self.action_space = spaces.Discrete(capacity)
        self._commands = ()
        self._text = None
        self._needs_reset = True

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        if self._text is None and seed is None:
            seed = int(self.np_random.integers(2**63))
        session = self._default_session
        if options and "task_id" in options:
            task = options["task_id"]
            session = None if task is None else operator.index(task)
        # Only a named session reuses a binding. Task IDs and seeded sampling are explicit.
        text, _ = self.webshop._reset(session, seed=seed, reuse_session=isinstance(session, str))
        self._needs_reset = False
        return self._observation(text)

    def step(self, action):
        if self._needs_reset:
            raise ResetNeeded("Call reset() before stepping a new episode")
        if not self.action_space.contains(action):
            raise ValueError(f"Action {action!r} is outside {self.action_space}")
        index = int(action)
        command = self._commands[index] if index < len(self._commands) else ""
        text, reward, terminated, _ = self.webshop.step(command)
        self._needs_reset = terminated
        observation, info = self._observation(text)
        return observation, float(reward), terminated, False, info

    def _observation(self, text):
        self._text = text
        self._commands = ()
        if not self._needs_reset:
            available = self.webshop.get_available_actions()
            if available["has_search_bar"]:
                instruction = self.webshop.instruction_text.removeprefix("Instruction:")
                query = " ".join(instruction.split())
                self._commands = tuple(f"search[{q}]" for q in (query, *self.search_queries))
            else:
                self._commands = tuple(f"click[{item}]" for item in available["clickables"])

        observation = np.zeros(self.observation_space.shape, dtype=np.uint8)
        encoded = text.encode("utf-8")[:observation.size]
        observation[:len(encoded)] = np.frombuffer(encoded, dtype=np.uint8)
        info = {"text": text, "action_commands": self._commands, "action_mask": self.action_masks()}
        return observation, info

    def action_masks(self):
        mask = np.zeros(self.action_space.n, dtype=np.int8)
        mask[:len(self._commands)] = 1
        return mask

    def render(self):
        if self.render_mode == "ansi":
            return self._text

    def close(self):
        self.webshop.close()
        self._needs_reset = True
