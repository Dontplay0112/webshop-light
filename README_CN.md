# WebShop

[English version](README.md)

WebShop 是一个购物任务环境。智能体根据自然语言指令搜索商品、翻页、查看详情、选择规格并购买。购买时，环境根据商品类型、属性、选项和价格计算奖励。进程内的 `WebShopEnv` 提供完整交互，也可以启动原有 Flask 网站供浏览器访问。

## 安装和数据

在 Linux x86-64 上安装 uv 和 Java 11+。项目支持 CPython 3.10–3.15，默认选择 3.10。[性能实测](#性能实测) · [跨版本行为对照](#跨版本行为对照)

在仓库根目录运行 `./webshop.sh setup`。它通过 uv 安装锁定的依赖，检查本地数据，准备搜索索引和奖励模型。数据默认从仓库的 `data/` 读取，也可以指定已有目录：

```sh
export WEBSHOP_DATA_DIR=/data/hxx/dataset/webshop
./webshop.sh setup
```

| 命令 | 用途 |
| --- | --- |
| `./webshop.sh install` | 只安装 Python 环境。可传入 uv 的安装选项，例如 `--extra browser` |
| `./webshop.sh text` | 进入文本交互，默认从千商品集随机抽取合成任务 |
| `./webshop.sh web` | 启动网页，打开 `http://127.0.0.1:3000/fixed_0` 进入人工任务 0 |

例如，用固定种子体验购买蓝色牙刷的人工任务：

```sh
./webshop.sh text --human-goals --task 0 --seed 24
```

在 `webshop>` 下依次输入 `search[blue toothbrushes]`、`click[b09mw563kn]`、`click[blue]`、`click[buy now]`。每步会显示可用动作和奖励，购买后退出，也可输入 `quit` 提前退出。默认终端视图隐藏 `[button]` 标记以便阅读，`--view text_rich` 显示智能体收到的完整标记，`--view text` 显示以 `[SEP]` 分隔的文字。文本入口也可直接通过 `uv run webshop text` 调用。

要让安装、准备和启动都使用同一个高版本 Python，可以在当前终端设置 `UV_PYTHON`。例如使用 Python 3.13：

```sh
export UV_PYTHON=3.13
./webshop.sh setup
./webshop.sh web
```

在自己的 uv 项目中，可以用 `uv add /path/to/webshop-light` 安装，然后直接导入 `WebShopEnv`。调用方的 `requires-python` 应落在本项目支持的范围内，商品数据目录可通过 `WEBSHOP_DATA_DIR` 指定。

默认使用千商品集。全量数据先用 `./webshop.sh setup --size all` 准备，再用 `./webshop.sh text --size all` 或 `./webshop.sh web --size all` 启动。三个命令均可通过 `--data-dir` 选择数据目录。各文件的用途如下。

| 内容 | 千商品集 | 全量数据 |
| --- | --- | --- |
| 商品、价格区间、图片链接和可选规格 | items_shuffle_1000.json | items_shuffle.json |
| 商品属性和合成任务 | items_ins_v2_1000.json | items_ins_v2.json |
| 人工指令和目标规格 | items_human_ins.json | 同一文件 |

第一次普通搜索需要 Lucene 索引。`prepare` 可以提前构建，直接创建环境也会按需构建。Anserini 0.14.3 来自 Maven Central，与原版 Pyserini 0.17 的 Java 后端一致。JAR 和索引缓存在 `~/.cache/webshop`，可以通过 `WEBSHOP_CACHE_DIR` 改到大容量磁盘。构建全量索引时需预留数 GB 临时空间。全量运行还需足够内存容纳解码后的商品和任务。多个进程可复用磁盘索引。

已有安装可以通过 `index_dir="/path/to/indexes"` 使用对应数据规模的旧索引，也可以将 `WEBSHOP_ANSERINI_JAR` 指向原版的 `anserini-0.14.3-fatjar.jar`。Python 3.10 随依赖安装原版英语奖励模型。3.11–3.15 在 `prepare` 或首次购买时从 spaCy 官方发布页下载约 12 MiB 的同一份模型，经 SHA-256 校验后解包到 `WEBSHOP_CACHE_DIR` 下的 `en_core_web_sm-3.3.0/`。准备完成后，所有版本都可离线运行。离线部署可复制已准备的模型目录。

如果需要从 Google Drive 补齐文件，可运行以下命令。下载先写临时文件，完整解析 JSON 后才移入数据目录。网络失败或文件损坏会返回非零状态，并提示切换到本地数据目录。重新运行会复用已经成功的文件。

```sh
./webshop.sh setup --size small --download
```

## Python 调用与内存分支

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
    # 原实例仍在商品页，可以选择其他操作。
    observation, reward, done, info = env.step("click[features]")
```

- `WebShopEnv(session=0)` 直接从任务 0 启动。`reset()` 生成会话名并按原版任务权重分配任务。调用 `reset(i)` 时，若会话名 `str(i)` 尚未使用，则选择任务 `i`（编号从 0 开始）。再次使用同名会话会保留首次分配的任务，重新从搜索首页开始。整数 `0` 与字符串 `"0"` 使用同一会话名。[会话选择示例](#会话选择与多实例)
- 默认使用合成任务。传入 `human_goals=True` 使用人工任务。千商品集有 6,910 个合成任务和 13 个人工任务。全量模式通过 `size="all"` 选择。
- `step(action)` 保留原版四元组接口，`reset()` 返回二元组。`observation_mode` 支持 `html`、`text`、`text_rich` 和 `url`。通过 `get_available_actions()` 获取当前页可点的按钮、商品和规格。
- `fork()` 可在搜索页、详情页、选好规格后或购买后调用。子实例继承页面、任务、选项、访问记录、配置的历史窗口和随机数状态。父子可以独立执行、重置、关闭或再次分支，整个操作在内存中完成。
- 同一进程内，相同商品路径、商品数量限制、任务类型、索引路径及价格生成种子的实例会复用商品、价格、任务列表和 Lucene 搜索器。每个实例拥有独立会话。`seed` 控制商品价格及任务价格条件的生成，`reset(seed=...)` 可以重设该实例后续采样的随机状态。
- 商品图片特征按需加载。安装 `images` 可选依赖，将 `feat_conv.pt` 和 `feat_ids.pt` 放在数据目录，并传入 `get_image=True`。奖励计算按需加载原版使用的 spaCy 英语小模型。

多个任务可在同一个线程池中运行。每个工作线程操作自己的实例，或在分叉后分别操作自己的分支。一个实例应由一个调用方依次执行 `step`、`fork` 和 `reset`。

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

## Gymnasium 与强化学习框架

Gymnasium 入口为 `web_agent_site:WebShop-v0`，可直接交给 Stable-Baselines3 的 `MlpPolicy`，也可用 TorchRL 的 `GymWrapper` 包装。Gymnasium 随环境安装。训练框架由调用项目选择。[Gymnasium 接口](https://gymnasium.farama.org/api/env/) · [Stable-Baselines3 自定义环境](https://stable-baselines3.readthedocs.io/en/master/guide/custom_env.html)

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

- **动作**是当前页面菜单的整数下标，`info["action_commands"][i]` 给出对应的 WebShop 命令。搜索页的动作 0 使用可见任务指令作为关键词，也可以在 `gym.make` 时传入 `search_queries=["shoes", "blue running shoes"]` 增加候选词。商品页列出所有可点击按钮及规格。动作空间大小按商品集固定，`action_mask` 标出当前有效下标，选中空位会执行一次空操作。需要在每一步自由生成搜索字符串时，可直接使用上文的 `WebShopEnv.step("search[...]")`。
- **观察**默认是长度 2,048 的一维 `uint8` 数组，取 `text_rich` 观察的 UTF-8 字节，超长取前缀，短文本补零。`observation_bytes` 可调整长度，`info["text"]` 始终保留完整观察。
- **结束条件**区分购买完成（`terminated`）和达到步数上限（`truncated`）。默认上限为 100 步，可在 `gym.make` 时传入 `max_episode_steps`。构造参数 `seed` 默认取 0，用于生成目录中的价格和任务，`reset(seed=...)` 控制本次任务采样。
- **并行**时，Gymnasium 的 `SyncVectorEnv` 和 SB3 的 `DummyVecEnv` 可以在进程内共享商品与索引。使用 `AsyncVectorEnv` 时在主程序入口内设置 `context="spawn"`，各子进程独立启动 Lucene 所需的 JVM。

PPO 可以直接接收 `gym.make` 返回的环境。

```python
import gymnasium as gym
from stable_baselines3 import PPO

with gym.make("web_agent_site:WebShop-v0") as env:
    model = PPO("MlpPolicy", env, n_steps=32, batch_size=32)
    model.learn(total_timesteps=64)
```

在千商品集上，CPython 3.10–3.15 均通过 Gymnasium 1.4.0 的环境检查并完成一次满分购买。SB3 2.9.2 通过环境检查，用两个实例完成 32 步 PPO 训练和预测。TorchRL 0.15.0 通过规格检查并采样了 8 步。

## 网站与旧接口

```sh
./webshop.sh web --attrs --log
# 在浏览器访问 http://127.0.0.1:3000/fixed_0
```

Flask 网站默认使用人工任务。`--attrs` 在商品详情页显示 Attributes 按钮，打开后可查看数据集里已有的商品属性。`--log` 将轨迹写入 `user_session_logs/mturk/`。`webshop serve --help` 可查看数据规模、端口等参数。要通过 Selenium 驱动已启动的网站，可用 `uv sync --locked --extra browser` 安装浏览器依赖，再从 `web_agent_site.envs` 导入 `WebAgentSiteEnv`。Selenium 可管理 ChromeDriver，也可向该类传入 `driver_path` 和 `browser_binary`。

使用 OpenAI Gym 0.26 的旧调用方可从 `web_agent_site.envs` 导入 `WebAgentTextEnv`，或在导入该模块后调用 `gym.make("WebAgentTextEnv-v0")`。浏览器环境的注册名是 `WebAgentSiteEnv-v0`。这两个旧入口保留原来的字符串动作和四元组 `step` 接口。

## 性能实测

2026-12-08，在同一台 Linux x86-64 主机上使用 1,000 件商品、OpenJDK 11 和同一组 8 个物理核。新版使用 CPython 3.10.18，原版使用提交 `64fa2a5` 的 Conda CPython 3.8.13。各项均取三次独立进程测量的中位数。

| 首次加载 | 从启动到首个任务可操作 | 就绪时进程 RSS | 就绪后首次完成购买 |
| --- | ---: | ---: | ---: |
| 新版，已有索引 | 1.18 s | 175 MiB | 1.26 s |
| 原版，已有索引 | 4.51 s | 615 MiB | 0.25 s |
| 新版，现场构建索引 | 2.82 s | 175 MiB | — |

数据和依赖都在本地，系统文件缓存沿用主机状态。首个任务可操作以首次 `reset` 完成为准。新版在首次购买时加载评分模型，原版在导入环境时加载。

| 并发方式 | 实例 / 线程 | 增建 7 个实例耗时 | 增建时空闲 RSS 增量 | 预热后 RSS | 运行峰值 RSS | 总步数 / 秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 新版直接创建 | 1 | — | — | 252.8 MiB | 272.8 MiB | 123.2 |
| 新版直接创建 | 8 | 27 ms | 0.020 MiB | 262.8 MiB | 284.8 MiB | 92.1 |
| 新版 fork 后重置任务 | 8 | 15 ms | 0.016 MiB | 260.7 MiB | 296.8 MiB | 90.3 |
| 原版独立创建 | 1 | — | — | 693.7 MiB | 1082.4 MiB | 42.9 |
| 原版独立创建 | 8 | 2782 ms | 57.520 MiB | 775.1 MiB | 939.9 MiB | 33.8 |
| 原版手动共享 SimServer | 8 | 55 ms | 0.000 MiB | 711.3 MiB | 1015.6 MiB | 33.9 |

取前 8 个不同人工任务，种子为 24。单实例依次执行，8 个实例各跑一个任务。每轮通过 Lucene 搜索、查看详情、选择规格并购买，共 392 步、64 次满分购买。吞吐量计时包含重置，分子只计 `step`。

空闲增量取同一进程增建实例前后 `smaps_rollup` 的 RSS 差。分配器可以复用已驻留内存，因此还测了预热后的运行峰值，包含 JVM、页面解析和奖励计算。从 1 个新版实例增加到 8 个，直接创建和 fork 的峰值中位数分别增加约 **12 MiB** 和 **24 MiB**。8 线程下直接创建的吞吐量是原版独立创建的 **2.7 倍**。

## 跨版本行为对照

在 Linux x86-64 上用 uv 分别验证了 CPython 3.10.18、3.11.17、3.12.12、3.13.17、3.14.0、3.15.1。3.10 使用 spaCy 3.3.2 和 NumPy 1.26，其余版本使用 spaCy 3.8.18 和 NumPy 2。各版均保留 `en_core_web_sm 3.3.0` 的分词器和权重。该模型上游声明适配 spaCy 3.3，新运行库加载时会提示 `W095`。[原模型发布说明](https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.3.0)

六个版本在重构验证时均通过当时的 26 项检查，涵盖多实例、fork、图片特征、缓存重试与购买奖励。独立 Python 3.13 项目通过 `uv add` 安装后也完成了购买回放。用种子 24 对照原版，千商品集的 13 个人工任务、6,910 个合成任务及采样权重逐项一致。各版回放 18 笔购买、79 次动作，逐步观察、HTML、URL、完成标志和奖励分项均一致。为复现原采样权重，浮点计算按原顺序逐项累加。[Python 3.12 求和行为](https://docs.python.org/3.12/library/functions.html#sum)

在 Python 3.13 上，将 1,000 件商品与 13 个人工任务逐一配对，固定价格、属性和购买规格，只更换提取标题名词的方式。参照值来自 Python 3.10 上的原模型。

| 词性标注方案 | 名词序列改变的标题 / 1,000 | 最终奖励改变的购买 / 13,000 |
| --- | ---: | ---: |
| spaCy 3.8.18 加原模型 3.3.0 | 0 | 0 |
| spaCy 3.8.18 加新模型 3.8.0 | 541 | 159 |
| NLTK 感知机标注器加 Treebank 分词 | 765 | 332 |

另从全量文件每 71 件抽一个标题，共 16,640 个。新旧运行库加载原模型得到的有序名词序列逐个一致。以上结论覆盖实测数据和动作轨迹，全量商品的所有动作组合尚未穷举。

### Python 3.10 与原版的全量数据试验

2026-12-08，用新版 CPython 3.10.18 对照原版 `64fa2a5` 的 Conda CPython 3.8.13。两边三份全量输入文件的 SHA-256 分别相同。设种子为 24，使用人工任务模式，按环境顺序逐条编码后计算 SHA-256。两边的 1,181,430 条商品记录、对应价格、打乱后的 12,087 个人工任务（含权重）三项摘要分别一致。按全量商品的有效规格组合计数，另有 11,674,685 个合成任务，本次只统计其数量。

| 全量数据试跑 | 原版 | Python 3.10 新版 |
| --- | ---: | ---: |
| 从导入到首次可操作 | 503.46 s | 135.27 s |
| 启动阶段峰值 RSS | 17.79 GiB | 13.58 GiB |
| 32 个人工任务，共 193 步 | 114.21 s | 33.95 s |
| 384 个随机商品与人工任务配对的奖励计算 | 7.38 s | 10.36 s |

这是共享主机上的单次计时，使用各自已有的全量索引，沿用当时的操作系统文件缓存。回放从打乱后的任务列表首尾之间等距取 32 个任务，以目标商品标题搜索，进入详情、查看 Features、返回、选规格并购买。32 笔购买均得满分，逐步比较的 `text_rich` 观察、HTML、URL、可用动作顺序、奖励和终止标志均一致。另抽的 384 个配对，其总奖励和奖励分项也一致。两个索引各含 1,181,370 篇文档，16 个普通查询各自的前 50 名商品 ID 和 Lucene 分数一致。

### Python 3.10 的行为一致性边界

验收以原版能正常完成的调用为准，文本环境与原版文本环境比较，Flask 网页与原版网页比较。比较项包括任务指令、观察（含配置的历史）、URL、HTML、可用动作及顺序、奖励和终止标志。空搜索结果、无效点击后的原地返回、零分购买都是正常输出。原版能返回而新版抛异常也计为差异。对于原版自身抛异常的调用，暂不要求复现异常类型、消息或后续状态。例如，全量文本环境在 `reset(0)` 后执行 `search[<a> tongue scraper]`，原版因漏传属性索引而抛出 `TypeError`，新版返回搜索结果页。原版 Flask 路由会传入属性索引，其正常返回仍参与比较。

固定任务回放可以按动作逐步推导。起点需要对齐商品、价格、目标、会话、历史窗口和随机状态。若从相同状态执行任一动作，两版都按相同规则更新页码、已选商品、规格、访问记录、历史和随机状态，并返回相同的观察和奖励，那么结论便适用于任意长度的有限轨迹，包括反复翻页和返回。共享商品资源、缓存页面解析和缓存标题名词都允许保持这种一致性，前提是共享数据在交互中只读、缓存命中给出与重新计算相同的结果。

本机两版的 Anserini JAR、8 个页面模板和英语模型的 26 个文件分别逐字节一致。普通搜索仍需核对各自索引中参与排序的数据及同分顺序，页面还经过不同版本的 Flask/Werkzeug，标题词性标注分别由 spaCy 3.3.0 和 3.3.2 执行。验证奖励时可以先逐一比对每个不同商品标题的名词序列，再核对属性与规格的模糊匹配、价格比较及总分公式。这比穷举每个商品与每个任务的购买组合更直接。

### 会话选择与多实例

原版文本模拟器按字符串会话名（含可选前缀）查找任务。第一次遇到该名字时，整数参数指定任务编号，字符串参数触发按权重采样。此后只要名字相同就沿用第一次分配的任务。新版采用这一规则，每个显式传入或自动生成的名字保留一条“会话名 → 任务编号”记录，直到实例关闭。内存开销随不同名字的数量增长。分支先共享这张表，在一方写入新绑定时才复制。重新进入会话会重置页面、所选规格和动作历史。继续当前购物进度可用 `fork()`。配置 `session_prefix="train_"` 时，调用 `reset("cart")` 对应的完整名字为 `train_cart`，重访时仍传 `"cart"`。

以下结果使用千商品集和人工任务，原版构造前调用 `random.seed(24)`，新版构造时传 `seed=24`。每行从全新实例开始。

| 操作 | 原版文本环境 | Python 3.10 新版 |
| --- | --- | --- |
| 构造时传 `session=0`，直接读当前任务 | 进入任务 11 | 进入任务 0 |
| 构造时省略 `session`，依次 `reset("0")`、`reset(0)` | 4、4 | 4、4 |
| 构造时省略 `session`，用自动生成的会话名再次 `reset` | 11、11 | 11、11 |

构造器是刻意保留的差异。原版文本构造器读取 `session` 后调用无参 `reset()`，传入的值随即被随机名字覆盖。新版让显式参数生效。做跨版本固定任务回放时，可以在两边构造时省略 `session`，随后显式 `reset(i)`，并为数字会话名保留对应任务。Gymnasium 的 `reset(options={"task_id": i})` 明确指定任务编号，即使此前使用过同名字符串，也会进入任务 `i`。[上游文本构造与重置](https://github.com/princeton-nlp/WebShop/blob/64fa2a5c15c7daa698b9ac93f5bb5437b634c9bd/web_agent_site/envs/web_agent_text_env.py#L35-L83)

原版已有多环境训练。上游基线默认使用 4 个训练环境，共用一个 `SimServer`，以 `train0_`、`train1_` 等前缀隔离会话。策略一次为整批环境选动作，训练循环再依次调用各环境的 `step`。随机任务和 `search[<r>]` 都消耗进程级随机数，所以即使在单线程中，只要 B 在 A 前面多执行一次随机搜索，A 的结果也可能改变。[上游环境创建](https://github.com/princeton-nlp/WebShop/blob/64fa2a5c15c7daa698b9ac93f5bb5437b634c9bd/baseline_models/train_rl.py#L238-L245) · [上游训练循环](https://github.com/princeton-nlp/WebShop/blob/64fa2a5c15c7daa698b9ac93f5bb5437b634c9bd/baseline_models/train_rl.py#L85-L104)

新版共享商品、任务表和搜索索引，每个文本实例有自己的随机数状态。固定 A 的初始状态和动作序列，B 多执行一次随机搜索，A 仍得到相同结果。这让线程调度顺序不会改变 A 的购物轨迹。复现原版单条随机轨迹需要对齐初始状态和此前消耗的随机数。逐步复现原版多环境训练时，还需重现其他实例对同一随机数流的消耗及其先后顺序。

对 `fork()`，可以让原版从同一起点分别重放到分叉处，再比较每条后续轨迹。千商品集的一次对照从任务 0 的商品详情页生成两个分支，保留最近一次观察和两次动作。一个分支查看 Features、返回并购买，另一个回到搜索页执行 `search[<r>]`。两条分支的逐步输出均与原版独立重放一致，父实例的页面、可用动作及历史保持在分叉处。

## 代码与原始工作

| 位置 | 职责 |
| --- | --- |
| `web_agent_site/environment.py` | 对外环境类、观察、动作历史和分支 |
| `web_agent_site/resources.py` | 同进程复用的商品、任务、索引和图片特征 |
| `web_agent_site/simulator.py` | 模拟浏览器及页面状态转换 |
| `web_agent_site/engine/` | 流式读取商品、构建及查询索引、生成任务、归一化和评分 |
| `web_agent_site/app.py`、`templates/`、`static/` | Flask 路由、原始页面模板和静态资源 |

原始工作为 Yao、Chen、Yang 和 Narasimhan 的 *WebShop: Towards Scalable Real-World Web Interaction with Grounded Language Agents*。许可见仓库中的 LICENSE.md。[论文](https://arxiv.org/abs/2207.01206) · [上游仓库](https://github.com/princeton-nlp/WebShop)
