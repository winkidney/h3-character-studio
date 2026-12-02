"""Chinese motion text with the field names, labels and alignment lines from H3."""
import re


NATIVE_FPS = 24
DIRECTION_TEXT = {
    "N": "正背面，角色背对镜头，朝画面上方",
    "NE": "后方四分之三视角，角色朝画面右上方",
    "E": "正侧面，角色朝画面右方",
    "SE": "前方四分之三视角，角色朝画面右下方",
    "S": "正面，角色面对镜头，朝画面下方",
    "SW": "前方四分之三视角，角色朝画面左下方",
    "W": "正侧面，角色朝画面左方",
    "NW": "后方四分之三视角，角色朝画面左上方",
}
ACTION_LABELS = {
    "walk": "Walk",
    "idle-breathe": "Breathing idle",
    "idle-look": "Curious idle",
    "idle-tail": "Tail idle",
    "dance": "Short dance",
    "custom": "Custom motion",
}
ACTION_TEXT = {
    "walk": "原地交替迈短步，节奏均匀",
    "idle-breathe": "站定轻轻呼吸",
    "idle-look": "站定，留意身旁动静后复位",
    "idle-tail": "保持站姿，尾鳍在身后小幅摆动",
    "dance": "在原地做两拍轻快的侧步舞",
    "custom": "从参考站姿开始，完成单镜头动作",
}


FIELDS = ("subject_definitions", "summary", "retention_analysis", "detailed_description",
          "overall_soundscape", "non_diegetic_music")
DIRECTION_DETAIL = "direction_detail"
_FIELD_LINE = re.compile(r"^([a-zA-Z][\w-]*):", re.MULTILINE)
_ROLE_TAG = re.compile(r"\[(?:Shot\s+\d+|keyframe completion \+ reference generation)\]|<(?:Picture|Subject)\s+\d+>",
                       re.IGNORECASE)
_LITERAL_TAG = str.maketrans("[]<>", "［］＜＞")


def literal_body(text):
    # Parts are prose, not protocol. Keep literal headings and labels legible
    # without letting them create a second H3 field, shot or reference.
    return _ROLE_TAG.sub(lambda tag: tag[0].translate(_LITERAL_TAG), _FIELD_LINE.sub(r"\1：", text))


def keyframe_prompt(shot, *, frames, anchor_end, sound="N/A", music="N/A"):
    """Keep H3's base-mode alignment line as written in the upstream format."""
    if anchor_end:
        duration = frames / NATIVE_FPS
        alignment = ("How the reference pictures align with the target video — "
                     "Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; "
                     f"Picture 2 (from Shot 1) aligns with the {duration:.2f}-second mark of the target video.")
    else:
        alignment = ("For the target video, at 0.00 seconds into the target video, "
                     "<Picture 1> (from [Shot 1]) is fully referenced.")
    return (f"{alignment}\n\nintegrated_multimodal_description: [Shot 1] {shot}\n\n"
            f"overall_soundscape:\n{sound}\n\nnon_diegetic_music:\n{music}")


def walk_direction_detail(direction, *, whale=False):
    detail = {
        "N": "正背面，向前摆的手远离镜头，向后摆的手在髋侧略露。",
        "S": "正面，向前摆的手靠近镜头，向后摆的手自然退到身侧。",
        "E": "侧面可见两条腿前后错开，近侧手臂与近侧腿做相反方向的摆动。",
        "W": "侧面可见两条腿前后错开，近侧手臂与近侧腿做相反方向的摆动。",
    }.get(direction, "双手沿参考图所示的斜向前后摆动，依原来透视关系在身侧自然显露。")
    if whale:
        detail += ("鲸尾留在原图所在的一侧，尾根随髋部轻动，尾鳍稍后跟随，与脚踝保持间隙。"
                   "长发和裙摆以小幅度跟着步态回落。")
    return detail


def action_description(action, direction, *, whale=False, include_detail=True):
    if action == "walk":
        body = ("前脚落地承重，后脚蹬离地面，低抬并贴近地面向前经过，再交换支撑脚。"
                "髋部在落脚换重时略降，在摆动脚经过支撑脚旁时略升。"
                "手臂由肩部带动，在腰线以下小幅前后摆动。右脚前迈时左手向前，下一步左右交换。")
        return body + (walk_direction_detail(direction, whale=whale) if include_detail else "")
    if action == "idle-breathe":
        body = "双脚踏实，脚跟保持原位。膝盖放松，重心在双脚之间微移，躯干、肩和头随呼吸整体轻轻起伏，衣摆滞后一拍回落。"
        return body if direction in ("N", "NE", "NW") else body + "面部沿用参考图表情，在呼气时自然眨一次眼。"
    if action == "idle-look":
        body = "双脚踏实，躯干和胯部保持原朝向。"
        if direction in ("N", "NE", "NW"):
            return body + "头部轻微侧倾，发梢随之偏移，短暂留意后回到原角度，保留原来的背向轮廓。"
        return body + "视线先移向身旁，头部小幅跟随，短暂停留后视线和头部一起回到原位。"
    if action == "idle-tail":
        return ("双脚、躯干、手、发梢和服装都保持参考图里的站姿和轮廓。尾根保持连接且位置稳定。"
                "尾鳍从中位轻摆到一侧，经过中位摆向另一侧，幅度平缓，整个动作以一次轻微的侧摆完成。")
    if action == "dance":
        return ("第一拍侧迈一小步并把重心交给落地脚，双手随重心轻抬。第二拍换脚收回，双手落回身侧。"
                "两脚依次触地，膝盖轻屈缓冲，身体保持参考图的朝向并在原来脚位附近完成动作。")
    if action == "custom":
        return "以方向参考图的站姿开始，保持角色朝向和原来的脚底基准。"
    raise ValueError("Unknown H3 motion")


def motion_parts(action, direction, *, layers=(), whale=False, default_direction_detail=True):
    """Resolve editable slots independently. Reference and shot facts are not slots."""
    supplied, origins = {}, {}
    for scope, layer in layers:
        for key, value in layer.items():
            if value.strip():
                supplied[key], origins[key] = value.strip(), scope
    body = supplied.get("detailed_description", "")
    summary = body.splitlines()[0].split("。", 1)[0][:72].rstrip("，。；") if body else ACTION_TEXT[action]
    keep = "保留参考图中的比例、原生像素色块、描边和服装配色"
    if whale:
        keep += "，保持蓝色长发、原图可见的头饰和服饰，以及同一条与身体相连的鲸尾"
        if direction == "S" and action in ("walk", "idle-tail"):
            keep += "，唇线始终轻闭"
    defaults = dict(subject_definitions="", summary=summary, retention_analysis=keep,
                    detailed_description=action_description(action, direction, whale=whale, include_detail=False),
                    overall_soundscape="N/A", non_diegetic_music="N/A")
    if body and "summary" not in supplied:
        origins["summary"] = origins["detailed_description"]
    if action == "walk":
        defaults[DIRECTION_DETAIL] = walk_direction_detail(direction, whale=whale) if default_direction_detail else ""
    return {key: {"text": supplied.get(key, value), "source": origins.get(key, "default")}
            for key, value in defaults.items()}


def motion_prompt(action, direction, background, *, frames, anchor_end, with_identity, notes="", whale=False, parts=None):
    """Write a new take from the actual reference roles, not from archived text."""
    structured = parts is not None
    if parts is None:
        # Historical notes replaced the entire motion, including stock
        # directions. New structured bodies and direction details are orthogonal.
        parts = motion_parts(action, direction, layers=(("action", {"detailed_description": notes}),), whale=whale,
                             default_direction_detail=not notes.strip())
    value = {key: literal_body(field["text"]) if structured else field["text"] for key, field in parts.items()}
    motion, detail = value["detailed_description"], value.get(DIRECTION_DETAIL, "")
    authored_motion = parts["detailed_description"]["source"] != "default"
    motion += ("\n\n" if detail and (authored_motion or parts[DIRECTION_DETAIL]["source"] != "default") else "") + detail
    summary = value["summary"].rstrip("。")
    character = "像素鲸鱼少女" if whale else "像素角色"
    keep = value["retention_analysis"].rstrip("。")
    subject = value["subject_definitions"]
    sound, music = value["overall_soundscape"], value["non_diegetic_music"]
    framing = (f"固定全身镜头，保持{DIRECTION_TEXT[direction]}。"
               "全身与随动作摆动的附属物留在画面内，角色大小及脚底基准保持稳定。"
               f"从首帧到末帧，背景始终是均匀的 {background.upper()} 纯色。")
    if not with_identity:
        first = "Picture 1" if anchor_end else "<Picture 1>"
        ending = "末段随着动作自然接回 Picture 2 的姿势和构图。" if anchor_end else ""
        subject_text = subject + "\n\n" if subject else ""
        shot = f"从 {first} 的{character}和姿势开始。{keep}。{framing}\n\n{subject_text}{motion}"
        if ending:
            shot += f"\n\n{ending}"
        return keyframe_prompt(shot, frames=frames, anchor_end=anchor_end, sound=sound, music=music)

    endpoints = "首帧和末帧" if anchor_end else "首帧"
    role = "首尾沿用同一参考姿势和构图。" if anchor_end else "首帧沿用参考姿势和构图。"
    ending = "末段随着动作自然接回 <Picture 1> 的姿势。" if anchor_end else ""
    description = (f"原生像素画风，画面色块和描边稳定。\n\n"
                   f"[Shot 1] {framing}<Subject 1> 从 <Picture 1> 的姿势开始。\n\n{motion}")
    if ending:
        description += f"\n\n{ending}"
    return (
        f"subject_definitions:\n<Subject 1> 是 <Picture 1> 中的{character}。画风、比例和朝向以 <Picture 1> 为准。"
        "<Picture 2> 仅用于核对同一角色的身份和服装。\n"
        f"<Picture 1> 是 [Shot 1] 的{endpoints}参考。"
        + (f"\n{subject}" if subject else "") + "\n\n"
        f"summary:\n[keyframe completion + reference generation] <Subject 1> 在固定镜头中{summary}。\n\n"
        f"retention_analysis:\n<Subject 1> (appears in [Shot 1]): fully_preserved - {keep}。\n"
        f"<Picture 1> ([Shot 1] {'first and last frames' if anchor_end else 'first frame'}): fully_preserved - {role}\n\n"
        f"detailed_description:\n{description}\n\n"
        f"overall_soundscape:\n{sound}\n\nnon_diegetic_music:\n{music}"
    )
