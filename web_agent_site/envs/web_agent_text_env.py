"""Legacy Gym entry point."""
import gym

from web_agent_site.environment import WebShopEnv, tag_visible
from web_agent_site.simulator import SimBrowser, SimServer


__all__ = ["WebAgentTextEnv", "SimBrowser", "SimServer", "tag_visible"]


class WebAgentTextEnv(WebShopEnv, gym.Env):
    pass
