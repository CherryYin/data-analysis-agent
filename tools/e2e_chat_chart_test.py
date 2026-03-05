import os
import sys
from typing import Any, Dict, Optional

import httpx


def _post_json(client: httpx.Client, url: str, payload: Dict[str, Any], *, timeout: float) -> httpx.Response:
    r = client.post(url, json=payload, timeout=timeout)
    return r


def main() -> int:
    base_url = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    file_path = os.environ.get(
        "FILE_PATH",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "二值logistic回归.xlsx"),
    )

    if not os.path.exists(file_path):
        print(f"FILE NOT FOUND: {file_path}")
        return 2

    # The chat prompt should produce a result that _query_result_to_chart_input can turn into chart_input.
    chat_message = os.environ.get(
        "CHAT_MESSAGE",
        "请输出每一列的描述性统计（均值/标准差/最小值/最大值），结果要适合画图",
    )

    with httpx.Client() as client:
        # Sanity check server is up
        try:
            r = client.get(base_url + "/", timeout=5)
            print("server", r.status_code)
        except Exception as e:
            print(f"SERVER NOT REACHABLE: {base_url} ({e})")
            return 3

        # 1) upload
        with open(file_path, "rb") as f:
            files = {
                "file": (
                    os.path.basename(file_path),
                    f,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            }
            r = client.post(base_url + "/api/upload", files=files, timeout=60)
        print("upload", r.status_code)
        if r.status_code >= 400:
            print(r.text)
            return 10

        j = r.json()
        file_id: Optional[str] = j.get("file_id")
        if not file_id:
            print("upload response missing file_id")
            print(j)
            return 11
        print("file_id", file_id)

        # 2) chat
        r = _post_json(
            client,
            base_url + f"/api/chat/{file_id}",
            {"message": chat_message},
            timeout=180,
        )
        print("chat", r.status_code)
        if r.status_code >= 400:
            print(r.text)
            return 20

        chat = r.json()
        message_id = chat.get("message_id")
        can_visualize = chat.get("can_visualize")
        print("can_visualize", can_visualize)
        print("message_id", message_id)

        if not message_id:
            print("chat response missing message_id")
            print(chat)
            return 21

        # Prefer server-provided suggestion so request_params match what the tool expects.
        suggestion = chat.get("chart_suggestion") or {}
        chart_types = suggestion.get("chart_types") or ["bar"]
        request_params = suggestion.get("request_params")

        payload: Dict[str, Any] = {
            "message_id": message_id,
            "chart_types": chart_types,
            "title": "可视化测试",
        }
        if request_params is not None:
            payload["request_params"] = request_params

        # 3) chat-chart
        r = _post_json(
            client,
            base_url + f"/api/chat-chart/{file_id}",
            payload,
            timeout=180,
        )
        print("chat-chart", r.status_code)
        if r.status_code >= 400:
            print(r.text)
            return 30

        out = r.json()
        chart = out.get("chart") or {}
        print("png_url", chart.get("png_url"))
        print("png_base64_len", len(chart.get("png_base64") or ""))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
