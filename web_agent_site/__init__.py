"""WebShop environment."""
from gymnasium.envs.registration import register

register(
    id="WebShop-v0",
    entry_point="web_agent_site.gymnasium_env:WebShopGymEnv",
    max_episode_steps=100,
)

__all__ = ["WebShopEnv"]


def __getattr__(name):
    if name == "WebShopEnv":
        from web_agent_site.environment import WebShopEnv
        return WebShopEnv
    raise AttributeError(name)
