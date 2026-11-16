"""
Echo of Her — 摄像头情绪感知
"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.request
import uuid

from .config import (
    AUTOGLM_APPID,
    AUTOGLM_RECOG_API,
    AUTOGLM_SECRET,
    AUTOGLM_TOKEN_URL,
    AUTOGLM_UPLOAD_API,
    CAPTURE_FILE,
    CAPTURE_HEIGHT,
    CAPTURE_WIDTH,
)

# ─── 全局情绪状态（线程安全） ──────────────────────────
_latest_emotion = {
    "mood": "unknown",
    "expression": "",
    "body_language": "",
    "summary": "",
    "timestamp": 0,
    "raw_text": "",
}
_emotion_lock = threading.Lock()

DEFAULT_PROMPT = (
    "请分析照片中人物的面部表情、情绪状态（开心/平静/疲惫/焦虑/专注/悲伤等）、"
    "手势、肢体语言。用中文简洁回复，格式："
    "情绪:[词语] 表情:[描述] 肢体:[描述] 总结:[一句话]"
)


def get_latest_emotion():
    with _emotion_lock:
        return dict(_latest_emotion)


# ─── AutoGLM 工具函数 ─────────────────────────────────

def _autoglm_sign():
    ts = str(int(time.time()))
    sign_str = AUTOGLM_APPID + "&" + ts + "&" + AUTOGLM_SECRET
    sign = hashlib.md5(sign_str.encode()).hexdigest()
    return {
        "X-Auth-Appid": AUTOGLM_APPID,
        "X-Auth-TimeStamp": ts,
        "X-Auth-Sign": sign,
    }


def _get_autoglm_token():
    try:
        req = urllib.request.Request(AUTOGLM_TOKEN_URL)
        with urllib.request.urlopen(req, timeout=5) as resp:
            token = resp.read().decode().strip()
            if not token.startswith("Bearer "):
                token = "Bearer " + token
            return token
    except Exception as e:
        print(f"  [Camera] Token获取失败: {e}")
        return None


# ─── 核心流程 ─────────────────────────────────────────

def capture_and_analyze(prompt=None):
    """拍照 → 上传 → AI 识别 → 返回分析结果"""
    global _latest_emotion

    if prompt is None:
        prompt = DEFAULT_PROMPT

    # 密钥缺失时直接返回可读错误，避免后续反复出现"Token获取失败"
    if not AUTOGLM_SECRET:
        return {"error": "AutoGLM 未配置：请在 .env 中设置 AUTOGLM_SECRET（参考 .env.example）"}

    # Step 1: 拍照
    try:
        import cv2
        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        if not cap.isOpened():
            return {"error": "无法打开摄像头"}
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAPTURE_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAPTURE_HEIGHT)
        for _ in range(3):
            cap.read()
        ret, frame = cap.read()
        cap.release()
        if not ret:
            return {"error": "无法读取画面"}
        cv2.imwrite(CAPTURE_FILE, frame)
    except ImportError:
        return {"error": "opencv-python 未安装，请运行: pip install opencv-python"}
    except Exception as e:
        return {"error": f"拍照失败: {str(e)}"}

    # Step 2: 上传
    try:
        token = _get_autoglm_token()
        if not token:
            return {"error": "Token获取失败，请确保 AutoClaw 正在运行"}

        filename = os.path.basename(CAPTURE_FILE)
        with open(CAPTURE_FILE, "rb") as f:
            file_data = f.read()

        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex[:16]}"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
            f"Content-Type: image/jpeg\r\n\r\n"
        ).encode("utf-8") + file_data + f"\r\n--{boundary}--\r\n".encode("utf-8")

        ts = str(int(time.time()))
        sign_str = AUTOGLM_APPID + "&" + ts + "&" + AUTOGLM_SECRET
        sign = hashlib.md5(sign_str.encode()).hexdigest()

        upload_req = urllib.request.Request(
            AUTOGLM_UPLOAD_API,
            data=body,
            headers={
                "Authorization": token,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "X-Auth-Appid": AUTOGLM_APPID,
                "X-Auth-TimeStamp": ts,
                "X-Auth-Sign": sign,
            },
            method="POST",
        )
        with urllib.request.urlopen(upload_req, timeout=30) as resp:
            upload_data = json.loads(resp.read().decode("utf-8"))

        if upload_data.get("code") != 0:
            return {"error": "图片上传失败"}
        oss_url = upload_data["data"]["oss_info"][0]["oss_url"]
    except Exception as e:
        return {"error": f"上传失败: {str(e)}"}

    # Step 3: AI 识别
    try:
        token = _get_autoglm_token()
        if not token:
            return {"error": "Token获取失败"}

        payload = json.dumps({"prompt": prompt, "image_url": oss_url}).encode("utf-8")
        req = urllib.request.Request(
            AUTOGLM_RECOG_API,
            data=payload,
            headers={
                **_autoglm_sign(),
                "Content-Type": "application/json",
                "Authorization": token,
            },
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))

        if resp_data.get("code") != 0:
            return {"error": "识别API返回错误"}

        raw_text = resp_data["data"]["text"]

        # 解析结构化信息
        mood = "unknown"
        expression = ""
        body_language = ""
        summary = raw_text

        mood_m = re.search(r'情绪[：:]\s*\[?([^\]\n]+)\]?', raw_text)
        expr_m = re.search(r'表情[：:]\s*([^\n]+?)(?=\s*肢体|$)', raw_text)
        body_m = re.search(r'肢体[：:]\s*([^\n]+?)(?=\s*总结|$)', raw_text)
        sum_m = re.search(r'总结[：:]\s*(.+?)(?:\n|$)', raw_text)

        if mood_m:
            mood = mood_m.group(1).strip()
        if expr_m:
            expression = expr_m.group(1).strip()
        if body_m:
            body_language = body_m.group(1).strip()
        if sum_m:
            summary = sum_m.group(1).strip()

        if mood == "unknown":
            mood_keywords = {
                "开心": ["开心", "高兴", "喜悦", "笑", "快乐"],
                "平静": ["平静", "放松", "自然"],
                "疲惫": ["疲惫", "累", "困"],
                "焦虑": ["焦虑", "紧张", "烦躁", "不安"],
                "专注": ["专注", "认真", "思考", "凝视"],
                "悲伤": ["悲伤", "难过", "沮丧", "哭"],
                "惊讶": ["惊讶", "意外"],
            }
            for m, keywords in mood_keywords.items():
                if any(k in raw_text for k in keywords):
                    mood = m
                    break

        result = {
            "mood": mood,
            "expression": expression or raw_text[:100],
            "body_language": body_language,
            "summary": summary,
            "raw_text": raw_text,
            "timestamp": time.time(),
            "photo": os.path.basename(CAPTURE_FILE),
        }

        with _emotion_lock:
            _latest_emotion = result

        return result

    except Exception as e:
        return {"error": f"识别失败: {str(e)}"}
