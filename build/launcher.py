import os
import sys

import webview


def resource_path(relative_path):
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


def main():
    with open(resource_path("index.html"), encoding="utf-8") as f:
        html = f.read()

    window = webview.create_window(
        "현황판: 공고 1건 지원 준비 계획",
        html=html,
        width=1100,
        height=820,
        min_size=(820, 600),
        resizable=True,
        text_select=True,
        confirm_close=True,
    )
    webview.start(debug=False)


if __name__ == "__main__":
    main()