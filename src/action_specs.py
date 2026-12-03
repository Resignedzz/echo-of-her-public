"""JSON 动作规格（echo-action/v1）的校验与落盘。

格式规范见 docs/action-format-spec.md，前端运行时在 web/scene.js。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .config import BASE_DIR

ACTIONS_DIR: Path = BASE_DIR / "assets" / "actions"
MANIFEST: Path = ACTIONS_DIR / "manifest.json"

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
FORMAT = "echo-action/v1"

MAX_OFFSET = 1.5
MAX_AMP = 0.5
MIN_FREQ, MAX_FREQ = 0.1, 15.0
MIN_DURATION, MAX_DURATION = 0.5, 6.0

ALLOWED_BONES: set[str] = {
    "hips", "spine", "chest", "upperChest", "neck", "head", "jaw",
    "leftEye", "rightEye",
    "leftShoulder", "leftArm", "leftForeArm", "leftHand",
    "rightShoulder", "rightArm", "rightForeArm", "rightHand",
    "leftUpLeg", "leftLeg", "leftFoot", "leftToes",
    "rightUpLeg", "rightLeg", "rightFoot", "rightToes",
} | {
    f"{side}{finger}"
    for side in ("left", "right")
    for finger in (
        "Thumb0", "Thumb1", "Thumb2",
        "Index1", "Index2", "Index3",
        "Middle1", "Middle2", "Middle3",
        "Ring1", "Ring2", "Ring3",
        "Little1", "Little2", "Little3",
    )
}

AXIS_RE = re.compile(r"^[xyz]$")
OSC_RE = re.compile(r"^[xyz]_osc$")

CONTACT_ANCHORS = {"head", "chest"}
CONTACT_OSC_AXES = {"right", "up", "forward"}
HAND_POSES = {"heart", "point", "cheek"}
CONTACT_MAX_OFFSET = 1.0
CONTACT_MAX_AIM = 2.0
CONTACT_MAX_OSC_AMP = 0.2


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_vec3(v: Any) -> bool:
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(_is_num(n) for n in v)


def _check_contacts(spec: dict, duration: float, errors: list[str]) -> None:
    """校验 contacts 元数据：接触目标 / 手型 / 肘部策略 / 动态振荡"""
    contacts = spec.get("contacts")
    if contacts is None:
        return
    if not isinstance(contacts, list):
        errors.append("contacts 必须是数组")
        return
    for i, c in enumerate(contacts):
        at = f"contacts[{i}]"
        if not isinstance(c, dict):
            errors.append(f"{at}: 必须是对象")
            continue
        if c.get("side") not in ("left", "right"):
            errors.append(f"{at}.side 必须为 left 或 right")
        if c.get("anchor", "head") not in CONTACT_ANCHORS:
            errors.append(f"{at}.anchor 必须为 head 或 chest")
        for key, limit in (("offset", CONTACT_MAX_OFFSET),
                           ("handAim", CONTACT_MAX_AIM),
                           ("elbow", CONTACT_MAX_OFFSET)):
            if key not in c:
                continue
            v = c[key]
            if not _is_vec3(v):
                errors.append(f"{at}.{key} 必须是三个数字的数组")
            elif any(abs(float(n)) > limit for n in v):
                errors.append(f"{at}.{key} 数值需在 ±{limit} 内")
        if "handPose" in c and c["handPose"] not in HAND_POSES:
            errors.append(f"{at}.handPose 仅支持: {'/'.join(sorted(HAND_POSES))}")
        if "weight" in c:
            w = c["weight"]
            if not _is_num(w) or not (0 <= float(w) <= 1):
                errors.append(f"{at}.weight 需在 0~1")
        if "osc" in c:
            o = c["osc"]
            if not isinstance(o, dict):
                errors.append(f"{at}.osc 必须是对象")
                continue
            if o.get("axis") not in CONTACT_OSC_AXES:
                errors.append(f"{at}.osc.axis 必须为 right/up/forward")
            if "amp" in o and (not _is_num(o["amp"]) or abs(float(o["amp"])) > CONTACT_MAX_OSC_AMP):
                errors.append(f"{at}.osc.amp 需在 ±{CONTACT_MAX_OSC_AMP} 米内")
            if "freq" in o and (not _is_num(o["freq"]) or not (MIN_FREQ <= float(o["freq"]) <= MAX_FREQ)):
                errors.append(f"{at}.osc.freq 需在 {MIN_FREQ}~{MAX_FREQ} Hz")
            if "base" in o and (not _is_num(o["base"]) or abs(float(o["base"])) > CONTACT_MAX_OFFSET):
                errors.append(f"{at}.osc.base 需在 ±{CONTACT_MAX_OFFSET} 米内")
            if "start" in o and (not _is_num(o["start"]) or not (0 <= float(o["start"]) <= duration)):
                errors.append(f"{at}.osc.start 需在 0~{duration} 秒")


def _check_track(bone: str, axis: str, track: Any, duration: float, errors: list[str]) -> None:
    """校验单条轨道：关键帧数组 / raise-hold-release 简写"""
    if OSC_RE.match(axis):
        if not isinstance(track, dict):
            errors.append(f"{bone}.{axis}: 振荡必须是对象")
            return
        freq = track.get("freq", 2)
        amp = track.get("amp", 0)
        if not _is_num(freq) or not (MIN_FREQ <= float(freq) <= MAX_FREQ):
            errors.append(f"{bone}.{axis}: freq 需在 {MIN_FREQ}~{MAX_FREQ}")
        if not _is_num(amp) or not (-MAX_AMP <= float(amp) <= MAX_AMP):
            errors.append(f"{bone}.{axis}: amp 需在 ±{MAX_AMP} 内")
        if "phase" in track and not _is_num(track["phase"]):
            errors.append(f"{bone}.{axis}: phase 必须是数字")
        return

    if isinstance(track, list):
        if not track:
            errors.append(f"{bone}.{axis}: 关键帧数组为空")
            return
        for i, k in enumerate(track):
            if not isinstance(k, dict):
                errors.append(f"{bone}.{axis}[{i}]: 关键帧必须是对象")
                continue
            t, v = k.get("t"), k.get("v")
            if not _is_num(t) or not (0 <= float(t) <= duration):
                errors.append(f"{bone}.{axis}[{i}]: t 需在 0~{duration} 秒")
            if not _is_num(v) or not (-MAX_OFFSET <= float(v) <= MAX_OFFSET):
                errors.append(f"{bone}.{axis}[{i}]: v 需在 ±{MAX_OFFSET} 弧度")
    elif isinstance(track, dict):
        if "raise" not in track:
            errors.append(f"{bone}.{axis}: 简写缺少 raise")
        else:
            v = track["raise"]
            if not _is_num(v) or not (-MAX_OFFSET <= float(v) <= MAX_OFFSET):
                errors.append(f"{bone}.{axis}: raise 需在 ±{MAX_OFFSET} 弧度")
        for key in ("at", "hold", "release"):
            if key in track and (not _is_num(track[key]) or float(track[key]) < 0):
                errors.append(f"{bone}.{axis}: {key} 必须是非负数字")
    else:
        errors.append(f"{bone}.{axis}: 轨道必须是关键帧数组或简写对象")


def validate_spec(spec: Any) -> list[str]:
    """返回错误列表，空列表表示合法"""
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["规格必须是 JSON 对象"]

    if spec.get("format") and spec["format"] != FORMAT:
        errors.append(f"不支持的格式版本: {spec['format']}")

    name = spec.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        errors.append("name 必须为 2~32 位小写字母/数字/下划线，且以字母开头")

    duration = spec.get("duration", 1.8)
    if not _is_num(duration) or not (MIN_DURATION <= float(duration) <= MAX_DURATION):
        errors.append(f"duration 需在 {MIN_DURATION}~{MAX_DURATION} 秒")
        duration = 1.8
    duration = float(duration)

    bones = spec.get("bones")
    if not isinstance(bones, dict) or not bones:
        errors.append("bones 缺失或为空")
        return errors

    for bone, axes in bones.items():
        if bone not in ALLOWED_BONES:
            errors.append(f"未知骨骼: {bone}")
            continue
        if not isinstance(axes, dict):
            errors.append(f"骨骼 {bone} 的轨道必须是对象")
            continue
        for axis, track in axes.items():
            if not (AXIS_RE.match(axis) or OSC_RE.match(axis)):
                errors.append(f"{bone}: 未知轴向 {axis}（仅 x/y/z 或 x_osc/y_osc/z_osc）")
                continue
            _check_track(bone, axis, track, duration, errors)

    if not any(AXIS_RE.match(a) for axes in bones.values()
               if isinstance(axes, dict) for a in axes):
        errors.append("至少需要一条 x/y/z 关键帧轨道")

    _check_contacts(spec, duration, errors)

    for key, lo, hi in (("priority", 1, 3),):
        if key in spec and (not _is_num(spec[key]) or not (lo <= spec[key] <= hi)):
            errors.append(f"{key} 需在 {lo}~{hi}")

    if "keywords" in spec and not isinstance(spec["keywords"], list):
        errors.append("keywords 必须是数组")
    if "moods" in spec and not isinstance(spec["moods"], list):
        errors.append("moods 必须是数组")

    return errors


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read_manifest() -> list[str]:
    if not MANIFEST.exists():
        return []
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = data.get("actions", []) if isinstance(data, dict) else data
    return [i if isinstance(i, str) else i.get("name") for i in items if i]


def _write_manifest(names: list[str]) -> None:
    _atomic_write(MANIFEST, {"format": FORMAT, "actions": sorted(set(names))})


def list_actions() -> list[dict]:
    """列出磁盘上的所有动作规格（含校验结果）"""
    out: list[dict] = []
    if not ACTIONS_DIR.exists():
        return out
    for path in sorted(ACTIONS_DIR.glob("*.json")):
        if path.name == "manifest.json":
            continue
        try:
            spec = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            out.append({"name": path.stem, "file": path.name,
                        "valid": False, "errors": [f"JSON 解析失败: {e}"]})
            continue
        errs = validate_spec(spec)
        out.append({
            "name": spec.get("name", path.stem),
            "file": path.name,
            "label": spec.get("label", ""),
            "description": spec.get("description", ""),
            "duration": spec.get("duration", 1.8),
            "keywords": spec.get("keywords", []),
            "moods": spec.get("moods", []),
            "source": spec.get("source", ""),
            "priority": spec.get("priority", 1),
            "valid": not errs,
            "errors": errs,
            "spec": spec,
        })
    return out


def get_action(name: str) -> dict | None:
    if not NAME_RE.match(name or ""):
        return None
    path = ACTIONS_DIR / f"{name}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_action(spec: Any, override: bool = False) -> dict:
    """校验并落盘，同步更新 manifest。返回 {ok, errors, action}"""
    errors = validate_spec(spec)
    if errors:
        return {"ok": False, "errors": errors}

    name = spec["name"]
    path = ACTIONS_DIR / f"{name}.json"
    if path.exists() and not override:
        return {"ok": False, "errors": [f"动作 {name} 已存在（override=true 可覆盖）"]}

    spec.setdefault("format", FORMAT)
    _atomic_write(path, spec)
    _write_manifest(_read_manifest() + [name])
    return {"ok": True, "errors": [], "action": get_action(name)}


def delete_action(name: str) -> bool:
    if not NAME_RE.match(name or ""):
        return False
    path = ACTIONS_DIR / f"{name}.json"
    if not path.exists():
        return False
    path.unlink()
    _write_manifest([n for n in _read_manifest() if n != name])
    return True
