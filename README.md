# WebShop

[Chinese version](README_CN.md)

WebShop is a shopping environment where an agent follows a natural-language instruction to search for products, browse results, inspect details, select options, and make a purchase. At checkout, the environment scores the purchase on product type, attributes, options, and price. Use `WebShopEnv` to interact with the store in the same Python process, or run the original Flask website in a browser.

## Installation and data

Install uv and Java 11 or later on Linux x86-64. The project supports CPython 3.10–3.15 and defaults to 3.10. [Benchmarks](#benchmarks) · [Behavior across Python versions](#behavior-across-python-versions)

Run `./webshop.sh setup` from the repository root to install the locked dependencies with uv, check the local data files, and prepare the search index and reward model. The default data directory is `data/` in the repository. To use an existing dataset, set `WEBSHOP_DATA_DIR` before running setup.

```sh
export WEBSHOP_DATA_DIR=/data/hxx/dataset/webshop
./webshop.sh setup
```

| Command | Purpose |
| --- | --- |
| `./webshop.sh install` | Install only the Python environment. Accepts uv options such as `--extra browser`. |
| `./webshop.sh text` | Start a terminal session. By default, it samples a synthetic task from the 1,000-product catalog. |
| `./webshop.sh web` | Start the website. Open `http://127.0.0.1:3000/fixed_0` for human-written task 0. |

Run the following command to try the human-written task of buying a blue toothbrush with a fixed seed.

```sh
./webshop.sh text --human-goals --task 0 --seed 24
```

At the `webshop>` prompt, enter `search[blue toothbrushes]`, `click[b09mw563kn]`, `click[blue]`, then `click[buy now]`. Each step shows the available actions and reward. The session ends at checkout, or you can type `quit` to exit early. The default terminal view hides `[button]` markers for readability. Use `--view text_rich` for the exact observation the agent receives, including the markers, or `--view text` for text separated by `[SEP]`. You can also start the terminal session with `uv run webshop text`.

Set `UV_PYTHON` in your shell to use the same Python version for installation, setup, and launch. The following commands select Python 3.13.

```sh
export UV_PYTHON=3.13
./webshop.sh setup
./webshop.sh web
```

To use WebShop in another uv project, run `uv add /path/to/webshop-light` and import `WebShopEnv`. The calling project’s `requires-python` range must fit within the range WebShop supports. Set `WEBSHOP_DATA_DIR` to point to the product data.

The default catalog contains 1,000 products. For the full catalog, run `./webshop.sh setup --size all`, then start `./webshop.sh text --size all` or `./webshop.sh web --size all`. All three commands accept `--data-dir`.

| Contents | 1,000-product catalog | Full catalog |
| --- | --- | --- |
| Products, price ranges, image URLs, and available options | items_shuffle_1000.json | items_shuffle.json |
| Product attributes and synthetic tasks | items_ins_v2_1000.json | items_ins_v2.json |
| Human-written instructions and target options | items_human_ins.json | Same file |

The first ordinary keyword search requires a Lucene index. The `prepare` command can build it ahead of time, or the environment can build it on demand. WebShop uses Anserini 0.14.3 from Maven Central, the same Java backend as upstream Pyserini 0.17. The JAR and indexes are cached in `~/.cache/webshop`. Set `WEBSHOP_CACHE_DIR` to move them to a larger disk. Building the full index requires several GB of temporary disk space. Running the full catalog also requires enough RAM to hold the decoded products and tasks. Multiple processes can reuse the same on-disk index.

To reuse an upstream index for the same catalog size, pass `index_dir="/path/to/indexes"`. You can also point `WEBSHOP_ANSERINI_JAR` to the original `anserini-0.14.3-fatjar.jar`. On Python 3.10, the original English reward model is installed with the dependencies. On 3.11–3.15, `prepare` or the first purchase downloads the same model (about 12 MiB) from the official spaCy release, verifies its SHA-256 digest, and extracts it to `en_core_web_sm-3.3.0/` under `WEBSHOP_CACHE_DIR`. All supported versions can run offline after setup. For an offline deployment, you can copy an already prepared model directory.

To fetch missing files from Google Drive, run the command below. Each download goes to a temporary file and moves to the data directory only after the entire JSON file parses successfully. A network failure or a corrupt file produces a nonzero exit code and a message explaining how to use a local dataset. Rerunning the command reuses files that downloaded successfully.

```sh
./webshop.sh setup --size small --download
```

## Python API and in-memory forks

```python
from web_agent_site import WebShopEnv

with WebShopEnv(observation_mode="text", human_goals=True) as env:
    observation, info = env.reset(0)
    observation, reward, done, info = env.step("search[shoes]")
    actions = env.get_available_actions()
    asin = next(x for x in actions["clickables"] if len(x) == 10 and x.isalnum())
    env.step(f"click[{asin}]")

    with env.fork() as branch:
        purchased, reward, done, info = branch.step("click[buy now]")
    # The parent is still on the product page and can take another action.
    observation, reward, done, info = env.step("click[features]")
```

- `WebShopEnv(session=0)` starts on task 0. `reset()` generates a session name and samples a task using the upstream weights. `reset(i)` selects task `i` (zero-based) if the session name `str(i)` is new. Reusing a name restarts the originally assigned task at the search page. The integer `0` and the string `"0"` share a session name. [Session examples](#sessions-and-multiple-instances)
- Tasks are synthetic by default. Pass `human_goals=True` for human-written tasks. The 1,000-product catalog has 6,910 synthetic tasks and 13 human-written tasks. Use `size="all"` for the full catalog.
- `step(action)` returns the upstream four-tuple, and `reset()` returns a two-tuple. The supported `observation_mode` values are `html`, `text`, `text_rich`, and `url`. `get_available_actions()` lists the buttons, products, and options you can click on the current page.
- Call `fork()` on the search page, on a product page, after selecting options, or after checkout. The child inherits the current page, task, selected options, visit history, configured observation and action history, and random number generator state. Parent and child can step, reset, close, and fork again independently. Forking takes place entirely in memory.
- Within one process, instances with the same product data path, product limit, task type, index path, and price-generation seed share the product catalog, prices, task list, and Lucene searcher. Each instance has its own session. The constructor’s `seed` controls product prices and task price constraints. `reset(seed=...)` reseeds that instance for subsequent sampling.
- Product image features load on demand. Install the `images` extra, place `feat_conv.pt` and `feat_ids.pt` in the data directory, and pass `get_image=True`. Reward calculation loads the same small English spaCy model as upstream when needed.

To run several tasks in a thread pool, give each worker its own instance or fork. For any one instance, a single caller should execute `step`, `fork`, and `reset` in sequence.

```python
from concurrent.futures import ThreadPoolExecutor
from web_agent_site import WebShopEnv

def search(env, task):
    env.reset(task)
    return env.step("search[shoes]")

with WebShopEnv(human_goals=True) as first, WebShopEnv(human_goals=True) as second:
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(search, (first, second), (0, 1)))
```

## Gymnasium and reinforcement learning frameworks

The Gymnasium environment ID is `web_agent_site:WebShop-v0`. Use it directly with Stable-Baselines3 (SB3) and `MlpPolicy`, or wrap it with TorchRL’s `GymWrapper`. WebShop installs Gymnasium as a dependency. Install your training framework in the calling project. [Gymnasium environment API](https://gymnasium.farama.org/api/env/) · [Stable-Baselines3 custom environments](https://stable-baselines3.readthedocs.io/en/master/guide/custom_env.html)

```python
import gymnasium as gym

with gym.make("web_agent_site:WebShop-v0", human_goals=True) as env:
    obs, info = env.reset(seed=24, options={"task_id": 0})
    while True:
        action = env.action_space.sample(mask=info["action_mask"])
        obs, reward, terminated, truncated, info = env.step(action)
        if terminated or truncated:
            break
```

- **Actions** are integer indexes into the current page menu. `info["action_commands"][i]` gives the corresponding WebShop command. On the search page, action 0 uses the visible task instruction as the query. To add choices, pass `search_queries=["shoes", "blue running shoes"]` to `gym.make`. Product pages list all clickable buttons and options. The action space size is fixed for a given catalog. `action_mask` marks valid indexes, and selecting an empty slot performs a no-op. To generate arbitrary search strings at each step, use `WebShopEnv.step("search[...]")` directly.
- **Observations** default to a one-dimensional `uint8` array of length 2,048 containing the UTF-8 bytes of the `text_rich` observation. Longer observations keep their first 2,048 bytes, and shorter ones are zero-padded. Set `observation_bytes` to change the length. `info["text"]` always contains the full observation.
- **Episode endings** distinguish a completed purchase (`terminated`) from reaching the step limit (`truncated`). The default limit is 100 steps. Pass `max_episode_steps` to `gym.make` to change it. The constructor’s `seed` defaults to 0 and controls catalog prices and task generation. `reset(seed=...)` controls task sampling for the episode.
- **Parallel environments** can share the catalog and index in one process with Gymnasium’s `SyncVectorEnv` or SB3’s `DummyVecEnv`. When using `AsyncVectorEnv`, set `context="spawn"` under the main program entry point so each subprocess starts its own JVM for Lucene.

PPO accepts the environment returned by `gym.make` directly.

```python
import gymnasium as gym
from stable_baselines3 import PPO

with gym.make("web_agent_site:WebShop-v0") as env:
    model = PPO("MlpPolicy", env, n_steps=32, batch_size=32)
    model.learn(total_timesteps=64)
```

On the 1,000-product catalog, CPython 3.10–3.15 each passed the Gymnasium 1.4.0 environment checker and completed a full-reward purchase. SB3 2.9.2 passed its environment check and ran 32 steps of PPO training with two instances, followed by prediction. TorchRL 0.15.0 passed its specification checks and sampled 8 steps.

## Website and legacy interfaces

```sh
./webshop.sh web --attrs --log
# Open http://127.0.0.1:3000/fixed_0 in your browser.
```

The Flask website uses human-written tasks by default. `--attrs` adds an Attributes button to the product page so you can inspect the attributes in the dataset. `--log` writes trajectories to `user_session_logs/mturk/`. Run `webshop serve --help` for catalog size, port, and other options. To drive a running website with Selenium, install the browser dependencies with `uv sync --locked --extra browser` and import `WebAgentSiteEnv` from `web_agent_site.envs`. Selenium can manage ChromeDriver, or you can pass `driver_path` and `browser_binary` to the environment.

Existing OpenAI Gym 0.26 clients can import `WebAgentTextEnv` from `web_agent_site.envs`, or import the module and call `gym.make("WebAgentTextEnv-v0")`. The browser environment is registered as `WebAgentSiteEnv-v0`. Both legacy entry points retain string actions and the four-tuple `step` interface.

## Benchmarks

On 2026-12-08, both versions ran on the same Linux x86-64 host with 1,000 products, OpenJDK 11, and the same 8 physical CPU cores. This version used CPython 3.10.18. The upstream baseline used commit `64fa2a5` and Conda CPython 3.8.13. Each value is the median of three runs in separate processes.

| First load | Startup to first usable task | Process RSS when ready | Time from ready to first purchase |
| --- | ---: | ---: | ---: |
| This version, existing index | 1.18 s | 175 MiB | 1.26 s |
| Upstream, existing index | 4.51 s | 615 MiB | 0.25 s |
| This version, build index at startup | 2.82 s | 175 MiB | — |

All data and dependencies were local. The runs used the host’s existing file cache. A task was considered ready when the first `reset` completed. This version loads the reward model on the first purchase. Upstream loads it when the environment is imported.

| Execution mode | Instances / threads | Time to add 7 instances | Idle RSS increase | RSS after warmup | Peak RSS during run | Total steps/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| This version, direct construction | 1 | — | — | 252.8 MiB | 272.8 MiB | 123.2 |
| This version, direct construction | 8 | 27 ms | 0.020 MiB | 262.8 MiB | 284.8 MiB | 92.1 |
| This version, fork and reset | 8 | 15 ms | 0.016 MiB | 260.7 MiB | 296.8 MiB | 90.3 |
| Upstream, independent instances | 1 | — | — | 693.7 MiB | 1082.4 MiB | 42.9 |
| Upstream, independent instances | 8 | 2782 ms | 57.520 MiB | 775.1 MiB | 939.9 MiB | 33.8 |
| Upstream, manually shared SimServer | 8 | 55 ms | 0.000 MiB | 711.3 MiB | 1015.6 MiB | 33.9 |

With seed 24, the benchmark used the first 8 distinct human-written tasks. A single instance ran them sequentially. With 8 instances, each ran a different task. The episodes used Lucene search, opened a product, selected options, and checked out. Together they accounted for 392 steps and 64 full-reward purchases. Throughput includes time spent resetting, and counts only `step` calls in the numerator.

Idle memory growth is the difference in process RSS reported by `smaps_rollup` before and after adding instances. Because the allocator can reuse resident memory, the benchmark also measured peak RSS after warmup, including the JVM, page parsing, and reward calculation. Going from 1 to 8 instances raised median peak RSS by about **12 MiB** with direct construction and **24 MiB** with forks. With 8 threads, direct construction achieved **2.7 times** the throughput of independent upstream instances.

## Behavior across Python versions

Testing with uv on Linux x86-64 covered CPython 3.10.18, 3.11.17, 3.12.12, 3.13.17, 3.14.0, and 3.15.1. Python 3.10 uses spaCy 3.3.2 and NumPy 1.26. The other versions use spaCy 3.8.18 and NumPy 2. All versions use the tokenizer and weights from `en_core_web_sm 3.3.0`. The model declares compatibility with spaCy 3.3, so newer spaCy runtimes emit warning `W095` when loading it. [Original model release](https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.3.0)

During the refactor, all six Python versions passed the 26 checks used at the time, covering multiple instances, forks, image features, cache retries, and purchase rewards. A separate Python 3.13 project also installed WebShop with `uv add` and replayed a purchase. With seed 24, all 13 human-written tasks, 6,910 synthetic tasks, and their sampling weights in the 1,000-product catalog matched upstream entry by entry. Each version replayed 18 purchases over 79 actions. Observations, HTML, URLs, completion flags, and reward components matched at every step. To reproduce upstream sampling weights, the code adds floating-point values one at a time in the original order. [Python 3.12 changes to `sum`](https://docs.python.org/3.12/library/functions.html#sum)

The Python 3.13 comparison paired each of the 1,000 products with each of the 13 human-written tasks. Prices, attributes, and selected options were held fixed while the method for extracting nouns from product titles varied. The original model on Python 3.10 supplied the reference values.

| Part-of-speech tagging method | Titles with a different noun sequence / 1,000 | Purchases with a different final reward / 13,000 |
| --- | ---: | ---: |
| spaCy 3.8.18 with original model 3.3.0 | 0 | 0 |
| spaCy 3.8.18 with newer model 3.8.0 | 541 | 159 |
| NLTK perceptron tagger with Treebank tokenization | 765 | 332 |

A separate comparison sampled every 71st product from the full file, for a total of 16,640 titles. Both spaCy runtimes loaded the original model and produced identical ordered noun sequences for every sampled title. These comparisons cover the stated data and trajectories. Exhaustive coverage of every action combination in the full catalog remains unverified.

### Python 3.10 and upstream on the full catalog

On 2026-12-08, the full-catalog test compared this version on CPython 3.10.18 with upstream commit `64fa2a5` on Conda CPython 3.8.13. The SHA-256 digests matched for each of the three full input files. In human-task mode with seed 24, records were serialized individually in environment order. Separate SHA-256 digests matched for the 1,181,430 product records, their prices, and the 12,087 shuffled human-written tasks including their weights. Counting valid product option combinations gave another 11,674,685 synthetic tasks. This run established their count only.

| Full-catalog run | Upstream | This version on Python 3.10 |
| --- | ---: | ---: |
| Import to first usable task | 503.46 s | 135.27 s |
| Peak RSS during startup | 17.79 GiB | 13.58 GiB |
| 32 human-written tasks, 193 steps | 114.21 s | 33.95 s |
| Reward calculation for 384 random product and task pairs | 7.38 s | 10.36 s |

These timings come from one run on a shared host. Each version used its own existing full index and the operating system’s file cache at the time. The replay selected 32 evenly spaced tasks from the shuffled list, including the first and last. For each task, it searched by the target product title, opened the product, viewed Features, returned, selected options, and checked out. All 32 purchases earned full reward. The two versions matched at every step on `text_rich` observations, HTML, URLs, the order of available actions, rewards, and termination flags. Total rewards and their components also matched for the 384 separately sampled pairs. Each index held 1,181,370 documents. For 16 ordinary queries, the top 50 product IDs and Lucene scores matched in order.

### Scope of Python 3.10 compatibility

Compatibility checks use calls that complete successfully in the upstream implementation. The text environment is compared with upstream text mode, and the Flask website with upstream Flask routes. The checks cover instructions, observations (including configured history), URLs, HTML, available actions and their order, rewards, and termination flags. Empty search results, invalid clicks that leave the page unchanged, and zero-reward purchases all count as normal outputs. An exception in this version counts as a difference when upstream returns normally. For calls where upstream itself raises, the exception type, message, and subsequent state are currently outside the acceptance criteria. For example, after `reset(0)` on the full catalog, `search[<a> tongue scraper]` raises `TypeError` in the upstream text simulator because it omits the attribute index. This version returns a results page. The upstream Flask route supplies the attribute index, so its successful response remains part of the comparison.

Fixed-task replays can be reasoned about one action at a time. Start with the same products, prices, goal, session, history window, and random state. If every action from a matching state updates the page number, selected product, options, visits, history, and random state by the same rules and returns the same observation and reward, the equivalence extends to every finite trajectory, including repeated page turns and returns. Sharing product resources and caching parsed pages or title nouns preserve this property when the shared data is read-only during interaction and a cache hit gives the same result as recomputation.

On the test machine, the Anserini JAR, all 8 page templates, and the 26 English model files were byte-for-byte identical across the two installations. Ordinary search still depends on the ranking data and tie ordering in each index. The pages also pass through different Flask/Werkzeug versions, and spaCy 3.3.0 and 3.3.2 perform title tagging. To check reward equivalence, compare the noun sequence for each distinct product title, then check fuzzy matching for attributes and options, price comparisons, and the total reward formula. This gives a more direct check than enumerating every possible product and task pairing.

### Sessions and multiple instances

The upstream text simulator looks up a task by its string session name, including any prefix. On the first use of a name, an integer argument selects the task index and a string argument triggers weighted sampling. Later uses of that name keep the first assigned task. This version follows the same rule. It keeps one name-to-task entry for every explicit or generated name until the instance closes, so memory use grows with the number of distinct names. Forks share the table until one of them writes a new binding. Re-entering a session resets the page, selected options, and action history. Use `fork()` to continue from the current shopping state. With `session_prefix="train_"`, `reset("cart")` creates the full name `train_cart`. Pass `"cart"` again to revisit it.

Each row below starts with a fresh instance, the 1,000-product catalog, and human-written tasks. Upstream calls `random.seed(24)` before construction. This version passes `seed=24` to the constructor.

| Operation | Upstream text environment | This version on Python 3.10 |
| --- | --- | --- |
| Construct with `session=0` and read the current task | Task 11 | Task 0 |
| Omit `session` at construction, then call `reset("0")` followed by `reset(0)` | Tasks 4, 4 | Tasks 4, 4 |
| Omit `session` at construction, then call `reset` with the generated session name | Tasks 11, 11 | Tasks 11, 11 |

The constructor behavior is an intentional difference. The upstream text constructor reads `session` and then calls `reset()` without an argument, overwriting the supplied name with a random one. This version honors an explicit session. To replay a fixed task across versions, omit `session` in both constructors, call `reset(i)` explicitly, and reserve numeric session names for their corresponding tasks. Gymnasium’s `reset(options={"task_id": i})` explicitly selects task `i`, even if that name was previously used as a string. [Upstream text environment constructor](https://github.com/princeton-nlp/WebShop/blob/64fa2a5c15c7daa698b9ac93f5bb5437b634c9bd/web_agent_site/envs/web_agent_text_env.py#L35-L83)

Upstream supports training with multiple environments. By default, its baseline uses 4 training environments sharing one `SimServer`, with prefixes such as `train0_` and `train1_` to keep sessions separate. The policy selects actions for the whole batch, then the training loop calls `step` on each environment in sequence. Random tasks and `search[<r>]` both consume process-wide random numbers. Even on a single thread, an extra random search by B before A acts can therefore change A’s results. [Upstream environment construction](https://github.com/princeton-nlp/WebShop/blob/64fa2a5c15c7daa698b9ac93f5bb5437b634c9bd/baseline_models/train_rl.py#L238-L245) · [Upstream training loop](https://github.com/princeton-nlp/WebShop/blob/64fa2a5c15c7daa698b9ac93f5bb5437b634c9bd/baseline_models/train_rl.py#L85-L104)

This version shares products, tasks, and the search index, and gives each text environment its own random number generator. With A’s initial state and actions fixed, an extra random search by B leaves A’s results unchanged. This makes A’s trajectory independent of thread scheduling. Reproducing one upstream random trajectory requires matching its initial state and prior random draws. Replaying an entire upstream multi-environment training run step by step also requires reproducing the other instances’ draws from the shared stream and their relative order.

To check `fork()`, replay the common prefix in upstream separately for each branch, then compare the actions that follow. One 1,000-product test created two forks from task 0’s product page, keeping the last observation and two actions. One branch opened Features, went back, and purchased. The other returned to search and ran `search[<r>]`. Both branches matched their individual upstream replays at every step. The parent retained the page, available actions, and history from the point where it forked.

## Code layout and original work

| Location | Responsibility |
| --- | --- |
| `web_agent_site/environment.py` | Public environment class, observations, action history, and forks |
| `web_agent_site/resources.py` | Products, tasks, indexes, and image features shared within a process |
| `web_agent_site/simulator.py` | Simulated browser and page transitions |
| `web_agent_site/engine/` | Streaming product loading, index construction and search, task generation, normalization, and scoring |
| `web_agent_site/app.py`, `templates/`, `static/` | Flask routes, original page templates, and static assets |

The original work is *WebShop: Towards Scalable Real-World Web Interaction with Grounded Language Agents* by Yao, Chen, Yang, and Narasimhan. See [LICENSE.md](LICENSE.md) for the license. [Paper](https://arxiv.org/abs/2207.01206) · [Upstream repository](https://github.com/princeton-nlp/WebShop)
