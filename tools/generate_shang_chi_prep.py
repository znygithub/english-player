#!/usr/bin/env python3
"""Generate 10 rich, CEFR B1-B2 tailored interactive HTML Pre-Listening Prep Guides
for Shang-Chi (E01..E10) into /Users/neil/english-player/library/prep/shang-chi/."""
from __future__ import annotations

import html
from pathlib import Path

OUT_DIR = Path("/Users/neil/english-player/library/prep/shang-chi")
OUT_DIR.mkdir(parents=True, exist_ok=True)

GUIDES = [
    {
        "num": 1,
        "title": "San Francisco Life & Breakfast",
        "title_zh": "旧金山生活与家庭早餐",
        "duration": "4m08s · 93 句",
        "level": "B1+ → B2",
        "accent": "标准北美英语 + 加州年轻人快语速吐槽（Awkwafina 语速较快、连读密集）",
        "scene": "尚恩（Shaun）和死党凯蒂（Katy）在旧金山费尔蒙特酒店当泊车员。凯蒂一时兴起抢开客人的豪车兜风；晚上和老同学聚餐被催“正经工作”，次日早上在凯蒂家吃早饭又被妈妈催着换工作。",
        "vocab": [
            ("valet (driver)", "/ˈvæleɪ/", "B2", "酒店泊车员", "注意法语外来词，结尾 t 不发音，读作 'va-lay'。"),
            ("in debt", "/ɪn det/", "B1", "负债、欠债", "b 不发音；片中搭配 for the rest of our lives（这辈子都还不清）。"),
            ("NASCAR / Jeff Gordon", "/ˈnæskɑːr/", "文化梗", "美国纳斯卡赛车 / 传奇冠军", "凯蒂自称 Asian Jeff Gordon，用来吹嘘自己车技一流。"),
            ("get picked on", "/pɪkt ɒn/", "B2", "被欺负、被针对", "比 bullied 更口语化的校园高频短语。"),
            ("get all up in one's face", "口语", "俚语", "气势汹汹贴脸挑衅", "形容恶霸凑到脸前准备动手。"),
            ("swipe", "/swaɪp/", "B2", "顺手牵羊、偷走", "片中指凯蒂顺走了恶霸野马跑车（Mustang）的钥匙。"),
            ("joyride", "/ˈdʒɔɪraɪd/", "B2", "偷车/开快车兜风", "常见搭配 go on a joyride。"),
            ("live up to one's potential", "/pəˈtenʃl/", "B2", "发挥自己的潜能、不辜负天赋", "老同学 Soo 劝两人别浪费名校学历的经典表达。"),
            ("honours degree", "/ˈɒnəz dɪˈɡriː/", "B2", "荣誉学位", "指凯蒂从 UC Berkeley 拿到的高含金量学位。"),
            ("parallel park", "/ˈpærəlel pɑːrk/", "B2", "侧方位停车", "凯蒂反击老同学时吐槽她连侧方停车都不会。"),
            ("early shift", "/ˈɜːrli ʃɪft/", "B1+", "早班", "轮班工作常用：early shift / night shift。"),
            ("crampy", "/ˈkræmpi/", "B2", "抽筋的、发酸的", "来自 cramp（抽筋），凯蒂弟弟找借口偷懒说空腹干活腿会抽筋。"),
            ("move on", "/muːv ɒn/", "B1", "向前看、走出过去", "片中母女围绕“走出亲人离世的悲伤”展开东西方观念碰撞。"),
            ("on that note", "短语", "B2", "说到这儿 / 趁这个话头", "极其地道的转移话题或顺势告辞开场白。"),
        ],
        "traps": [
            ("we're gonna be jobless", "going to 弱读成 gonna，连读极快"),
            ("what's that supposed to mean?", "supposed to 连读作 /səˈpoʊstə/，t 音吞掉"),
            ("would've wanted you to", "would have 缩读成 /ˈwʊdəv/，听起来像 would of"),
            ("on an empty stomach", "连读作 /ɒnən ˈempti/，容易漏听冠词 an"),
        ],
        "questions": [
            ("高中时凯蒂是怎么帮尚恩解围、顺便两人成为好朋友的？", "她冲到恶霸中间大喊《加州旅馆》歌词制造混乱，还顺走了对方的野马车钥匙去兜风。"),
            ("聚餐时老同学 Soo 为什么替凯蒂和尚恩着急？", "她觉得凯蒂有伯克利荣誉学位、尚恩会四种语言，当泊车员太浪费潜能了。"),
            ("早饭时凯蒂的妈妈怎么评价 “moving on（向前看）”？", "她说那是美国人的观念，并强调外公远渡重洋不是为了让凯蒂一辈子给人泊车。"),
        ],
    },
    {
        "num": 2,
        "title": "Bus Ambush & Packing for Macau",
        "title_zh": "巴士激战与准备去澳门",
        "duration": "7m12s · 72 句",
        "level": "B1+ → B2",
        "accent": "美式街头口语 + 网红直播腔（Klev 语速快、俚语多）+ 情绪爆发对话",
        "scene": "早高峰公交车上，十环帮杀手突然袭击尚恩并索要绿色吊坠。尚恩被迫展现惊人功夫，旁边网红 Klev 全程直播；失控巴士冲下旧金山斜坡，凯蒂紧急接手方向盘。脱险后凯蒂冲到尚恩家逼问真相，并决定陪他飞去澳门找妹妹。",
        "vocab": [
            ("pendant", "/ˈpendənt/", "B2", "项链吊坠", "全片关键线索：母亲留给兄妹俩的绿色玉坠。"),
            ("as a youth", "/juːθ/", "B2", "年少时、年轻那会儿", "网红 Klev 装模作样吹牛说自己小时候练过武术。"),
            ("grade this fight", "/ɡreɪd/", "B1+", "给这场打斗打分点评", "grade 作动词表示“评分、评级”。"),
            ("my bad", "口语", "B1", "我的错、不好意思", "美式极高频道歉口语，比 I'm sorry 更随意。"),
            ("bus driver is down", "口语", "B2", "司机倒下了/失去意识", "动作片高频用法：man down / driver is down。"),
            ("make a hard right", "短语", "B2", "猛打方向盘右转", "hard right / hard left 指打死方向盘急转。"),
            ("deserve what's coming", "/dɪˈzɜːrv/", "B2", "活该遭到报应", "反派放狠话常用句式：you deserve what's coming (to you)。"),
            ("go after", "短语", "B1+", "追击、盯上某人", "尚恩说杀手下一个目标就是妹妹（going after my sister）。"),
            ("machete", "/məˈʃeti/", "C1", "大砍刀", "注意重音在第二音节，凯蒂形容断臂刀客手臂上装了把大砍刀。"),
            ("chop in half", "/tʃɒp/", "B2", "劈成两半", "chop our bus in half（把公交车劈成两截）。"),
            ("never wanted to push", "/pʊʃ/", "B2", "一直不想逼问你", "push 在人际关系中常表示“催促、逼问隐私”。"),
        ],
        "traps": [
            ("Yo, what up, y'all? Comin' at you live", "街头直播开场白，what's up 缩成 what up，-ing 丢 g"),
            ("What the hell's going on?", "hell is 缩读，情绪激动时连成一片"),
            ("You really wanna talk about this now?", "want to → wanna，句尾降调带反问吐槽"),
            ("I'm not gonna handle this", "going to → gonna"),
        ],
        "questions": [
            ("公交车上的网红 Klev 为什么敢凑这么近拍视频？", "他说自己年少时练过武术，想现场直播给这场打斗打分。"),
            ("尚恩为什么必须立刻飞去澳门？", "因为吊坠被抢了，他怀疑父亲派的杀手下一个会去找在澳门的妹妹。"),
            ("凯蒂为什么坚持要跟着一起去澳门？", "她和尚恩认识半辈子，刚经历大砍刀劈公交车，绝不接受他一句“回来再解释”就独自消失。"),
        ],
    },
    {
        "num": 3,
        "title": "Plane to Macau & Golden Daggers Club",
        "title_zh": "飞往澳门与金匕首俱乐部",
        "duration": "7m02s · 122 句",
        "level": "B2",
        "accent": "舒缓叙述 + 飞机冷幽默 + 澳门黑市主持人油滑美式口音（Jon Jon）",
        "scene": "飞往澳门的航班上，尚恩向凯蒂坦白了 7 岁受训、14 岁逃离的过去以及真名“尚气”的乌龙改名史。落地澳门后两人闯入神秘地下格斗俱乐部“金匕首”，尚气被网红视频认成“巴士男孩”，意外签下生死状被推上擂台。",
        "vocab": [
            ("from sunup to sundown", "/ˈsʌnʌp/", "B2", "从日出到日落（一整天）", "等同于 from sunrise to sunset，更有画面感。"),
            ("assignment", "/əˈsaɪnmənt/", "B2", "任务、差事", "学校里指作业，特工/杀手语境里指“暗杀/秘密任务”。"),
            ("go through with it", "短语", "B2", "咬牙做完、付诸实施", "凯蒂问他最后到底有没有执行那个任务（极其高频！E09 还会再出现）。"),
            ("dump on someone", "/dʌmp/", "B2", "一股脑全倾倒给某人", "a lot to dump on you（一下子给你灌这么多沉重信息）。"),
            ("go into hiding", "短语", "B2", "藏匿起来、隐姓埋名", "凯蒂疯狂吐槽他躲追杀竟然把 Shang 改成 Shaun。"),
            ("up to code", "短语", "C1", "符合安全规范", "凯蒂坐摇摇晃晃的建筑外挂电梯时的反话吐槽。"),
            ("viral star", "/ˈvaɪrəl/", "B2", "爆红网红", "viral 原指病毒式传播，指巴士打斗视频三天两百万播放。"),
            ("dark web", "短语", "B2", "暗网", "Jon Jon 炫耀每场格斗都在暗网全球直播下注。"),
            ("place bets / as we speak", "短语", "B2", "下注 / 就在此时此刻", "as we speak 非常地道，强调“就在此刻正在发生”。"),
            ("at the last minute / slot", "/slɒt/", "B2", "最后一刻 / 名额、档期", "刚才临时退赛了一名拳手，于是把名额给了尚气。"),
            ("back out", "短语", "B2", "打退堂鼓、临阵反悔", "too late to back out now（现在想退赛太晚了）。"),
            ("roster", "/ˈrɒstər/", "C1", "参赛名单、花名册", "Your name's on the roster（你的名字已经在赛程表上了）。"),
            ("what's our cut?", "/kʌt/", "B2", "我们能分几成/拿多少提成？", "cut 在商业/分赃语境里指“分成、份额”。"),
        ],
        "traps": [
            ("I would've asked him...", "would have → /ˈwʊdəv/，后面紧接空姐打断 Beef or vegetarian?"),
            ("'Cause that's all you have", "because 吞掉前音节只剩 'cause /kəz/"),
            ("you gotta fight your way", "have got to → gotta /ˈɡɒtə/"),
            ("I speak A-B-C", "调侃词：American-Born Chinese（美籍华裔英语）"),
        ],
        "questions": [
            ("航班上空姐问要牛肉还是素食时，发生了什么搞笑的对话？", "鸡肉没了，两人都选了素食，结果空姐发现素食也没了，最后只能全要牛肉。"),
            ("凯蒂为什么疯狂吐槽尚气的化名 “Shaun”？", "从 Shang 改成 Shaun 几乎没换，就像 Michael 改成 Mishael 一样容易被爸爸找到。"),
            ("尚气为什么不想打擂台却不得不上场？", "进门时他不知情签了参赛协议，庄庄说赌注已经涌进来、不能退赛，还答应打完帮他找妹妹。"),
        ],
    },
    {
        "num": 4,
        "title": "Xialing & Scaffolding Escape",
        "title_zh": "重逢夏灵与脚手架逃亡",
        "duration": "5m58s · 57 句",
        "level": "B1+ → B2",
        "accent": "干脆利落的美式口语（夏灵语速平稳清晰）+ 紧张逃亡短促喊话",
        "scene": "擂台对手竟然就是妹妹夏灵！赛后兄妹在后台对峙：夏灵怨恨哥哥当年说“三天就回来”却一去六年，也否认寄过明信片。话音未落十环帮突袭俱乐部，三人在澳门高楼外的竹脚手架上展开惊险逃亡。",
        "vocab": [
            ("bet against", "/bet/", "B2", "押某人输", "尚气发现凯蒂赢了一堆钱，震惊她居然押自己输。"),
            ("badass", "/ˈbædæs/", "俚语", "酷毙了、狠角色", "美剧极高频夸人词，凯蒂瞬间变身夏灵小迷妹。"),
            ("ambush", "/ˈæmbʊʃ/", "B2", "伏击、埋伏袭击", "The Ten Rings ambushed us in San Francisco。"),
            ("shrine", "/ʃraɪn/", "B2", "祠堂、神龛、灵位", "夏灵说自己当年一直在妈妈的灵位前苦等哥哥回来。"),
            ("on my own", "短语", "B1", "靠自己、独自一人", "I built this place on my own（这个地方是我一手打拼出来的）。"),
            ("out of options", "/ˈɒpʃnz/", "B2", "走投无路、没有别的选择", "we're out of options，逼着恐高的凯蒂爬竹脚手架。"),
            ("hop in", "/hɒp/", "B1+", "跳进去、麻利上车/进电梯", "比 get in 更轻快口语化。"),
            ("buy some time", "短语", "B2", "争取一点时间", "I'll buy you some time（我来拖住他们，给你争取时间）。"),
            ("leave someone for dead", "短语", "B2", "见死不救、任人自生自灭", "凯蒂以为夏灵弃他们不顾，喊出 You left us for dead!"),
            ("make you soft", "/sɒft/", "B2", "把你养娇气了/变心软了", "反派嘲讽尚气在美国待久了身手退化：Did America make you soft?"),
        ],
        "traps": [
            ("Where'd you get all that money?", "Where did you 连读成 /ˈweərdʒə/"),
            ("Gotcha!", "Got you 缩读成 /ˈɡɒtʃə/，意为“抓住你了！”"),
            ("Screw you! / Oh, hell no.", "情绪激动时的美式强烈拒绝口语"),
        ],
        "questions": [
            ("夏灵为什么不领尚气的情、甚至说不需要他？", "哥哥当年走时承诺三天回来，结果一走六年，夏灵独自打拼建起了格斗俱乐部。"),
            ("兄妹俩聊到明信片时发现了什么不对劲的地方？", "夏灵根本没寄过那张明信片——这意味着是父亲设局把尚气引到澳门的。"),
            ("在竹脚手架上，凯蒂面临危险时唱了哪首歌来镇定/转移注意力？", "又一次唱起了《Hotel California（加州旅馆）》。"),
        ],
    },
    {
        "num": 5,
        "title": "Ten Rings Compound & Wenwu Speech",
        "title_zh": "十环基地与文武英文演讲",
        "duration": "4m16s · 57 句",
        "level": "B2 → C1",
        "accent": "梁朝伟极具磁性的慢速沉稳英文（发音清晰、用词考究，极佳精听素材！）",
        "scene": "三人被带回十环帮总部。凯蒂和夏灵在房间聊起夏灵 16 岁离家创业的往事；随后父亲文武在书房面对尚气和凯蒂，发表了全片最经典的英文独白——讽刺美国恐怖分子偷用“十环”名号、胡乱起名“满大人（橘子/鸡肉菜）”，并深情道出自己遇到母亲后的改变。",
        "vocab": [
            ("on a whole 'nother level", "口语", "俚语", "完全不在一个量级上", "a whole other level 的美式口语变形，形容文武气场太吓人。"),
            ("remind someone of", "/rɪˈmaɪnd/", "B1+", "让某人想起……", "文武不敢看夏灵，因为她长得太像去世的母亲。"),
            ("empire", "/ˈempaɪər/", "B2", "帝国、商业版图", "夏灵金句：爸爸不让我进他的帝国，我就自己建一个。"),
            ("sacred", "/ˈseɪkrɪd/", "B2", "神圣的、庄严的", "文武问凯蒂中文名（瑞文），说 Names are sacred（名字是神圣的）。"),
            ("boogeyman", "/ˈbʊɡimæn/", "C1", "吓唬人的假想敌/恶魔", "原指用来吓小孩的妖怪，引申为政客制造的替罪羊恶魔。"),
            ("bring ... to its knees", "短语", "C1", "使……屈服、彻底击垮", "bring your country to its knees（让你们国家屈膝投降）。"),
            ("appropriate (v.)", "/əˈprəʊprieɪt/", "C1", "挪用、盗用（名词/文化）", "注意！作动词时结尾读 /-eɪt/，不是形容词“合适的”，意为“盗用十环名号”。"),
            ("figurehead", "/ˈfɪɡərhed/", "C1", "傀儡首领、名义上的头目", "指《钢铁侠3》里被推出来当幌子的假满大人。"),
            ("The Mandarin", "/ˈmændərɪn/", "文化梗", "满大人 / 橘子 / 糖醋鸡菜名", "文武冷幽默一词三关：美国人竟然被一颗橘子（mandarin orange）吓坏了。"),
            ("worth growing old for", "短语", "B2", "值得为之携手变老的人/事", "全片最动人的英文金句之一。"),
        ],
        "traps": [
            ("appropriate (v.) vs appropriate (adj.)", "听力重音不变，但动词尾音是清脆的 /-eɪt/，结合上下文指“盗用”"),
            ("He always treat you like that?", "口语省略助动词 Did，开头直接主语提问"),
            ("I've had many names throughout my life", "throughout /θruːˈaʊt/ 连读流畅，文武语速慢非常适合跟读模仿"),
        ],
        "questions": [
            ("夏灵当年为什么不能跟男孩们一起练武，她是怎么变强的？", "父亲不许女孩进练武场，她就偷偷观察所有人的招式，靠自学练得比他们还强。"),
            ("文武为什么嘲笑“满大人（The Mandarin）”这个外号？", "他说那是美国恐怖分子盗用十环帮名号后随便编的，听起来像一道鸡肉菜，结果美国人居然被一颗橘子吓坏了。"),
            ("文武说谁是世上唯一叫他真名 “Wenwu” 的人？", "只有尚气和夏灵的母亲（映丽）。"),
        ],
    },
    {
        "num": 6,
        "title": "Dungeon & Trevor Slattery",
        "title_zh": "地牢与特雷弗 / 莫里斯",
        "duration": "6m11s · 113 句",
        "level": "B2 → C1",
        "accent": "本·金斯利纯正利物浦/英国戏剧腔（英式俚语密集、莎士比亚台词彩蛋！）",
        "scene": "兄妹与凯蒂被关进地牢，撞见了当年假扮“满大人”的过气英国演员特雷弗·斯拉特里——他靠即兴演《麦克白》捡回一条命，还养了一只没有脸的神奇灵兽“莫里斯（帝江）”。莫里斯能带路穿过竹林迷宫去大罗村，众人遂从夏灵熟知的地下密道冲进车库准备劫车逃亡。",
        "vocab": [
            ("therapist / delusions", "/dɪˈluːʒnz/", "B2+", "心理治疗师 / 妄想症", "凯蒂吐槽本来以为尚气爸爸该看心理医生，结果龙吐出了水地图。"),
            ("dimension", "/daɪˈmenʃn/", "B2", "维度、平行空间", "another dimension（另一个维度里的神秘村庄）。"),
            ("monologue", "/ˈmɒnəlɒɡ/", "C1", "（戏剧）独白", "特雷弗说自己一直在排练欢迎晚宴的独白。"),
            ("facile / trite", "/ˈfæsaɪl/ /traɪt/", "C1+", "肤浅的 / 陈词滥调的", "英国老戏骨自嘲接“恐怖分子”角色太俗套。"),
            ("times were lean", "/liːn/", "C1", "日子紧巴、手头拮据", "lean 本意是瘦的，指经济拮据、没戏拍的时期。"),
            ("unflattering portrait", "/ʌnˈflætərɪŋ/", "C1", "丑化的形象/不讨喜的刻画", "特雷弗委婉承认自己演的“满大人”是对文武的丑化。"),
            ("just deserts", "/dɪˈzɜːrts/", "C1", "应得的报应/自食其果", "高频陷阱词！不是甜点，发音同 desserts，指每个人都得到了应有的下场。"),
            ("serve time / get clean", "短语", "B2", "服刑坐牢 / 戒毒戒酒变清醒", "特雷弗说坐联邦监狱反而帮他戒掉了恶习、重拾表演热情。"),
            ("weekly gigs / jester", "/ɡɪɡ/ /ˈdʒestər/", "B2+", "每周演出 / 宫廷弄臣（小丑）", "靠给十环帮手下演莎剧保住了性命。"),
            ("hallucinating", "/həˈluːsɪneɪtɪŋ/", "C1", "产生幻觉", "特雷弗以为莫里斯只是自己关太久产生的幻觉。"),
            ("fab / yonks ago", "/jɒŋks/", "英式俚语", "太棒了（fabulous）/ 很久很久以前", "超级地道的英国口语：gone mad yonks ago（早就疯了）。"),
            ("worse odds", "/ɒdz/", "B2", "更低的胜算/更悬的概率", "凯蒂说自己干过比 90% 胜算更蠢的事。"),
            ("straight shot / carsick", "短语", "B2", "一条直线直通 / 晕车", "特雷弗逃命还不忘抢副驾驶，说自己坐后排会晕车。"),
        ],
        "traps": [
            ("Wake Duncan with thy knocking...", "莎士比亚《麦克白》古英语台词，听出戏剧氛围即可，不必逐字纠结"),
            ("governor's kids", "英式口语 guv'nor 指“老大/老板”，这里指文武"),
            ("I'd have gone mad yonks ago", "英音连读 /aɪdəv ɡɒn mæd/，注意 yonks = ages"),
        ],
        "questions": [
            ("特雷弗当年差点被文武处决，是怎么保住小命的？", "被绑起来时他即兴演了一段莎士比亚《麦克白》，十环帮手下看得欲罢不能，于是留他当“每周驻场演员”。"),
            ("为什么特雷弗看到主角们也能看见莫里斯时欣喜若狂？", "因为之前他一直以为莫里斯是自己关在地牢里发疯产生的幻觉。"),
            ("众人是怎么逃出地牢、打算怎么离开基地的？", "夏灵知道爸爸在基地底下修了一套密道，直接通往地下车库，准备开车冲出去。"),
        ],
    },
    {
        "num": 7,
        "title": "Escape Through the Bamboo Forest",
        "title_zh": "逃离基地与穿越竹林迷宫",
        "duration": "5m50s · 76 句",
        "level": "B2",
        "accent": "英式幽默独白（特雷弗）+ 紧张高速飙车指令对话",
        "scene": "刷掌纹冲出车库后，四人驱车来到会自行移动的神奇竹林入口。等待时机时特雷弗一本正经分享自己当年因为看了《人猿星球》以为真猴子会骑马才立志当演员的离奇往事。随后莫里斯发出指令，凯蒂驾驶宝马在瞬息万变的竹林缝隙中生死冲刺，穿过瀑布终于抵达大罗村！",
        "vocab": [
            ("artistry", "/ˈɑːrtɪstri/", "C1", "精湛艺术造诣", "特雷弗用极其崇高的词形容《人猿星球》。"),
            ("unfold before one's very eyes", "/ʌnˈfəʊld/", "B2+", "在眼前徐徐展开", "书面与演讲极常用，表达亲眼见证奇迹。"),
            ("pet", "/pet/", "英式俚语", "宝贝、乖孩子", "英国北部（利物浦/纽卡斯尔）长辈对小孩的亲昵称呼，不是宠物！"),
            ("can't get my head round it", "英式短语", "B2+", "至今想不明白、理解不了", "美式常说 wrap my head around it，英式说 get my head round it。"),
            ("cripple", "/ˈkrɪpl/", "C1", "重创、使陷入瘫痪", "凯蒂吐槽他用演技把美国政府吓瘫痪了。"),
            ("transitory vessel", "/ˈtrænzətəri ˈvesl/", "C1+", "暂时的媒介/传声筒", "特雷弗故意拽文，说自己只是莫里斯无限智慧的传话筒。"),
            ("infinite wisdom", "/ˈɪnfɪnət/", "B2", "无穷的智慧", "前面吹得天花乱坠，下一秒突然一句 Oh, you can go 反差拉满。"),
            ("stay in the pocket", "/ˈpɒkɪt/", "B2", "保持在安全空隙/通道里", "pocket 原指口袋，这里指竹林移动时瞬间打开的安全通道。"),
            ("five metres / in feet", "生活", "B1+", "5 米 / 换算成英尺是多少", "英美度量衡经典笑点：美国人凯蒂不懂米，尚气答“近得要命！”。"),
            ("bloody hell / old mates", "英式俚语", "B2", "见鬼/天哪 / 老伙计", "特雷弗看到浑身着火的凤凰鸟脱口而出的纯正英式感叹。"),
        ],
        "traps": [
            ("What do you think I'm doing?", "快速反问连读 /wʌdəjə θɪŋk aɪm ˈduːɪŋ/"),
            ("You might wanna hurry up", "want to → wanna，英音略带礼貌的催促"),
            ("Really fricking close", "fricking = freaking（委婉版 f-word，表示“非常、极其”）"),
        ],
        "questions": [
            ("特雷弗当年是因为哪部电影、什么搞笑误会决定当演员的？", "1968 年看《人猿星球》时以为是真猴子学会了骑马演戏，妈妈告诉他“那是演出来的”，他大受震撼决定当演员。"),
            ("穿越移动竹林时，特雷弗反复叮嘱凯蒂的四个字是什么？如果没做到会怎样？", "“Stay in the pocket（待在安全空隙里）”，否则“森林会把我们吞掉”。"),
            ("穿过瀑布后特雷弗看到了什么神奇景象？", "浑身着火的鸟（凤凰），莫里斯说那是他的老伙计，在这儿很正常。"),
        ],
    },
    {
        "num": 8,
        "title": "Arriving in Ta Lo & Training",
        "title_zh": "大罗村起源与射箭 / 功夫训练",
        "duration": "8m56s · 88 句",
        "level": "B2",
        "accent": "杨紫琼优雅沉稳的国际英文（节奏极佳、吐字清晰）+ 凯蒂自我剖析日常美音",
        "scene": "小姨映南向尚气、夏灵和凯蒂娓娓道来大罗村四千年的历史：神龙“大守护者”曾助先祖将噬魂黑暗魔兽封印在黑暗之门后，而魔兽正伪装成亡妻的声音诱骗文武用十环破门。随后凯蒂在射箭场吐露自己“总是半途而废”的心结并获准练箭，尚气则向小姨学习母亲的太极功夫。",
        "vocab": [
            ("vouch for", "/vaʊtʃ/", "C1", "替……担保、作证", "特雷弗怕被当成敌人，赶紧说 Morris can vouch for me。"),
            ("sworn to protect / realm", "/swɔːrn/ /relm/", "C1", "立誓守护 / 界域、国度", "奇幻史诗高频词：sworn（swear 的过去分词）、realm。"),
            ("surpass", "/sərˈpæs/", "B2+", "超越、胜过", "大罗的城邦繁华程度超越了人类宇宙的任何城市。"),
            ("prosperity", "/prɒˈsperəti/", "B2+", "繁荣昌盛", "lived in peace and prosperity（安居乐业、繁荣和平）。"),
            ("devour", "/dɪˈvaʊər/", "C1", "吞噬、贪婪地吞掉", "比 eat 更有压迫感：devouring every soul in their path。"),
            ("decimate", "/ˈdesɪmeɪt/", "C1", "毁灭、重创（大片摧毁）", "After decimating our largest cities。"),
            ("no match for / turn the tide", "短语", "B2+", "不是对手 / 扭转战局", "两个绝佳四六级/雅思高频词组同时出现！"),
            ("dragon scales / armour", "/skeɪlz/", "B2", "龙鳞 / 铠甲", "scale 除“规模/体重秤”外，指鱼鳞、龙鳞。"),
            ("lure", "/lʊər/", "C1", "引诱、诱惑", "lured here by the voice（被门后的声音诱骗至此）。"),
            ("moderately", "/ˈmɒdərətli/", "B2", "中等程度地、稍微", "凯蒂坦白自己每次刚做到“还算不错”就会放弃。"),
            ("That was tight!", "/taɪt/", "俚语", "太帅了！太绝了！", "美式街头口语里 tight = cool / awesome，凯蒂射中靶子后兴奋大喊。"),
            ("offside", "/ˌɒfˈsaɪd/", "B2", "（足球）越位 / 过界", "特雷弗在场边充当球赛解说员喊越位。"),
            ("legacy / prolong", "/ˈleɡəsi/ /prəˈlɒŋ/", "B2+", "传承、遗产 / 延长、拖延", "小姨点醒尚气：你逃避不了家族的传承，躲避只会延长痛苦（prolongs the pain）。"),
        ],
        "traps": [
            ("Dweller-in-Darkness", "专有名词：黑暗魔兽/噬魂者，知道是谁即可不卡壳"),
            ("If you aim at nothing, you hit nothing", "全片最凝练的一句哲理金句，非常适合背诵"),
            ("a product of all who came before you", "product 这里指“结晶、产物”，指你是所有先辈血脉的延续"),
        ],
        "questions": [
            ("小姨解释文武为什么坚信妻子还活着、被关在门后？", "门后的黑暗魔兽会模仿人内心最渴望的声音，引诱拥有十环力量的文武替它们砸开封印。"),
            ("凯蒂在射箭场倾诉了自己一直以来最大的人生困惑是什么？", "她觉得自己每次刚把一件事做到“还行”就会半途而废，不敢追逐真正容易让人失望的目标。"),
            ("小姨最后对尚气说的核心忠告是什么？", "不管好坏，父母的血脉传承都是你的一部分；别再躲藏，躲避只会延长痛苦。"),
        ],
    },
    {
        "num": 9,
        "title": "Night Confession & Battle for Ta Lo",
        "title_zh": "深夜坦白与大罗保卫战",
        "duration": "4m35s · 45 句",
        "level": "B2",
        "accent": "低沉真挚的情感独白 + 战场高能呐喊（背景音效较强，极佳抗噪精听训练！）",
        "scene": "大战前夜，尚气在台阶上向凯蒂坦白了藏在心底多年的秘密：14 岁那年他撒了谎，其实他真的杀了那个害死母亲的头目，并立誓明天要亲手杀了父亲。次日大战爆发，尚气在战场上怒斥父亲；而黑暗之门被破、噬魂怪倾巢而出，夏灵说服断臂刀客与十环帮放下恩怨联手御敌。",
        "vocab": [
            ("responsible for", "/rɪˈspɒnsəbl/", "B1+", "对……负责、是……的罪魁祸首", "the man responsible for killing your mother。"),
            ("go through with it", "短语", "B2", "最终狠下心执行了", "呼应 E03 飞机上的问题，尚气承认当年撒谎说没下手。"),
            ("assassin", "/əˈsæsɪn/", "B2+", "刺客、杀手", "注意重音在第二音节 /ə-SAS-in/。"),
            ("send someone on a hit", "/hɪt/", "俚语", "派某人去执行暗杀", "黑帮电影高频词：a hit = 一次买凶/定点暗杀。"),
            ("messed up", "短语", "B2", "糟糕透顶、扭曲荒谬的", "凯蒂心疼尚气：14 岁派儿子去杀人，你知道这有多荒谬吗？"),
            ("choose X over Y", "短语", "B2", "选择 X 而抛弃 Y", "You chose those damn rings over us（你选了那破十环而不是我们）。"),
            ("want anything to do with", "短语", "B2", "想和……扯上任何关系", "极其地道的否定/反问句型：你凭什么觉得她还愿意见你？"),
            ("breach the gate", "/briːtʃ/", "C1", "攻破、冲破大门", "军事/动作片高频词：He breached the gate!"),
            ("fall for that", "短语", "B2", "上当、信以为真", "断臂刀客最初怀疑夏灵要合作是圈套：You think I'm going to fall for that?"),
            ("mighty", "/ˈmaɪti/", "B2", "强大的、威武的", "反派刚吹完 We are the mighty Ten Rings，下一秒就被噬魂怪打脸改口合作。"),
        ],
        "traps": [
            ("Been looking everywhere for ya", "省略 I've，you 弱读为 ya /jə/"),
            ("I'm gonna do what he trained me to do", "连读流畅，情绪压抑低沉"),
            ("Those things are gonna kill us all", "战场背景音大，专注抓主干 kill us all + work together"),
        ],
        "questions": [
            ("尚气在台阶上向凯蒂坦白了哪件之前撒过谎的事？", "他承认 14 岁那年其实真的完成了暗杀任务，所以一直愧疚觉得妈妈会讨厌现在的自己。"),
            ("凯蒂是怎么安慰尚气的？", "她点破“7 岁当杀手训练、14 岁派去杀人”完全是父亲的错，这太荒谬扭曲了。"),
            ("战场上的十环帮副手（断臂刀客）为什么突然改变主意下令放人合作？", "他刚夸完十环帮无所不能，立刻看到普通武器打不死噬魂怪、差点自己送命，只好改口合作。"),
        ],
    },
    {
        "num": 10,
        "title": "Memorial, Epilogue & Avengers Credits",
        "title_zh": "悼念、旧金山尾声与漫威双彩蛋",
        "duration": "5m36s · 86 句",
        "level": "B2 → C1",
        "accent": "庄重演讲 + 餐厅机关枪式美式逗趣聊天 + 复仇者科幻术语（王/班纳/惊奇队长）",
        "scene": "大战落幕，大罗村放河灯悼念逝者。回到旧金山餐厅，凯蒂和尚气绘声绘色向老同学吹嘘打巨龙救世界，对方完全以为两人在编段子嘲讽她；话音未落，至尊法师“王”开传送门把两人直接带走！彩蛋中，布鲁斯·班纳与惊奇队长分析十环竟是古老的宇宙信标；片尾彩蛋揭示夏灵没有解散十环帮，而是亲自坐上了首领宝座。",
        "vocab": [
            ("honour / ancestors", "/ˈænsestərz/", "B2", "缅怀致敬 / 先祖", "悼念演讲词，庄重清晰，极易听懂。"),
            ("mooch", "/muːtʃ/", "俚语", "蹭吃蹭喝的寄生虫/白嫖怪", "凯蒂脑海里回响妈妈骂自己 you little mooch，笑果满分！"),
            ("let her fly / hit it dead on", "短语", "B2+", "放箭射出 / 正中靶心", "dead on = 丝毫不差、正中目标。"),
            ("mock", "/mɒk/", "B2", "嘲笑、拿……开涮", "老同学以为他俩编故事报复自己上次说教：Are you done mocking me?"),
            ("shut down operations", "短语", "B2", "关停业务/解散组织", "尚气以为妹妹回去是为了关停爸爸的帮派（片尾彩蛋反转！）。"),
            ("get someone back for", "短语", "B2", "报复某人、扳回一城", "trying to get me back for what I said last time。"),
            ("this whole bit", "/bɪt/", "俚语", "这一整套段子/演的戏", "喜剧/美式口语里 bit 指“演的一出戏/搞笑段子”。"),
            ("Venmo (v.)", "/ˈvenmoʊ/", "文化梗", "用 Venmo 给某人转账", "美国版支付宝，直接当动词用：I'll Venmo you（待会我转账给你）。"),
            ("artefacts / codex", "/ˈɑːrtɪfækts/ /ˈkəʊdeks/", "C1", "古器物 / 古典法典手抄本", "王和班纳研究十环起源时的神秘学词汇。"),
            ("thermoluminescence", "/ˌθɜːrməʊluːmɪˈnesəns/", "C2", "热释光测年法", "班纳的硬核物理台词，听前扫一眼就不怕被这一个长词吓懵！"),
            ("beacon", "/ˈbiːkən/", "B2+", "信标、信号灯塔", "十环正在向宇宙深处发送某种神秘信号。"),
            ("a lot to take in / trajectory", "/trəˈdʒektəri/", "C1", "信息量很大需要消化 / 人生轨迹", "王告诫两人：从今以后你们的人生轨迹将彻底改变，没有回头路了。"),
        ],
        "traps": [
            ("I'd only learned how to shoot a bow, like, a day earlier", "凯蒂连珠炮式讲故事，注意抓主干 learned to shoot a bow + battlefield"),
            ("Kamehameha fireball", "龙珠梗：龟派气功火球！听出二次元彩蛋会心一笑"),
            ("Welcome to the circus", "班纳调侃“欢迎加入复仇者这个疯狂马戏团”"),
        ],
        "questions": [
            ("在旧金山餐厅，老同学为什么完全不信凯蒂和尚气救了世界？", "因为两周前他俩还在酒店赚小费泊车，她以为这是两人故意编段子回怼她上次的说教。"),
            ("布鲁斯·班纳和惊奇队长检查十环后，发现了哪两个惊人事实？", "十环既不是振金也不是齐塔瑞科技，年代远超一千年，而且此刻正像“信标（beacon）”一样向外发送信号。"),
            ("片尾第二个彩蛋发生了什么反转？", "夏灵并没有像尚气以为的那样解散十环帮，而是自己接管并重整了整个组织。"),
        ],
    },
]


def render_guide_html(g: dict) -> str:
    num = g["num"]
    ep_code = f"E{num:02d}"
    vocab_cards = []
    for idx, (word, ipa, tag, zh, note) in enumerate(g["vocab"]):
        tag_cls = "tag-c1" if ("C1" in tag or "C2" in tag) else ("tag-slang" if tag in {"俚语", "文化梗", "英式俚语"} else "tag-b2")
        vocab_cards.append(f"""
        <div class="v-card" onclick="toggleCard(this)" role="button" tabindex="0">
          <div class="v-top">
            <div>
              <span class="v-word">{html.escape(word)}</span>
              <span class="v-ipa">{html.escape(ipa)}</span>
            </div>
            <span class="v-tag {tag_cls}">{html.escape(tag)}</span>
          </div>
          <div class="v-reveal">
            <div class="v-zh">{html.escape(zh)}</div>
            <div class="v-note">{html.escape(note)}</div>
          </div>
          <div class="v-hint">点击查看释义</div>
        </div>""")

    trap_items = []
    for phrase, tip in g["traps"]:
        trap_items.append(f"""
        <li class="trap-item">
          <div class="trap-phrase">{html.escape(phrase)}</div>
          <div class="trap-tip">{html.escape(tip)}</div>
        </li>""")

    q_items = []
    for qi, (q, ans) in enumerate(g["questions"], 1):
        q_items.append(f"""
        <details class="q-item">
          <summary><span class="q-num">Q{qi}</span> {html.escape(q)}</summary>
          <p class="q-ans">{html.escape(ans)}</p>
        </details>""")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{ep_code} 听前预习 · {html.escape(g['title_zh'])}</title>
<style>
  :root {{
    --bg: #0b0e14;
    --card: #151a24;
    --card-2: #1d2432;
    --border: rgba(255,255,255,0.08);
    --text: #f1f5f9;
    --muted: #94a3b8;
    --blue: #3b82f6;
    --green: #22c55e;
    --gold: #f59e0b;
    --purple: #a855f7;
  }}
  * {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", sans-serif;
    line-height: 1.6;
    padding: 0 16px 48px;
  }}
  .wrap {{ max-width: 780px; margin: 0 auto; padding-top: 16px; }}
  .hero {{
    background: linear-gradient(145deg, #18233a 0%, var(--card) 100%);
    border: 1px solid rgba(59,130,246,0.32);
    border-radius: 18px;
    padding: 20px;
    margin-bottom: 18px;
  }}
  .badges {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
  .badge {{
    font-size: 12px; font-weight: 700; padding: 3px 10px; border-radius: 999px;
    background: rgba(59,130,246,0.18); color: #93c5fd;
  }}
  .badge.lvl {{ background: rgba(34,197,94,0.18); color: #86efac; }}
  .badge.blind {{ background: rgba(245,158,11,0.18); color: #fcd34d; }}
  h1 {{ margin: 0 0 4px; font-size: 22px; line-height: 1.3; }}
  .en-sub {{ color: var(--muted); font-size: 14px; margin: 0 0 14px; }}
  .scene-box {{
    background: rgba(0,0,0,0.22); border-radius: 12px; padding: 12px 14px;
    font-size: 14px; color: #dbe5f1; border: 1px solid var(--border);
  }}
  .accent-line {{ margin-top: 10px; font-size: 13px; color: var(--muted); }}
  .accent-line strong {{ color: #fde68a; font-weight: 600; }}

  .sec-head {{
    display: flex; align-items: center; justify-content: space-between;
    margin: 22px 0 12px;
  }}
  .sec-title {{ font-size: 16px; font-weight: 700; margin: 0; }}
  .toggle-all {{
    border: 1px solid var(--border); background: var(--card-2); color: #cbd5e1;
    border-radius: 999px; padding: 5px 12px; font-size: 12px; cursor: pointer;
  }}
  .v-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 10px; }}
  .v-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 13px 14px; cursor: pointer; transition: border-color .15s, background .15s;
  }}
  .v-card.open {{ border-color: rgba(59,130,246,0.45); background: #182030; }}
  .v-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }}
  .v-word {{ font-size: 16px; font-weight: 700; color: #f8fafc; display: inline-block; margin-right: 6px; }}
  .v-ipa {{ font-size: 12px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, monospace; }}
  .v-tag {{
    font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap;
  }}
  .tag-b2 {{ background: rgba(59,130,246,0.18); color: #93c5fd; }}
  .tag-c1 {{ background: rgba(168,85,247,0.22); color: #d8b4fe; }}
  .tag-slang {{ background: rgba(245,158,11,0.20); color: #fcd34d; }}
  .v-reveal {{ display: none; margin-top: 9px; padding-top: 9px; border-top: 1px solid var(--border); }}
  .v-card.open .v-reveal {{ display: block; }}
  .v-card.open .v-hint {{ display: none; }}
  .v-hint {{ margin-top: 6px; font-size: 12px; color: #64748b; }}
  .v-zh {{ font-size: 14px; font-weight: 600; color: #ffe49c; margin-bottom: 3px; }}
  .v-note {{ font-size: 12.5px; color: #cbd5e1; }}

  .trap-list {{ list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }}
  .trap-item {{
    background: var(--card); border: 1px solid var(--border); border-radius: 13px; padding: 12px 14px;
  }}
  .trap-phrase {{ font-size: 14.5px; font-weight: 700; color: #93c5fd; margin-bottom: 3px; }}
  .trap-tip {{ font-size: 13px; color: #cbd5e1; }}

  .q-list {{ display: grid; gap: 10px; }}
  details.q-item {{
    background: var(--card); border: 1px solid var(--border); border-radius: 13px; padding: 12px 14px;
  }}
  details.q-item summary {{
    cursor: pointer; font-size: 14px; font-weight: 600; color: var(--text); list-style: none;
  }}
  details.q-item summary::-webkit-details-marker {{ display: none; }}
  .q-num {{
    display: inline-block; font-size: 11px; font-weight: 700; color: #86efac;
    background: rgba(34,197,94,0.16); padding: 2px 7px; border-radius: 999px; margin-right: 6px;
  }}
  .q-ans {{
    margin: 10px 0 0; padding-top: 9px; border-top: 1px solid var(--border);
    font-size: 13.5px; color: #fde68a;
  }}
  .footer-tip {{
    margin-top: 22px; text-align: center; font-size: 12.5px; color: var(--muted);
    padding: 12px; border-radius: 12px; background: rgba(255,255,255,0.03);
  }}
</style>
</head>
<body>
<div class="wrap">
  <section class="hero">
    <div class="badges">
      <span class="badge">{ep_code} · {html.escape(g['duration'])}</span>
      <span class="badge lvl">CEFR {html.escape(g['level'])} 预习</span>
      <span class="badge blind">无台词剧透 · 保护盲听</span>
    </div>
    <h1>{html.escape(g['title_zh'])}</h1>
    <p class="en-sub">{html.escape(g['title'])}</p>
    <div class="scene-box">{html.escape(g['scene'])}</div>
    <div class="accent-line"><strong>口音与语速雷达：</strong>{html.escape(g['accent'])}</div>
  </section>

  <div class="sec-head">
    <h2 class="sec-title">核心生词与地道表达（{len(g['vocab'])} 个）</h2>
    <button class="toggle-all" id="toggle-all-btn" type="button" onclick="toggleAll()">全部展开</button>
  </div>
  <div class="v-grid">
    {''.join(vocab_cards)}
  </div>

  <div class="sec-head">
    <h2 class="sec-title">连读与快语速陷阱预警</h2>
  </div>
  <ul class="trap-list">
    {''.join(trap_items)}
  </ul>

  <div class="sec-head">
    <h2 class="sec-title">盲听前 3 个抓大意问题（听完再点开核对）</h2>
  </div>
  <div class="q-list">
    {''.join(q_items)}
  </div>

  <div class="footer-tip">
    听前扫一遍生词与连读陷阱即可开刷，不用背诵；遇到没听清的句子，盲听 3 遍后第 4 遍自动出英文、第 5 遍出中文。
  </div>
</div>
<script>
  let allOpen = false;
  function toggleCard(el) {{
    el.classList.toggle('open');
  }}
  function toggleAll() {{
    allOpen = !allOpen;
    document.querySelectorAll('.v-card').forEach(c => c.classList.toggle('open', allOpen));
    document.getElementById('toggle-all-btn').textContent = allOpen ? '全部收起自测' : '全部展开';
  }}
</script>
</body>
</html>
"""


def main() -> None:
    for g in GUIDES:
        out = OUT_DIR / f"e{g['num']:02d}.html"
        out.write_text(render_guide_html(g), encoding="utf-8")
        print(f"Wrote {out} ({out.stat().st_size:,} bytes)")
    print(f"Generated {len(GUIDES)} CEFR B1-B2 prep guides in {OUT_DIR}")


if __name__ == "__main__":
    main()
