---
name: Banking Knowledge Agent
description: 面向金融知识检索与研究审批的香槟金证据工作台
colors:
  antique-gold: "#805916"
  antique-gold-strong: "#68450b"
  champagne: "#ead6a7"
  paper: "#fcfbf8"
  paper-muted: "#f4f0e7"
  night: "#12110e"
  ink: "#292722"
typography:
  headline:
    fontFamily: "Public Sans, Noto Sans SC, Microsoft YaHei, system-ui, sans-serif"
    fontSize: "clamp(1.65rem, 3vw, 2.25rem)"
    fontWeight: 600
    letterSpacing: "-0.035em"
  body:
    fontFamily: "Public Sans, Noto Sans SC, Microsoft YaHei, system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
  label:
    fontFamily: "Public Sans, Noto Sans SC, Microsoft YaHei, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 500
rounded:
  control: "0.58rem"
  group: "0.65rem"
  glass-surface: "1rem"
spacing:
  compact: "0.35rem"
  standard: "1rem"
  section: "1.5rem"
components:
  mode-selected:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.antique-gold}"
    typography: "{typography.label}"
    rounded: "{rounded.control}"
  glass-surface:
    backgroundColor: "rgba(255, 255, 255, 0.58)"
    textColor: "{colors.ink}"
    rounded: "{rounded.glass-surface}"
---

# Design System: Banking Knowledge Agent

## Overview

**Creative North Star: “The Champagne Evidence Workbench”**

界面像金融分析师在柔和日光下使用的专业工作台：安静、精确、有层次。香槟金承担品牌与交互强调，纸白、暖灰和墨色承担长时间阅读；Web 磨砂玻璃只用于回答、输入和侧栏等需要表达空间层级的位置，不宣称复刻 Apple 原生 Liquid Glass。

- 首页直接进入问答，输入是首要焦点。
- Deep Research 与检索模式始终可见且由用户显式选择。
- 暖色连续画布、紧凑侧栏、克制的香槟金环境光。
- 回答使用半透明玻璃表面，数据与引用仍优先于装饰。

## Colors

古金色用于选择、焦点、链接、品牌标和主要动作；浅色模式使用较深的 `#805916` / `#68450b`，避免亮黄色文字在白底上失去可读性。深色模式使用 `#d7ad59` 一类较亮金色。绿色、黄色和红色只表达成功、风险与错误。

**The One Accent Rule.** 同一视口只允许金色作为常规品牌强调色；不提供任意主色切换，防止产品身份和对比度漂移。

## Typography

Public Sans 配合 Noto Sans SC、Microsoft YaHei 回退。标题采用紧凑中等字重；正文保持舒适行高与受控行宽；延迟、百分比、Hit Rate 和金融指标启用等宽数字。全局显示设置提供紧凑、标准和大字三级字号，并持久化到浏览器。

## Layout

桌面端由约 248–272px 可折叠侧栏和连续内容画布组成，问答阅读宽度约 760–860px。首页内容位于视觉中心，输入框是最大交互对象。640px 以下侧栏转为抽屉，回答模式独占一行，附件、检索和发送位于下一行；390px 宽度不得横向溢出。

## Elevation & Depth

画布使用低对比香槟金径向环境光。输入框和助手回答使用半透明叠层、20–22px 背景模糊、轻微饱和度、内侧顶光和柔和环境阴影；浏览器不支持 `backdrop-filter` 或用户要求降低透明度时自动回退为暖纸白实色。普通列表与静态内容保持平面。

**Glass With Purpose.** 玻璃材质只表达当前回答、当前输入和导航层级，不能演变成每个模块都有独立玻璃卡片的卡片墙。

## Shapes

按钮和小控件使用约 8–10px 圆角，组合控件约 10px，回答和输入玻璃表面约 16px。胶囊形只用于双选模式和小型状态。

## Components

### Workspace Composer

主输入、附件、回答模式、检索模式和发送动作组成同一磨砂表面。普通问答与 Deep Research 是同级显式选择；混合、向量和关键词检索保持可见。

### Assistant Answer Glass

助手回答使用半透明暖白叠层、细白高光边线与低强度金色环境阴影。正文始终使用高对比墨色；Hit Rate、引用和操作按钮仍保持自己的信息层级。用户问题不使用同等玻璃重量，避免双方争夺视觉焦点。

### Navigation and Settings

侧栏使用轻度磨砂暖灰，当前项以浅背景和古金文字表达。显示设置与明暗主题切换保持独立；用户菜单不允许任意修改品牌主色。

### Research Plan and Agent Trace

计划审批遵循“目标—状态—任务—审批”的单向阅读顺序。预算、并行度和来源只在状态区出现一次；任务使用带序号的连续列表而不是嵌套卡片，展开计划工具、产物和证据检查。右上角 Agent 轨迹使用轻量 Popover，常态仅显示当前环节，展开后再展示完整步骤或 Research 子任务，避免占用回答正文宽度。

## Do's and Don'ts

- **Do** 把模式、权限状态、来源和引用放在用户做决定的位置附近。
- **Do** 在浅色、深色、390px 与常见桌面宽度检查对比度和溢出。
- **Do** 为 reduced-motion、reduced-transparency 和无模糊支持提供静态回退。
- **Don't** 把 Deep Research 藏在附件或更多菜单里。
- **Don't** 使用蓝色品牌残留、彩色卡片墙、霓虹发光或装饰性玻璃。
- **Don't** 用 Hit Rate 暗示答案正确率；它只表示知识源检索覆盖。
