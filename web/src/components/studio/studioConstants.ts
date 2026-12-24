export const MOTION_OPTIONS = [
  ["locked_static", "固定机位"],
  ["rack_focus", "焦点转移"],
  ["truck_left", "向左横移"],
  ["truck_right", "向右横移"],
  ["dolly_out", "向后移机"],
  ["dolly_in", "向前移机"],
  ["pedestal_up", "升高机位"],
  ["pedestal_down", "降低机位"],
  ["arc_orbit", "环绕运镜"],
  ["zoom_in", "缓慢推进"],
  ["zoom_in_handheld", "有机手持呼吸"],
  ["shock_zoom", "高潮震屏急推"],
  ["zoom_out", "缓慢拉远"],
  ["pan_left", "向左摇镜"],
  ["pan_right", "向右摇镜"],
  ["static", "静止画面"],
] as const;

export const SHOT_SCALE_OPTIONS = [
  ["", "自动景别"],
  ["wide", "全景 (Wide)"],
  ["medium_wide", "中远景 (Medium Wide)"],
  ["two_shot", "双人同框 (Two-shot)"],
  ["medium", "中景 (Medium)"],
  ["ots", "过肩 (OTS)"],
  ["closeup", "近景 (Close-up)"],
  ["extreme_closeup", "特写 (ECU)"],
] as const;

export const CAMERA_ANGLE_OPTIONS = [
  ["", "自动机位"],
  ["eye_level", "平视 (Eye-level)"],
  ["low_angle", "仰拍 (Low-angle)"],
  ["high_angle", "俯拍 (High-angle)"],
  ["dutch", "倾斜 (Dutch)"],
] as const;

export const EYELINE_OPTIONS = [
  ["", "自动视线"],
  ["near_axis", "近轴正脸 (5-15°)"],
  ["to_camera", "直视镜头 (反转/压迫)"],
  ["off_left", "180° 看向画左"],
  ["off_right", "180° 看向画右"],
  ["each_other", "双人对视"],
  ["at_prop", "注视道具/动作"],
] as const;

export const TRANSITION_OPTIONS = [
  ["", "跟随本集默认"],
  ["cut", "硬切 (Cut)"],
  ["dissolve", "真叠化 (Dissolve)"],
  ["dip_black", "黑场短切 (Dip Black)"],
  ["flash", "闪白冲击 (Flash)"],
  ["whip_flash", "甩镜闪切 (Whip)"],
  ["fade", "淡入淡出 (Fade)"],
  ["smoothleft", "平滑左推"],
  ["wipeleft", "左推擦除"],
] as const;

export const VOICE_SPACE_OPTIONS = [
  ["", "默认声场"],
  ["indoor_room", "室内自然房间"],
  ["warm_living_room", "温馨家庭客厅"],
  ["car_interior", "车厢私密对话"],
  ["outdoor_street", "室外街景空间"],
  ["hall_reverb", "大厅微混响"],
  ["phone_call", "电话/微信语音"],
  ["close_whisper", "贴耳低语"],
  ["behind_door_ghost", "隔门低闷/悬疑"],
  ["cemetery_outdoor", "荒野空旷户外"],
  ["dry", "纯净干声"],
] as const;

export const SPEAKER_SIDE_OPTIONS = [
  ["", "自动（单人全幅）"],
  ["left", "双人同框·左侧说话"],
  ["right", "双人同框·右侧说话"],
  ["center", "居中说话人"],
] as const;

export const EMOTION_OPTIONS = [
  ["", "自动三幕弧线"],
  ["setup", "铺垫日常 (Setup)"],
  ["tension", "冲突升温 (Tension)"],
  ["pause", "留白骤停 (Pause)"],
  ["twist", "反转揭晓 (Twist)"],
  ["climax", "情绪高潮 (Climax)"],
  ["heal", "温情收尾 (Heal)"],
] as const;

export const AUDIO_BRIDGE_OPTIONS = [
  ["", "跟随全局设置"],
  ["jcut", "J-Cut 声前导"],
  ["lcut", "L-Cut 声延尾"],
  ["jlcut", "J+L 双向桥接"],
  ["none", "干净硬切无桥接"],
] as const;

export function parseQcBadge(source?: string) {
  if (!source) return null;
  const m = source.match(/\+qc(\d+(?:\.\d+)?)(?:r(\d+))?/i);
  const pending = /\+pending!/i.test(source);
  const failed = /\+(?:qc\d+(?:\.\d+)?(?:r\d+)?|(?:asr|gnm)\d+(?:\.\d+)?|pending|failed)!/i.test(source);
  if (!m && !failed) return null;
  const score = m ? Number(m[1]) : null;
  const label = pending ? "待复核" : score === null ? "质检未过" : `${score.toFixed(1)}${failed ? " 未过" : ""}`;
  return { score, retries: m?.[2] ? Number(m[2]) : 0, pending, failed, label };
}

export function qcBadgeTone(score: number | null, failed = false): string {
  if (failed || score === null) return "border-red-700/80 bg-red-950/60 text-red-300";
  if (score >= 8.0) return "border-emerald-700/80 bg-emerald-950/60 text-emerald-300";
  if (score >= 7.0) return "border-amber-700/80 bg-amber-950/50 text-amber-300";
  return "border-red-700/80 bg-red-950/60 text-red-300";
}
