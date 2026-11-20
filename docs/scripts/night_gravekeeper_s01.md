# 《夜班守墓人七条铁律》首季漫剧策划案与第 1 集分镜稿

## 1. 项目定位与制作规格
- 赛道：中式民俗悬疑 / 规则怪谈 AI 动态漫
- 画幅与节奏：9:16 竖屏，单集 45~60 秒（10 镜），前 3 秒直接抛规则钩子，集尾强反转留悬念
- 算力成本策略：80% 静态精绘（Nano Banana Pro / Seedream 4.5 多图锁脸 + Ken Burns 运镜）+ 20% 关键恐怖高潮镜一键「转动态（H3 I2V / Kling 3.0）」+ SeedVR2 7B FP16 最高画质超分
- 全局视觉 Prompt（已写入 filmkit Studio 项目设置）：
  `Chinese dark folk-horror anime cel-shaded cinematic illustration, eerie misty ancient hillside cemetery at midnight, cold moonlight indigo and dim crimson lantern glow, rich ink linework, heavy atmospheric fog, dramatic chiaroscuro lighting, 35mm film grain, ultra detailed, vertical 9:16 composition`

## 2. 核心角色资产库（3 人撑起整季）
1) 陈砚（男主 / 24 岁退伍大学生，缺钱接下日薪三千的夜班守墓，冷静敏锐）
   - 配音：`zh-CN-YunjianNeural`（语速 `+4%`，音调 `-2Hz`；接 IndexTTS 2.5 时可用沉稳低沉男声参考样本）
   - 英文外观 Prompt：`24-year-old Chinese young man with sharp dark eyes, short messy black hair, wearing a worn dark olive-green security overcoat over a black hoodie, holding an old brass flashlight and a weathered yellow paper talisman notebook, calm tense expression`
2) 老周（前任守墓人 / 60 岁神秘瘸腿老人，交班时留下七条血字铁律）
   - 配音：`zh-CN-YunyangNeural`（语速 `-8%`，音调 `-6Hz`）
   - 英文外观 Prompt：`60-year-old weathered Chinese old man with deep wrinkles, silver-gray stubble, cloudy unsettling eyes, wearing a faded dark navy Mao jacket with a brass key ring at his waist, hunched posture under dim red lantern light`
3) 红伞女人（第一集诡异实体 / 民国暗红旗袍、打褪色油纸伞在雾中叩门）
   - 配音：`zh-CN-XiaoyiNeural`（语速 `-10%`，音调 `+3Hz`）
   - 英文外观 Prompt：`Pale eerie Chinese woman in an antique dark crimson cheongsam soaked with rain, long wet black hair partially covering her unblinking obsidian eyes, holding a tattered oiled-paper red umbrella, faint unnaturally wide smile in dense cemetery fog`

## 3. 首季 10 集连载大纲
1) 第 1 集《第一条铁律：门外没有活人》：日薪三千接班，午夜红伞女敲门求救，猫眼窥见其脚尖朝后悬空，门栓却自行滑动。
2) 第 2 集《第二条铁律：三点停电别开灯》：凌晨三点值班室骤停电，手机响起老周来电，手电扫过穿衣镜多出一道影子。
3) 第 3 集《第三条铁律：灯笼灭了躲进棺材》：巡山红灯笼接连熄灭，44 号无名墓碑裂开，被迫躲进备用空棺材听脚步声绕行。
4) 第 4 集《第四条铁律：别数石阶级数》：36 级石阶数出第 37 级，浓雾里走出一支无声送葬纸人队，轿子里有人朝他招手。
5) 第 5 集《第五条铁律：听见自己喊名字立刻捂耳》：铁门外传来与陈砚一模一样的声音求救，陈砚捂耳却发现对讲机正在录像回放。
6) 第 6 集《第六条铁律：黑狗摇尾巴马上杀掉》：平日凶猛的巡夜黑狗突然温顺蹭裤腿，陈砚翻开它背毛看到一整条黑线缝口。
7) 第 7 集《第七条铁律：天亮前看到太阳立刻闭眼》：凌晨四点半天空升起诡异血日，墓碑上浮现陈砚自己的名字与今日卒年。
8) 第 8 集《反杀时刻：铁律背面的朱砂字》：陈砚用水浸湿手册发现隐藏夹层，七条铁律并非保命守则而是封印阵法。
9) 第 9 集《真相浮现：老周死了二十年》：在档案室翻出 1998 年失踪报告，老周早在二十年前就已经是陵园里的一员。
10) 第 10 集（季终大反转）《第八条隐藏铁律：等下一个接班人》：天亮铃响，新的年轻人推门接班，陈砚递出泛黄手册露出与老周如出一辙的微笑。

## 4. 第 1 集《第一条铁律：门外没有活人》完整 10 镜分镜表
> 制作建议：全集先一键「AI 补图」+「以声定画」，确认节奏后仅对标记【高潮 I2V 动态】的第 6、9 镜点击「转动态」，省 80% 算力即可出大片质感。

| 镜号 | 建议类型 | 运镜 | 出场角色 | 对白 / 旁白 | 画面英文 Prompt |
|---|---|---|---|---|---|
| 01 | 静态精绘 | zoom_in | 陈砚 | 陈砚: 日薪三千的夜班守墓人，只要守住这七条铁律，破一条，就留下来陪葬。 | Extreme close-up of a weathered yellow-paged rulebook held by a young man's hand, seven blood-red Chinese rules faintly visible on the page, cold moonlight and flickering crimson lantern reflections, tense horror atmosphere |
| 02 | 静态精绘 | pan_right | 无 | 陈砚: 荒山陵园午夜起雾，整座山头，只剩值班室门口那盏暗红灯笼还亮着。 | Wide cinematic shot of an ancient Chinese hillside cemetery shrouded in thick midnight fog, rows of mossy stone tombstones disappearing into mist, a lone concrete guardhouse with a dim glowing red paper lantern above the rusted iron door |
| 03 | 静态精绘 | zoom_in | 老周, 陈砚 | 老周: 小伙子，记住第一条：午夜十二点一过，这扇门外，绝对没有活人。 | Medium two-shot inside a cramped dim security booth, 60-year-old weathered old man Lao Zhou handing an old brass flashlight and yellow notebook to young man Chen Yan, eerie red lantern light casting harsh shadows across Lao Zhou's cloudy unsettling eyes |
| 04 | 静态精绘 | zoom_out | 陈砚 | 陈砚: 无论谁敲门，不管声音多像你认识的人，绝不开门。 | Overhead close-up of an old flashlight beam illuminating the first blood-red line on weathered paper on a wooden desk, dusty thermos cup and rusted keys beside it, stark high-contrast chiaroscuro lighting |
| 05 | 静态精绘 | zoom_in | 陈砚 | 陈砚: 十二点整，老周刚下山没五分钟，屋里的灯突然闪了一下。 | Close-up of an antique wall clock striking exactly 00:00 midnight in the dark guardhouse, flickering overhead fluorescent bulb casting cold greenish-blue flashes, Chen Yan's silhouette tensing in the foreground |
| 06 | 【高潮 I2V 动态】 | zoom_in | 无 | 陈砚: 紧接着，厚重的铁门外，响起了三声极慢的敲门声。 | Atmospheric medium shot of a heavy rusted green iron door at night, eerie white fog seeping slowly through the bottom crack of the door along with dark crimson damp stains, subtle vibration on the metal surface as something knocks slowly from outside |
| 07 | 静态精绘 | zoom_in | 红伞女人 | 红伞女人: 大哥开开门吧，我上山祭祖迷路了，外面雨好冷，求你让我进去躲躲。 | Eerie misty exterior shot just outside the guardhouse door, back-lit silhouette of a pale Chinese woman in a rain-soaked antique dark crimson cheongsam holding a tattered oiled-paper red umbrella, head tilted slightly toward the iron door, dense cemetery fog swirling around her |
| 08 | 静态精绘 | zoom_in | 陈砚 | 陈砚: 我没出声，屏住呼吸，慢慢把眼睛贴上了门上的猫眼。 | Tight side-profile close-up of Chen Yan pressing his eye cautiously against the rusted brass peephole of the iron door, sweat bead on his temple, cold blue-indigo shadows and tense focused expression |
| 09 | 【高潮 I2V 动态】 | zoom_out | 红伞女人 | 陈砚: 猫眼里，她正对着我笑，可我往下一看，她的两只绣花鞋，脚尖完全朝后，离地三寸！ | Distorted fish-eye peephole POV looking outside at the pale woman in crimson cheongsam smiling unnaturally wide with unblinking black eyes, camera tilting sharply downward in horror to reveal her embroidered red shoes pointing backwards and floating three inches above the wet stone ground |
| 10 | 静态精绘 | zoom_in | 红伞女人, 陈砚 | 陈砚: 她发现我看穿了，门外笑声骤停，可门内的反锁插销，却自己往回滑开了！ | Dramatic split-focus close-up inside the guardhouse: the heavy rusted iron door bolt sliding open by itself with metallic tension, while through the tiny peephole a single pale unblinking eye stares directly back inside, high-impact horror cliffhanger |
