# 生图翻译器 1.1

将中文画面描述和本次补充翻译成英文，并从本地词库选出可用于生图的标签。支持忠实翻译、理解翻译和标签检索。

## 使用方法

1. 在仓库页面点 **Code → Download ZIP**，然后完整解压到可写的本地目录。支持 Windows 10/11 x64。
2. 双击 **启动翻译器.cmd**。第一次需要联网获取便携 Python、两份标签词表并建立本地索引。下次从同一个目录启动时会直接使用缓存。
3. 按命令窗口提示填入 API URL 和 Key。使用 DeepSeek 官方接口时，URL 可按回车使用默认值。其他服务填 OpenAI 兼容的基础地址或完整的 `/chat/completions` 地址。
4. 根据提示确认模型，浏览器会自动打开本地翻译器。关闭命令窗口即可退出。

API Key 输入时不显示，只保留在本次运行的进程中。点击翻译时，输入和相关标签候选会发送给你填写的 API。

## 更新

将代码改动提交到 GitHub 的 `main` 分支后，**Code → Download ZIP** 会直接提供更新后的文件。使用 Git 的用户也可以在原目录 `git pull`，沿用已下载的运行时和词库。

`app/` 存放网页、服务和标签检索代码，`scripts/` 存放首次启动准备脚本。

## 词库和运行时

首次启动从上游获取与 1.1 分享包一致的词表内容，校验后在本机生成 SQLite 索引。运行时、词库和生成的缓存保存在解压目录内。

- [DanbooruSearchOnline](https://github.com/SuzumiyaAkizuki/DanbooruSearchOnline) 提供中文标签和 Wiki 释义。启动脚本下载固定提交中的数据。
- [ComfyUI-Danbooru-RAG-Tags v1.0.0](https://github.com/aerince/ComfyUI-Danbooru-RAG-Tags/releases/tag/v1.0.0) 提供补充词条。启动脚本只下载 ZIP 中的标签表。[上游第三方声明](https://github.com/aerince/ComfyUI-Danbooru-RAG-Tags/blob/v1.0.0/danbooru_rag/THIRD_PARTY.md)
- [Python 3.14.10 Windows x64 嵌入式运行时](https://www.python.org/downloads/release/python-31410/) 来自 Python 官网，许可随官方下载包提供。
