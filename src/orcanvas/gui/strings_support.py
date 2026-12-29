"""Texts of the error report, the graphics page and the notice about new versions."""

from __future__ import annotations

EXTRA: dict[str, dict[str, str]] = {
    "zh_CN": {
        "error_report.title": "程序出错",
        "error_report.intro": "Orcanvas 刚才遇到了一个意外错误，刚才的操作可能没有完成。程序还可以继续用，"
                              "建议先保存正在编辑的结构。把下面的报告发给开发者，有助于尽快修好它。",
        "error_report.privacy": "报告不会自动发送。文件夹名和用户名已经去掉，发送前请再看一眼，可以直接在上面删改。",
        "error_report.issue": "在 GitHub 上报告…",
        "error_report.copy": "复制报告",
        "error_report.copied": "已复制",
        "error_report.close": "关闭",
        "menu.help.graphics": "显卡与诊断信息…",
        "graphics.title": "显卡与诊断信息",
        "graphics.software": "用软件渲染画三维视图（不使用显卡）",
        "graphics.software_note": "三维视图全黑、画不出分子，或者在远程桌面、虚拟机里使用时打开它。"
                                  "画面一样，只是大体系转动会慢一些。重新启动 Orcanvas 后生效。",
        "graphics.copy": "复制信息",
        "graphics.open_log": "打开日志文件夹",
        "graphics.restart_title": "需要重新启动",
        "graphics.restart": "这项改动在重新启动 Orcanvas 后生效。现在重新启动吗？",
        "graphics.restart_now": "现在重新启动",
        "graphics.later": "以后再说",
        "graphics.problem": "三维视图在这台电脑上没有正常画出来，多半是显卡驱动的 OpenGL 有问题。\n\n"
                            "可以改用软件渲染：画面一样，只是大体系转动会慢一些。以后可以在"
                            "“帮助 → 显卡与诊断信息”里改回来。更新显卡驱动也可能解决这个问题。",
        "graphics.use_software": "改用软件渲染并重新启动",
        "graphics.problem_soft": "已经在用软件渲染，三维视图仍然没有正常画出来。请在“帮助 → 显卡与诊断信息”里"
                                 "复制信息，到 GitHub 上报告这个问题。",
        "menu.help.ai": "连接 AI 助手…",
        "ai.title": "连接 AI 助手",
        "ai.intro": "连接后，AI 助手可以直接用 Orcanvas 读计算结果、写和检查输入、画图、运行 ORCA。"
                    "按你用的程序选一段，复制过去就行。",
        "ai.config": "Claude Desktop、Cursor 等用配置文件的程序：加到它的 MCP 配置里，再重新启动它",
        "ai.claude_code": "Claude Code：在终端里运行一次",
        "ai.other": "其他能执行命令的助手：直接发给它",
        "ai.sentence": "处理 ORCA 文件时请用这个命令行程序：{command}。先运行它的 commands 命令看能做什么；"
                       "开始计算前先问我。",
        "ai.copy": "复制",
        "ai.note": "Orcanvas 自己不联网发送数据，但助手读到的内容会交给它背后的服务。ORCA 路径用的是你在设置里填好的。"
                   "移动 Orcanvas 文件夹后需要重新连接。",
        "menu.help.updates": "检查新版本…",
        "update.title": "检查新版本",
        "update.asking": "正在询问 GitHub…",
        "update.available": "Orcanvas {v} 已发布",
        "update.available_long": "Orcanvas {v} 已发布，你用的是 {now}。",
        "update.current": "你用的 {now} 已经是最新版本。",
        "update.failed": "没有连上 GitHub，不知道有没有新版本。可以直接打开发布页面看看。",
        "update.open": "打开发布页面",
        "update.skip": "跳过这个版本",
        "settings.check_updates": "启动时检查有没有新版本（每天最多一次）",
        "settings.check_updates_tip": "只向 GitHub 查询最新版本号，不发送任何个人信息，也不会自动下载或安装。连不上时不提示。",
        "settings.software_gl": "用软件渲染画三维视图（三维视图黑屏时打开，重启后生效）",
    },
    "en": {
        "error_report.title": "Unexpected error",
        "error_report.intro": "Orcanvas ran into an unexpected error, and the last action may not have been completed. "
                              "You can go on working; save an edited structure first. Sending the report below to the "
                              "developers helps to get it fixed.",
        "error_report.privacy": "Nothing is sent automatically. Folder and user names have been removed; please look "
                                "through the text before sending it. You can edit it above.",
        "error_report.issue": "Report on GitHub…",
        "error_report.copy": "Copy Report",
        "error_report.copied": "Copied",
        "error_report.close": "Close",
        "menu.help.graphics": "Graphics and Diagnostics…",
        "graphics.title": "Graphics and Diagnostics",
        "graphics.software": "Draw the 3-D view with software rendering (without the graphics card)",
        "graphics.software_note": "For a 3-D view that stays black or empty, and for remote desktops and virtual "
                                  "machines. The picture is the same; large systems turn more slowly. Takes effect "
                                  "when Orcanvas is started again.",
        "graphics.copy": "Copy",
        "graphics.open_log": "Open Log Folder",
        "graphics.restart_title": "Restart needed",
        "graphics.restart": "The change takes effect when Orcanvas is started again. Restart now?",
        "graphics.restart_now": "Restart Now",
        "graphics.later": "Later",
        "graphics.problem": "The 3-D view is not drawn correctly on this computer, most likely because of the OpenGL "
                            "of the graphics driver.\n\nSoftware rendering avoids the driver: the picture is the same, "
                            "only large systems turn more slowly. You can change it back under Help → Graphics and "
                            "Diagnostics. Updating the graphics driver may also solve the problem.",
        "graphics.use_software": "Use Software Rendering and Restart",
        "graphics.problem_soft": "Software rendering is on, but the 3-D view is still not drawn correctly. Please copy "
                                 "the information under Help → Graphics and Diagnostics and report it on GitHub.",
        "menu.help.ai": "Connect an AI Assistant…",
        "ai.title": "Connect an AI Assistant",
        "ai.intro": "Once connected, an AI assistant can use Orcanvas by itself: read results, write and check inputs, "
                    "make pictures and run ORCA. Copy the text for the program you use.",
        "ai.config": "Claude Desktop, Cursor and other programs with a configuration file: add this to their MCP "
                     "configuration and restart them",
        "ai.claude_code": "Claude Code: run this once in a terminal",
        "ai.other": "Other assistants that can run commands: send them this",
        "ai.sentence": "For ORCA files please use this command-line program: {command}. Run its command \"commands\" "
                       "first to see what it can do, and ask me before you start a calculation.",
        "ai.copy": "Copy",
        "ai.note": "Orcanvas itself sends no data over the network, but what the assistant reads goes to the service "
                   "behind it. ORCA is used as set up in the settings. Connect again after moving the Orcanvas folder.",
        "menu.help.updates": "Check for Updates…",
        "update.title": "Check for Updates",
        "update.asking": "Asking GitHub…",
        "update.available": "Orcanvas {v} is available",
        "update.available_long": "Orcanvas {v} is available; you have {now}.",
        "update.current": "You have the latest version ({now}).",
        "update.failed": "GitHub could not be reached, so it is not known whether there is a newer version. "
                         "You can open the release page yourself.",
        "update.open": "Release page",
        "update.skip": "Skip this version",
        "settings.check_updates": "Look for a new version at start (at most once a day)",
        "settings.check_updates_tip": "Only asks GitHub for the latest version number. No personal data is sent and "
                                      "nothing is downloaded or installed. No message when GitHub is not reachable.",
        "settings.software_gl": "Draw the 3-D view with software rendering (if it stays black; needs a restart)",
    },
}
