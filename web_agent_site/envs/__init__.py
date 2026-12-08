from gym.envs.registration import register

from web_agent_site.envs.web_agent_text_env import WebAgentTextEnv as WebAgentTextEnv

register(
    id='WebAgentSiteEnv-v0',
    entry_point='web_agent_site.envs:WebAgentSiteEnv',
    disable_env_checker=True,
    order_enforce=False,
)
register(
    id='WebAgentTextEnv-v0',
    entry_point='web_agent_site.envs:WebAgentTextEnv',
    disable_env_checker=True,
    order_enforce=False,
)


def __getattr__(name):
    if name == 'WebAgentSiteEnv':
        from web_agent_site.envs.web_agent_site_env import WebAgentSiteEnv

        return WebAgentSiteEnv
    raise AttributeError(name)
