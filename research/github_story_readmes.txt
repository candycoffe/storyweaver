
===== liangdabiao/Seedance2-Storyboard-Generator (master/README.md) =====
# AI 视频制作工作流

基于  Skill + Seedance 2.0 的完整 AI 视频制作流程，专注于将小说、故事转化为多集视频系列。 在codex/workbuddy等agent直接命令使用则可以。

安装方法： 命令 codex/workbuddy等agent 直接安装这个skill：https://github.com/liangdabiao/Seedance2-Storyboard-Generator

我推荐同时安装 即梦cli:https://jimeng.jianying.com/ai-tool/install?from_page=explore , 这结合起来就可以随心所欲，vibe video，说话就可以生成和编辑视频！例如：

> 利用 Seedance skill 制作 短视频， 故事为： 孟母三迁， 而生图生视频直接使用 即梦cli

> 请利用 edge-tts 给短视频配上旁边，通俗易懂

> 第三段视频和第四段需要增加一个过渡连接的视频

> 30秒的镜头不对，修改为长镜头


本项目参考学习了： 《用 Seedance 2.0 做了 20 集水墨漫剧，聊聊真实体验》北极的树 闲话AI ，感谢作者。

新版本来了！真人短剧版： https://github.com/liangdabiao/seedance-storyboard-generator-realman

本项目升级DeepSeek Harness工作台：https://github.com/liangdabiao/dsh-seedance-studio

同时基于本项目，我再制作几个风格版本给大家试试：

上美影风格： https://github.com/liangdabiao/smy-seedance-storyboard

乐高大电影风格： https://github.com/liangdabiao/lego-cinematic-remix

如果想不需要付费seedance这些，也能够生成免费的视频，我推荐我这个：  https://github.com/liangdabiao/whiteboard-teacher-video

用AI声音克隆 + 视频生成模型， 真人视频和语音。 用AI一键生成 数字人播报视频，甚至连口型和表情都极其逼真: 
https://github.com/liangdabiao/digital-human-koubo

项目首发于linux.do社区，感谢佬友认同： https://linux.do/t/topic/1619920



## 项目简介

本项目提供了一套完整的 AI 视频制作工作流，通过三件套工具实现从故事到成片的自动化生产：

- **Claude Code/Codex/workbuddy等** - 剧本创作与分镜脚本生成
- **GPT-Image-2、Seedream 、Nana Banana Pro 等** - 角色、场景、道具素材图生成(可选其他生图ai)
- **Seedance 2.0** - 视频生成与延长

## 工作流程

```
构思主题 → 写剧本 → 生成素材描述 → 生图 → 写分镜脚本 → 逐集生成视频
```

### 详细步骤

1. **剧本创作** - 将源材料改编为四幕结构剧本（起承转合）
2. **素材规划** - 创建编号的角色(C)、场景(S)、道具(P)生成提示词
3. **图像生成** - 使用 GPT-Image-2、Seedream 、Nana Banana Pro 等 生成统一风格的视觉素材
4. **分镜脚本** - 生成 Seedance 2.0 时间轴格式提示词
5. **视频生成** - 使用视频延长功能实现各集无缝衔接

## 项目结构

```
写剧本和分镜/
├── .claude/skills/seedance-storyboard-generator/  # 视频脚本生成技能
├── docs/                           # 文档和参考资料
│   ├── 剧本和分镜.md                 # 主要工作流文档
│   ├── 流程.md                      # 流程概述
│   ├── structured-prompt.md        # Seedance 2.0 提示词手册
│   └── 即梦 Seedance 2.0 使用手册.docx  # 官方平台手册
├── 林冲项目/                        # 示例项目：林冲
│   ├── 林教头风雪山神庙_剧本.md     # 完整剧本
│   ├── 林教头风雪山神庙_素材清单.md # 素材生成提示词
│   ├── 林教头风雪山神庙_E0X_分镜.md # 各集分镜脚本
│   └── 使用指南.md                  # 项目使用指南
├── 聂风项目/                        # 示例项目：聂风
├── 项链项目/                        # 示例项目：项链
└── 素材/                            # 生成的图片素材
```

## 文件命名规范

| 文件类型 | 命名格式 | 说明 |
|---------|---------|------|
| 剧本 | `[标题]_剧本.md` | 完整四幕结构剧本 |
| 素材清单 | `[标题]_素材清单.md` | 编号的素材生成提示词 |
| 分镜脚本 | `[标题]_E[集数]_分镜.md` | 单集分镜脚本 |

## 素材编号规范

| 前缀 | 编号范围 | 类型 | 示例 |
|------|---------|------|------|
| C | C01-C99 | 角色

===== weike-zhang/ai-novel-studio (master/README.md) =====
# AI Novel Studio · AI 小说创作台

An AI novel generation platform with world building, interactive choices, and persistent character state.

[简体中文](README.zh-CN.md) · [Architecture](docs/architecture.md) · [Run the web app](docs/development.md)

AI Novel Studio is an AI interactive fiction application built with Next.js and Go. Create a world, start a private journey, and choose what happens next. The server checks a model's proposed changes before committing them to the story.

For developers building narrative games or stateful AI applications, the useful part is the boundary between generated prose and stored facts: a model can propose an action, but it cannot rename an established character through a state patch.

## See a valid turn commit and an invalid change fail

With Go 1.26 or newer, from the repository root:

```sh
cd services/server
go run ./cmd/demo
```

The demo uses the actual story engine with an in-memory repository and a deterministic fake provider. It needs no API key, database or Docker. Go may download module metadata on first use.

It commits a harbor scene, attempts to change a character's name, then checks that the rejected proposal leaves the committed version intact. This demonstrates validation behavior; it does not measure a real model's storytelling quality.

## What is included

| Part | What you can inspect |
| --- | --- |
| Web application | World discovery, authoring, private journeys, account flows and task progress |
| Story engine | Frozen world snapshots, committed context, character and scene validation |
| Go API and worker | Queued generation, model proposals, validation and transactional persistence |
| Data and contracts | MySQL migrations, synthetic development data and an OpenAPI client |
| Model integration | OpenAI-compatible requests, configurable endpoints and fallback handling |

The public edition includes synthetic development content. It excludes the hosted site's catalog, original cover artwork, user data and production configuration. Payment-related code does not establish a live payment integration.

## How a turn reaches the story

```mermaid
flowchart LR
  A[Player action] --> B[API and task reservation]
  B --> C[Outbox and RabbitMQ]
  C --> D[Go worker]
  S[Frozen world and committed state] --> D
  D --> E[Model proposal]
  E --> V[Validation]
  V --> T[MySQL transaction]
  T --> U[Web task progress]
```

The [architecture guide](docs/architecture.md) connects each decision to its implementation and t

===== mhgolkar/Arrow (master/readme.md) =====
<img src="./icon.svg" style="width: 64px; height: auto; display: block; margin-bottom: 1rem;" alt="">

Arrow
=====

***The Game Narrative Design Tool***

[Download](#download) | [Integration](#runtime--integration) | [Web App](#web-app) | [Guides](#guides)

Arrow is the free, open-source and feature-rich tool for
*game narrative* design, *text-adventure* development,
and creation of *interactive nonlinear storytelling* documents.

![Arrow's Overall Look][arrow-screenshot]

Notable Features:

+ Free as in Freedom
+ 100% Visual Development
+ Advanced Node System
+ VCS-Friendly Save Files
+ Support for Distributed Workflows
+ One-Click Playable Export (HTML)
+ CSV (I18n) Export
+ Unicode (with RTL, CJK and CTL) Support
+ Continuum Safety

Arrow supports a rich palette of features, from scenes and macros, to variables and characters.
It also comes with built-in common node types, providing logic, interactive navigation, random data generation,
state management, and more.

> Check out [Guides](#guides) for detailed information.


## Download

Arrow prebuilt executables are available to download from the archive of [releases].

Following links are to the *fairly stable most recent* versions:

+ Linux (X11) [x86_64 (64-bit)][linux-x11-x86-64-latest]
+ Windows [64-bit][win-64-latest]

> For other platforms and architectures, or to take advantage of the latest features in the main branch
> consider [building or running Arrow from source][wiki-build-from-source].


## Web App

Arrow is also available as a [Progressive Web App][web-app].

The app tries to provide the core features on a par with the most recent downloadable releases.  
The most critical difference is that ***it stores project data and configurations in your browser***.  
Additional import & export conveniences are available to ease working with file-system of your device.

> **Note!**  
> Due to the nature of browsers, **certain features may be limited or not available in web app** versions.  
> We *highly recommend prioritizing use of Arrow for desktop (OS platforms)* whenever possible.  
> Currently known limited features on browsers include:
> loading fonts from the user's system (affecting Unicode support), window management conveniences and incremental exports.  

> PWA version requires your browser to have `WebGl` and `Canvas` element support,
> available `Web-Storage`, and `Java-Script` enabled (which any *modern browser* does by default).

> The experience is optimized for medium-large screens