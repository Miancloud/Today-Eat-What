import random
import threading
import uuid

from arduino.app_bricks.llm import LargeLanguageModel
from arduino.app_utils import App, Bridge
from arduino.app_bricks.web_ui import WebUI
from fastapi import Body


# ==============================
# 初始化
# ==============================

ui = WebUI()

lock = threading.Lock()

jobs = {}

current_job = None


# ==============================
# 初始化 AI 語言模型
# ==============================

llm = LargeLanguageModel(
    system_prompt="""
你是一位美食推薦助手。

請根據使用者提供的「主食」和「料理類型」，
推薦一道真實存在且符合條件的料理。

必須遵守：
1. 料理必須符合指定主食。
2. 料理必須符合指定料理類型。
3. 不可以更換主食或料理類型。
4. 不要推薦不符合條件的料理。
5. 使用繁體中文。
6. 只推薦一道料理，不需要額外解釋。

回答格式：
推薦料理：料理名稱
""",
    temperature=0.2,
    max_tokens=60
)

llm.with_memory(0)

# 每次推薦獨立處理
llm.with_memory(0)


# ==============================
# 抽選項目
# ==============================

FOOD_OPTIONS = {

    "主食": [
        "米飯",
        "麵食",
        "粥粉",
        "輕食"
    ],

    "預算": [
        "100元",
        "200元",
        "300元",
        "500元",
        "1000元"
    ],

    "料理類型": [
        "台式",
        "中式",
        "日式",
        "韓式",
        "東南亞",
        "西式"
    ],

    "用餐地點": [
        "速食店",
        "火鍋店",
        "燒烤店",
        "咖啡廳",
        "吃到飽",
        "小吃攤",
        "便利商店"
    ]

}


CATEGORY_ORDER = [
    "主食",
    "預算",
    "料理類型",
    "用餐地點"
]


# ==============================
# 隨機抽選
# ==============================

def random_draw(excluded, required):

    result = {}

    for category in CATEGORY_ORDER:

        options = FOOD_OPTIONS[category]

        required_items = [
            item for item in required
            if item in options
        ]

        if required_items:

            result[category] = required_items[0]

        else:

            available = [
                item for item in options
                if item not in excluded
            ]

            if not available:

                raise ValueError(
                    category + "沒有可抽選的項目"
                )

            result[category] = random.choice(available)

    return result


# ==============================
# AI 料理建議
# ==============================

def generate_recipe(result):

    main = result["主食"]
    cuisine = result["料理類型"]

    prompt = f"""
請推薦一道符合以下條件的料理：

主食：{main}
料理類型：{cuisine}

只需要推薦一道具體料理。
"""

    try:

        response = llm.chat(prompt)

        response = response.strip()

        if response:
            return response

        return "暫時沒有想到適合的料理！"

    except Exception as e:

        print("AI 生成推薦失敗：", e)

        return "AI 暫時無法提供推薦，請稍後再試！"


# ==============================
# LED 展示
# ==============================

def show_led_results(draw_id):

    global current_job

    try:

        result = jobs[draw_id]["all_result"]

        for category in CATEGORY_ORDER:

            food_name = result[category]

            # 更新抽選狀態

            with lock:

                jobs[draw_id]["message"] = (
                    "🎲 正在抽選 " + category + "..."
                )

                jobs[draw_id]["current_category"] = category

            # Arduino 執行跑馬燈

            print("開始展示：", category, food_name)

            ok = Bridge.call(
                "show_food",
                category,
                food_name,
                timeout=20
            )

            if ok is False:

                raise RuntimeError(
                    "Arduino 無法顯示：" + food_name
                )

            # LED 停留完成後更新網頁

            with lock:

                jobs[draw_id]["result"][category] = food_name

                jobs[draw_id]["message"] = (
                    "🎉 " + category + "：" + food_name + "！"
                )

            print("完成展示：", category, food_name)

        # 全部 LED 展示完成後產生 AI 推薦

        with lock:

            jobs[draw_id]["message"] = (
                "🤖 正在為你準備料理建議..."
            )

        recipe = generate_recipe(result)

        with lock:

            jobs[draw_id]["done"] = True

            jobs[draw_id]["recipe"] = recipe

            jobs[draw_id]["message"] = (
                "🎉 全部抽選完成！"
            )

            current_job = None

        print("AI 料理建議：", recipe)

    except Exception as error:

        print("LED 展示錯誤：", error)

        with lock:

            jobs[draw_id]["done"] = True

            jobs[draw_id]["error"] = str(error)

            jobs[draw_id]["message"] = (
                "❌ LED 展示發生錯誤：" + str(error)
            )

            current_job = None


# ==============================
# 開始抽選 API
# ==============================

def draw_food(payload: dict = Body(...)):

    global current_job

    print("收到的抽選資料：", payload)

    excluded = payload.get("excluded", [])

    required = payload.get("required", [])

    if not isinstance(excluded, list) or not isinstance(required, list):

        return {
            "success": False,
            "error": "抽選條件格式錯誤"
        }

    # 檢查項目是否有效

    all_options = [
        item
        for options in FOOD_OPTIONS.values()
        for item in options
    ]

    if any(
        item not in all_options
        for item in excluded + required
    ):

        return {
            "success": False,
            "error": "包含未知的抽選項目"
        }

    # 檢查必選與排除是否衝突

    if set(excluded) & set(required):

        return {
            "success": False,
            "error": "必選項目與排除項目不能重複"
        }

    # 檢查每個分類只能有一個必選項目

    for category in CATEGORY_ORDER:

        selected_required = [
            item for item in required
            if item in FOOD_OPTIONS[category]
        ]

        if len(selected_required) > 1:

            return {
                "success": False,
                "error": category + "只能選擇一個必選項目"
            }

    with lock:

        if current_job is not None:

            return {
                "success": False,
                "error": "目前正在抽選，請稍候"
            }

        try:

            result = random_draw(excluded, required)

        except ValueError as error:

            return {
                "success": False,
                "error": str(error)
            }

        draw_id = str(uuid.uuid4())

        jobs[draw_id] = {

            "all_result": result,

            "result": {},

            "done": False,

            "error": None,

            "message": "🎲 正在準備抽選...",

            "recipe": "",

            "current_category": ""

        }

        current_job = draw_id

    thread = threading.Thread(
        target=show_led_results,
        args=(draw_id,),
        daemon=True
    )

    thread.start()

    return {
        "success": True,
        "draw_id": draw_id
    }


# ==============================
# 查詢抽選進度 API
# ==============================

def get_status(payload: dict = Body(...)):

    draw_id = payload.get("draw_id")

    with lock:

        if draw_id not in jobs:

            return {
                "success": False,
                "error": "找不到抽選紀錄"
            }

        job = jobs[draw_id]

        return {

            "success": True,

            "result": dict(job["result"]),

            "done": job["done"],

            "message": job["message"],

            "error": job["error"],

            "recipe": job["recipe"],

            "current_category": job["current_category"]

        }


# ==============================
# 註冊 API
# ==============================

ui.expose_api(
    "POST",
    "/draw",
    draw_food
)

ui.expose_api(
    "POST",
    "/status",
    get_status
)


# ==============================
# 啟動
# ==============================

print("今天吃什麼？系統啟動！")

App.run()
