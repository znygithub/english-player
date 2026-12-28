#!/usr/bin/env python3
"""Generate curated pure-English Speaking Notes cache into ~/.english-player/speaking-notes.json
covering Neil's real marked & high-replay sentences across The Queen's Gambit, Better Call Saul, and Shang-Chi."""
from __future__ import annotations

import json
from pathlib import Path

OUT_PATH = Path.home() / ".english-player" / "speaking-notes.json"
OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

NOTES = {
    # --- The Queen's Gambit (Marked yesterday!) ---
    "queens-gambit-e02#534": {
        "phrase": "took the liberty of",
        "simpleEn": "I went ahead and called without asking you first.",
        "zh": "我已经先替你打过电话/订好了。",
        "variations": [
            {"scene": "Friends · 约饭", "textEn": "I took the liberty of booking a table for us at 7.", "highlight": "booking a table for us"},
            {"scene": "Work · 会前", "textEn": "I took the liberty of sending you the draft before the meeting.", "highlight": "sending you the draft"},
        ],
        "echoNotes": {
            "bcs-s05-e05#402": {
                "simpleEn": "We went ahead and calculated the costs for you.",
                "zh": "我们已经先替您把账算好了。",
            }
        },
    },
    "queens-gambit-e03#131": {
        "phrase": "relapse",
        "simpleEn": "She got sick again right after getting better.",
        "zh": "恐怕她旧病又复发了。",
        "variations": [
            {"scene": "Daily · 破戒", "textEn": "I quit coffee for two weeks, then had a total relapse this morning.", "highlight": "relapse"},
            {"scene": "Health · 感冒", "textEn": "I thought my cold was gone, but I had a bit of a relapse.", "highlight": "relapse"},
        ],
        "echoNotes": {
            "desperate-housewives-s01-e22#156": {
                "simpleEn": "His condition got worse again last night.",
                "zh": "看来他昨晚病情又复发了。",
            }
        },
    },
    "queens-gambit-e02#271": {
        "phrase": "prescription",
        "simpleEn": "Take this doctor’s note to the pharmacy and pick up the medicine.",
        "zh": "帮我去药房按这个处方拿药。",
        "variations": [
            {"scene": "Pharmacy · 柜台", "textEn": "Hi, I’m here to pick up a prescription under my name.", "highlight": "pick up a prescription"},
            {"scene": "Daily · 顺路", "textEn": "I need to stop by the pharmacy to fill my prescription.", "highlight": "fill my prescription"},
        ],
        "echoNotes": {
            "desperate-housewives-s01-e12#773": {
                "simpleEn": "His wife misplaced her doctor’s medicine note.",
                "zh": "我太太让我打来问，她把处方单弄丢了。",
            },
            "bcs-s06-e13#681": {
                "simpleEn": "Are you currently on any doctor-prescribed medicine?",
                "zh": "您目前有在吃处方药吗？",
            },
        },
    },
    "queens-gambit-e01#223": {
        "phrase": "gloating",
        "simpleEn": "Smiling proudly and rubbing your win in my face.",
        "zh": "你很得意嘛 / 在幸灾乐祸。",
        "variations": [
            {"scene": "Friends · 打球赢了", "textEn": "Okay, you won — stop gloating!", "highlight": "stop gloating"},
            {"scene": "Daily · 怕凡尔赛", "textEn": "I'm not trying to gloat, I'm just really relieved it worked.", "highlight": "not trying to gloat"},
        ],
        "echoNotes": {
            "desperate-housewives-s01-e22#83": {
                "simpleEn": "Admitting they were showing off after winning and saying sorry.",
                "zh": "还洋洋得意地炫耀了一通，我道歉。",
            }
        },
    },
    "queens-gambit-e03#123": {
        "phrase": "commission",
        "simpleEn": "A percentage fee paid to someone for managing deals.",
        "zh": "也许你可以给我 10%，算作经纪人的佣金？",
        "variations": [
            {"scene": "Business · 抽成", "textEn": "The platform takes a 15% commission on every sale.", "highlight": "15% commission"},
            {"scene": "Work · 薪资", "textEn": "He gets a base salary plus commission.", "highlight": "commission"},
        ],
        "echoNotes": {
            "bcs-s05-e08#76": {
                "simpleEn": "The fee being charged is actually under 2%.",
                "zh": "算下来其实连 2% 的抽成都不到。",
            }
        },
    },
    "queens-gambit-e03#199": {
        "phrase": "only have myself to blame",
        "simpleEn": "If things go wrong, it’s completely my own fault.",
        "zh": "如果受伤了，也只能怪我自己。",
        "variations": [
            {"scene": "Daily · 熬夜起晚", "textEn": "I stayed up until 2 a.m., so I only have myself to blame.", "highlight": "only have myself to blame"},
            {"scene": "Work · 忘保存", "textEn": "I didn't back it up — I only have myself to blame.", "highlight": "only have myself to blame"},
        ],
        "echoNotes": {
            "bcs-s06-e03#29": {
                "simpleEn": "You want the gang to think Lalo’s trouble was my fault.",
                "zh": "你想让贩毒集团把拉罗的事怪到我头上。",
            }
        },
    },
    "queens-gambit-e02#520": {
        "phrase": "faintest idea",
        "simpleEn": "I had zero clue — I never imagined that at all.",
        "zh": "我完全没想到下棋还能挣钱。",
        "variations": [
            {"scene": "Daily · 没想到", "textEn": "I didn't have the faintest idea it took this long to build.", "highlight": "didn't have the faintest idea"},
            {"scene": "Friends · 不知道", "textEn": "Honestly, I haven't the faintest idea where he went.", "highlight": "haven't the faintest idea"},
        ],
        "echoNotes": {
            "bcs-s05-e08#152": {
                "simpleEn": "If I notice even the tiniest hint of trouble (whiff = tiny hint).",
                "zh": "只要我闻到哪怕一丝不对劲的苗头，",
            }
        },
    },
    "queens-gambit-e03#169": {
        "phrase": "intimidating",
        "simpleEn": "Making you feel nervous or small because it seems huge or tough.",
        "zh": "这不会让人发怵/有压迫感吗？",
        "variations": [
            {"scene": "Work · 见大人物", "textEn": "Presenting to the whole exec team felt a bit intimidating at first.", "highlight": "intimidating"},
            {"scene": "Daily · 学新东西", "textEn": "It looks intimidating, but it's actually super simple once you start.", "highlight": "intimidating"},
        ],
    },
    "queens-gambit-e03#208": {
        "phrase": "go hand in hand",
        "simpleEn": "Two things are closely connected and almost always show up together.",
        "zh": "创意和疯癫常常是密不可分、相伴而生的。",
        "variations": [
            {"scene": "Work · 速度与质量", "textEn": "Good design and simplicity usually go hand in hand.", "highlight": "go hand in hand"},
            {"scene": "Daily · 习惯", "textEn": "Good sleep and focus really go hand in hand.", "highlight": "go hand in hand"},
        ],
    },
    "queens-gambit-e02#266": {
        "phrase": "caught a cold",
        "simpleEn": "Started coming down with a common cold.",
        "zh": "我好像感冒了。",
        "variations": [
            {"scene": "Daily · 提醒穿衣", "textEn": "Grab a jacket — I don't want you to catch a cold.", "highlight": "catch a cold"},
            {"scene": "Work · 请假", "textEn": "I think I caught a cold on the flight back.", "highlight": "caught a cold"},
        ],
    },
    "queens-gambit-e02#288": {
        "phrase": "refills",
        "simpleEn": "Extra times you can pick up the same medicine without seeing the doctor again.",
        "zh": "她这个处方还可以续药三次。",
        "variations": [
            {"scene": "Cafe · 免费续杯", "textEn": "Do you guys do free refills on drip coffee?", "highlight": "free refills"},
            {"scene": "Pharmacy · 续药", "textEn": "Can I get a refill on this prescription?", "highlight": "get a refill"},
        ],
    },
    "queens-gambit-e02#482": {
        "phrase": "heat up",
        "simpleEn": "Warm up cold or frozen food so it’s ready to eat.",
        "zh": "帮我把冰箱里的鸡肉晚餐热一下，好吗？",
        "variations": [
            {"scene": "Home · 热剩菜", "textEn": "I'm just gonna heat up some leftovers for dinner.", "highlight": "heat up"},
            {"scene": "Home · 约饭", "textEn": "Why don't you heat up the soup while I set the table?", "highlight": "heat up"},
        ],
    },
    "queens-gambit-e02#542": {
        "phrase": "apiece",
        "simpleEn": "For each single item or each person.",
        "zh": "长途车票每张是 11.80 美元。",
        "variations": [
            {"scene": "Shopping · 单价", "textEn": "These peaches were only two dollars apiece.", "highlight": "apiece"},
            {"scene": "Friends · AA", "textEn": "If we split it four ways, it’s about twenty bucks apiece.", "highlight": "apiece"},
        ],
    },
    "queens-gambit-e03#132": {
        "phrase": "keep her in bed",
        "simpleEn": "The doctor wants her to stay resting in bed and not get up yet.",
        "zh": "医生要她再卧床休息几天。",
        "variations": [
            {"scene": "Health · 叮嘱休息", "textEn": "The doctor wants me to take it easy for a few more days.", "highlight": "for a few more days"},
            {"scene": "Daily · 家里人病了", "textEn": "I'm trying to keep him in bed until the fever breaks.", "highlight": "keep him in bed"},
        ],
    },
    "queens-gambit-e03#151": {
        "phrase": "until after the holidays",
        "simpleEn": "Not returning until the holiday break is completely over.",
        "zh": "她要等假期结束后才能回去。",
        "variations": [
            {"scene": "Work · 节后推进", "textEn": "Let's hold off on launching until after the holidays.", "highlight": "until after the holidays"},
            {"scene": "Daily · 节后约", "textEn": "He won't be back in town until after the holidays.", "highlight": "until after the holidays"},
        ],
    },
    # --- Shang-Chi (High replays!) ---
    "shang-chi-e08#7": {
        "phrase": "vouch for",
        "simpleEn": "Morris can back me up and confirm I’m telling the truth.",
        "zh": "莫里斯可以替我担保/作证。",
        "variations": [
            {"scene": "Work · 内推", "textEn": "She’s a solid engineer — I can definitely vouch for her.", "highlight": "vouch for her"},
            {"scene": "Food · 推荐", "textEn": "Try the ramen place downstairs, I can vouch for it.", "highlight": "vouch for it"},
        ],
        "echoNotes": {
            "desperate-housewives-s01-e20#358": {
                "simpleEn": "I literally just told people she’s trustworthy.",
                "zh": "我刚才还替她打包票了。",
            }
        },
    },
    "shang-chi-e10#75": {
        "phrase": "a lot to take in",
        "simpleEn": "It’s a lot of new info to process at once, so you’ll need to adapt to it.",
        "zh": "信息量很大一时消化不过来，但你得慢慢习惯。",
        "variations": [
            {"scene": "Work · 同步方案", "textEn": "I know that’s a lot to take in — let me know if you have questions.", "highlight": "a lot to take in"},
            {"scene": "Daily · 新工具", "textEn": "It feels weird at first, but you’ll get used to it fast.", "highlight": "get used to it"},
        ],
        "echoNotes": {
            "desperate-housewives-s01-e17#538": {
                "simpleEn": "You have to pause and let the truth sink in.",
                "zh": "但你必须得消化接受这个事实。",
            },
            "queens-gambit-e07#429": {
                "simpleEn": "It’ll start feeling normal soon.",
                "zh": "你会习惯的。",
            },
        },
    },
    "shang-chi-e10#24": {
        "phrase": "mocking",
        "simpleEn": "Making fun of someone in a sarcastic way.",
        "zh": "你们嘲讽够了没有？",
        "variations": [
            {"scene": "Friends · 开玩笑", "textEn": "Are you done teasing me, or are we gonna eat?", "highlight": "teasing me"},
            {"scene": "Daily · 澄清", "textEn": "Hey, I'm not mocking you — I genuinely think it's cool.", "highlight": "not mocking you"},
        ],
    },
    "shang-chi-e10#31": {
        "phrase": "get me back",
        "simpleEn": "Trying to get even or pay me back for something I did earlier.",
        "zh": "我懂了，你想为上回我说的话报复/找回场子。",
        "variations": [
            {"scene": "Friends · 恶作剧回击", "textEn": "Oh, you're just trying to get me back for last week!", "highlight": "get me back"},
            {"scene": "Daily · 报复回去", "textEn": "Wait till I get you back for eating my fries.", "highlight": "get you back"},
        ],
    },
    "shang-chi-e01#20": {
        "phrase": "picked on",
        "simpleEn": "Being teased, bullied, or singled out unfairly.",
        "zh": "当时我总被人欺负/针对。",
        "variations": [
            {"scene": "Daily · 聊童年", "textEn": "I used to get picked on in middle school for wearing glasses.", "highlight": "get picked on"},
            {"scene": "Friends · 护短", "textEn": "Hey, stop picking on him — he's trying his best.", "highlight": "picking on him"},
        ],
    },
    "shang-chi-e10#52": {
        "phrase": "Venmo you",
        "simpleEn": "Send you my share of the bill right away via payment app.",
        "zh": "我一会儿转你账（AA 结账超高频说法）。",
        "variations": [
            {"scene": "Friends · 饭后 AA", "textEn": "Go ahead and put it on your card — I'll Venmo you right now.", "highlight": "Venmo you"},
            {"scene": "Daily · 拼单", "textEn": "Let me know how much I owe you and I'll send it over.", "highlight": "how much I owe you"},
        ],
    },
    "shang-chi-e08#20": {
        "phrase": "taken them off",
        "simpleEn": "He has kept wearing them non-stop ever since she passed away.",
        "zh": "自从她去世后，他从来没摘下来过（注意连读：hasn't taken 'em off）。",
        "variations": [
            {"scene": "Daily · 戴手表/耳机", "textEn": "I got these headphones yesterday and I haven't taken them off since.", "highlight": "haven't taken them off"},
            {"scene": "Daily · 脱外套", "textEn": "It's warm in here — you can take your coat off.", "highlight": "take your coat off"},
        ],
    },
    # --- Better Call Saul S05 (High replays!) ---
    "bcs-s05-e01#578": {
        "phrase": "stumble on",
        "simpleEn": "Nobody will find or discover it by accident.",
        "zh": "没人会无意中撞见它的（注意连读：stumble on it）。",
        "variations": [
            {"scene": "Daily · 偶遇好店", "textEn": "I stumbled on a great coffee shop near my office.", "highlight": "stumbled on"},
            {"scene": "Work · 发现 Bug", "textEn": "While testing, I stumbled across a weird bug.", "highlight": "stumbled across"},
        ],
    },
    "bcs-s05-e01#548": {
        "phrase": "hang a right",
        "simpleEn": "Make a right turn, and you'll reach the main highway in four miles.",
        "zh": "向右转，开四英里就能上主高速（美式指路超地道）。",
        "variations": [
            {"scene": "Driving · 指路", "textEn": "Hang a left at the next light and you'll see the entrance.", "highlight": "Hang a left"},
            {"scene": "Walking · 找店", "textEn": "Go two blocks, hang a right, and it's right on the corner.", "highlight": "hang a right"},
        ],
    },
    "bcs-s05-e01#536": {
        "phrase": "paid in full",
        "simpleEn": "Even though only half the work got done, you're getting 100% of the payment.",
        "zh": "活只干了一半，但你们拿的是全款。",
        "variations": [
            {"scene": "Business · 结清尾款", "textEn": "Just confirming the invoice has been paid in full.", "highlight": "paid in full"},
            {"scene": "Daily · 还清", "textEn": "It feels great to finally have the car paid in full.", "highlight": "paid in full"},
        ],
    },
    "bcs-s05-e01#448": {
        "phrase": "through no fault of your own",
        "simpleEn": "Something bad happened to you even though you didn't do anything wrong.",
        "zh": "明明不是你的错，却摊上这事。",
        "variations": [
            {"scene": "Work · 安慰同事", "textEn": "The delay happened through no fault of your own.", "highlight": "through no fault of your own"},
            {"scene": "Daily · 航班取消", "textEn": "He missed the connection through no fault of his own.", "highlight": "through no fault of his own"},
        ],
    },
    "bcs-s05-e01#508": {
        "phrase": "due to popular demand",
        "simpleEn": "Because so many people wanted it or asked for it.",
        "zh": "由于太火爆/应大家强烈要求。",
        "variations": [
            {"scene": "Work · 加场/返场", "textEn": "Due to popular demand, we're adding a second session on Friday.", "highlight": "Due to popular demand"},
            {"scene": "Daily · 餐厅", "textEn": "They brought the seasonal drink back due to popular demand.", "highlight": "due to popular demand"},
        ],
    },
    # --- Desperate Housewives (Cross-show bridge for BCS S04 'in person' mark) ---
    "desperate-housewives-s01-e21#348": {
        "phrase": "in person",
        "simpleEn": "Face to face, not over the phone or by text.",
        "zh": "因为我想当面跟你聊。",
        "variations": [
            {"scene": "Work · 当面聊", "textEn": "I'd rather discuss this in person instead of over chat.", "highlight": "discuss this in person"},
            {"scene": "Daily · 道谢", "textEn": "Thanks for helping out — I wanted to thank you in person.", "highlight": "thank you in person"},
        ],
        "echoNotes": {
            "desperate-housewives-s01-e14#321": {
                "simpleEn": "They should have shown up face to face to say sorry.",
                "zh": "他们本来应该亲自登门道歉的。",
            },
            "queens-gambit-e06#574": {
                "simpleEn": "Came by just to say thank you face to face.",
                "zh": "为了当面向你道谢。",
            },
        },
    },
    # --- Peppa Pig (Replayed 5x!) ---
    "peppa-s01-e01#9": {
        "phrase": "run along",
        "simpleEn": "Go on now, head off and go play (friendly British way to send someone off).",
        "zh": "好了，你们俩去玩吧。",
        "variations": [
            {"scene": "Daily · 催人快去", "textEn": "Alright, run along — don't be late for your train.", "highlight": "run along"},
            {"scene": "Casual · 告别", "textEn": "I'd better run along before traffic gets bad.", "highlight": "run along"},
        ],
    },
    # --- More Queen's Gambit Marked Gems ---
    "queens-gambit-e03#86": {
        "phrase": "famished",
        "simpleEn": "Extremely hungry — way hungrier than just 'hungry'.",
        "zh": "我简直饿坏了。",
        "variations": [
            {"scene": "Friends · 找吃的", "textEn": "Let's grab food soon — I'm absolutely famished.", "highlight": "famished"},
            {"scene": "Daily · 下班回家", "textEn": "I skipped lunch today, so I'm famished.", "highlight": "famished"},
        ],
    },
    "queens-gambit-e03#89": {
        "phrase": "make up my mind",
        "simpleEn": "Finally make a decision when you're torn between choices.",
        "zh": "我拿不定主意 / 分不出哪一个更好。",
        "variations": [
            {"scene": "Food · 点菜纠结", "textEn": "I can't make up my mind between ramen and sushi.", "highlight": "make up my mind"},
            {"scene": "Work · 做决定", "textEn": "Take your time and let me know once you make up your mind.", "highlight": "make up your mind"},
        ],
    },
    "queens-gambit-e03#87": {
        "phrase": "show us the way",
        "simpleEn": "Lead us there so we don't get lost.",
        "zh": "酒店大堂有餐厅，能带我们过去吗？",
        "variations": [
            {"scene": "Daily · 找会议室/餐厅", "textEn": "I haven't been there yet — mind showing me the way?", "highlight": "showing me the way"},
            {"scene": "Friends · 带路", "textEn": "You know this neighborhood best, so show us the way.", "highlight": "show us the way"},
        ],
    },
    "queens-gambit-e03#209": {
        "phrase": "for that matter",
        "simpleEn": "Used to add another closely related point (like 'or even more broadly...').",
        "zh": "或者说 / 就连……也是如此。",
        "variations": [
            {"scene": "Daily · 顺带补充", "textEn": "I don't drink much coffee — or tea, for that matter.", "highlight": "for that matter"},
            {"scene": "Work · 扩大范围", "textEn": "We need to test it on Mac, and on iPhone for that matter.", "highlight": "for that matter"},
        ],
    },
    "queens-gambit-e03#119": {
        "phrase": "total expenses, so far",
        "simpleEn": "All the money we've spent up to this point.",
        "zh": "到目前为止，我们的总开销是 172.30 美元。",
        "variations": [
            {"scene": "Travel · 对账", "textEn": "That brings our total expenses so far to around 300 bucks.", "highlight": "total expenses so far"},
            {"scene": "Work · 报销", "textEn": "Let's review the travel expenses before we submit them.", "highlight": "travel expenses"},
        ],
    },
    "queens-gambit-e03#130": {
        "phrase": "recognition",
        "simpleEn": "Public praise or credit for doing something impressive.",
        "zh": "这可是全国性的认可/知名度。",
        "variations": [
            {"scene": "Work · 肯定同事", "textEn": "She finally got the recognition she deserved for that launch.", "highlight": "recognition"},
            {"scene": "Daily · 成就感", "textEn": "It feels good to get a little recognition for hard work.", "highlight": "recognition"},
        ],
    },
    "queens-gambit-e03#72": {
        "phrase": "than I imagined",
        "simpleEn": "Way better or more intense than what I had pictured in my head.",
        "zh": "比我想象的还要精彩得多。",
        "variations": [
            {"scene": "Daily · 惊喜体验", "textEn": "The hike was so much easier than I imagined.", "highlight": "than I imagined"},
            {"scene": "Work · 效果超预期", "textEn": "This turned out way cleaner than I imagined.", "highlight": "than I imagined"},
        ],
    },
    "queens-gambit-e03#92": {
        "phrase": "lead to",
        "simpleEn": "Result in or open the door to something happening next.",
        "zh": "这会不会带来去国外参赛的机会？",
        "variations": [
            {"scene": "Work · 聊机会", "textEn": "That side project ended up leading to a full-time offer.", "highlight": "leading to"},
            {"scene": "Daily · 连锁反应", "textEn": "Small daily habits usually lead to big changes.", "highlight": "lead to"},
        ],
    },
    "queens-gambit-e02#232": {
        "phrase": "the last of",
        "simpleEn": "The very final bit left before it completely runs out.",
        "zh": "这是最后一点速溶咖啡了（喝完就没了）。",
        "variations": [
            {"scene": "Home · 快喝光了", "textEn": "That's the last of the milk — we should buy more tomorrow.", "highlight": "the last of"},
            {"scene": "Daily · 最后一点", "textEn": "I just finished the last of the cookies.", "highlight": "the last of"},
        ],
    },
    "queens-gambit-e02#390": {
        "phrase": "How did you do at",
        "simpleEn": "Casual way to ask 'How did it go? Did you do well?'",
        "zh": "你那边的比赛/事情进行得怎么样？",
        "variations": [
            {"scene": "Friends · 问面试/比赛", "textEn": "Hey, how did you do at the interview yesterday?", "highlight": "how did you do at"},
            {"scene": "Sports · 问战绩", "textEn": "How did you do at your tennis match this weekend?", "highlight": "How did you do at"},
        ],
    },
    "queens-gambit-e02#447": {
        "phrase": "threw up",
        "simpleEn": "Vomited / got sick to your stomach (everyday spoken phrase).",
        "zh": "我第一次的时候还吐了。",
        "variations": [
            {"scene": "Daily · 吃坏肚子", "textEn": "I think I ate something bad — I feel like I'm gonna throw up.", "highlight": "throw up"},
            {"scene": "Travel · 晕船", "textEn": "The boat ride was so rough I almost threw up.", "highlight": "threw up"},
        ],
    },
    "queens-gambit-e02#473": {
        "phrase": "indefinitely",
        "simpleEn": "With no clear end date — could last a long time.",
        "zh": "被无限期滞留在西南部了。",
        "variations": [
            {"scene": "Work · 延期", "textEn": "The meeting has been postponed indefinitely.", "highlight": "indefinitely"},
            {"scene": "Daily · 待下去", "textEn": "We can't keep putting this off indefinitely.", "highlight": "indefinitely"},
        ],
    },
    "queens-gambit-e02#483": {
        "phrase": "Set the oven at",
        "simpleEn": "Turn the oven dial to a specific temperature.",
        "zh": "把烤箱调到 400 华氏度（约 200℃）。",
        "variations": [
            {"scene": "Home · 空调/温度", "textEn": "Can you set the AC at 24 degrees?", "highlight": "set the AC at"},
            {"scene": "Daily · 闹钟", "textEn": "I'll set my alarm for 7:30 tomorrow.", "highlight": "set my alarm for"},
        ],
    },
    "queens-gambit-e02#484": {
        "phrase": "put these on",
        "simpleEn": "Start cooking/heating food on the stove or in the oven.",
        "zh": "我不知道怎么把这些放上去热/开火。",
        "variations": [
            {"scene": "Home · 煮咖啡/烧水", "textEn": "Sit down, I'll put some coffee on.", "highlight": "put some coffee on"},
            {"scene": "Daily · 放音乐", "textEn": "Want me to put some music on while we cook?", "highlight": "put some music on"},
        ],
    },
    "queens-gambit-e02#541": {
        "phrase": "a double room for",
        "simpleEn": "Booking a two-person hotel room at a specific nightly rate.",
        "zh": "双人房每晚 22 美元。",
        "variations": [
            {"scene": "Travel · 订酒店", "textEn": "I found a nice double room for 120 dollars a night.", "highlight": "a double room for"},
            {"scene": "Travel · 退房", "textEn": "We booked a quiet room on a higher floor for two nights.", "highlight": "for two nights"},
        ],
    },
    "queens-gambit-e03#155": {
        "phrase": "best ... I've ever had",
        "simpleEn": "Warm way to say this beats every past experience.",
        "zh": "这可能是我过过最棒的圣诞节。",
        "variations": [
            {"scene": "Food · 夸好吃", "textEn": "Seriously, this might be the best ramen I've ever had.", "highlight": "best ramen I've ever had"},
            {"scene": "Travel · 夸旅行", "textEn": "This has been the best trip I've ever had.", "highlight": "best trip I've ever had"},
        ],
    },
    # --- More Shang-Chi & BCS S05 High-Replay Gems ---
    "shang-chi-e08#21": {
        "phrase": "have to do with",
        "simpleEn": "How are they connected to this whole situation?",
        "zh": "它们和这一切有什么关系？（注意连读：what do they）",
        "variations": [
            {"scene": "Work · 厘清关联", "textEn": "What does that have to do with our launch date?", "highlight": "have to do with"},
            {"scene": "Daily · 撇清关系", "textEn": "Trust me, I had nothing to do with it.", "highlight": "nothing to do with"},
        ],
    },
    "shang-chi-e10#18": {
        "phrase": "dead on",
        "simpleEn": "100% accurate — right on target.",
        "zh": "她正中靶心 / 说得一针见血。",
        "variations": [
            {"scene": "Work · 赞同判断", "textEn": "Your estimate was dead on — almost to the exact minute.", "highlight": "dead on"},
            {"scene": "Friends · 夸猜得准", "textEn": "Wait, how did you know? You're dead on.", "highlight": "dead on"},
        ],
    },
    "shang-chi-e10#33": {
        "phrase": "proves my point",
        "simpleEn": "Actually backs up the exact argument I was making.",
        "zh": "这反而更进一步印证了我的观点。",
        "variations": [
            {"scene": "Work · 讨论方案", "textEn": "That feedback just further proves my point.", "highlight": "proves my point"},
            {"scene": "Friends · 斗嘴", "textEn": "See? You being late right now proves my point!", "highlight": "proves my point"},
        ],
    },
    "shang-chi-e10#78": {
        "phrase": "ahead of you",
        "simpleEn": "Coming up in your future — still a long way to go.",
        "zh": "你们俩前路还长着呢。",
        "variations": [
            {"scene": "Work · 鼓励", "textEn": "We've got a busy week ahead of us, so get some rest.", "highlight": "ahead of us"},
            {"scene": "Friends · 祝福", "textEn": "You have an exciting year ahead of you.", "highlight": "ahead of you"},
        ],
    },
    "bcs-s05-e01#595": {
        "phrase": "compensated",
        "simpleEn": "Paid back fairly for work done or for a loss/inconvenience.",
        "zh": "当然，也已经给她补偿/赔偿了。",
        "variations": [
            {"scene": "Travel · 航班延误", "textEn": "The airline compensated us for the overnight delay.", "highlight": "compensated"},
            {"scene": "Work · 薪资", "textEn": "Make sure everyone is fairly compensated for overtime.", "highlight": "compensated"},
        ],
    },
    "bcs-s05-e01#606": {
        "phrase": "prosecuting",
        "simpleEn": "Officially charging someone in court for a crime.",
        "zh": "有人说你在起诉一个无辜的人。",
        "variations": [
            {"scene": "News · 新闻听力", "textEn": "The city decided not to prosecute the case due to lack of evidence.", "highlight": "prosecute"},
            {"scene": "Daily · 聊美剧", "textEn": "He spent ten years prosecuting financial crimes.", "highlight": "prosecuting"},
        ],
    },
    "bcs-s05-e01#563": {
        "phrase": "worth 50 of you",
        "simpleEn": "Way more capable or valuable than you — fifty times over.",
        "zh": "他一个人顶你五十个。",
        "variations": [
            {"scene": "Friends · 夸人厉害", "textEn": "Honestly, she's worth ten of us on debugging.", "highlight": "worth ten of us"},
            {"scene": "Daily · 夸物超所值", "textEn": "That little tool is worth its weight in gold.", "highlight": "worth its weight in gold"},
        ],
    },
    "bcs-s05-e01#593": {
        "phrase": "As per your suggestion",
        "simpleEn": "Following the exact idea or advice you gave earlier.",
        "zh": "按你的建议——做成一起施工事故。",
        "variations": [
            {"scene": "Work · 邮件/汇报", "textEn": "As per your suggestion, I simplified the layout.", "highlight": "As per your suggestion"},
            {"scene": "Work · 跟进", "textEn": "As per our conversation, I've updated the timeline.", "highlight": "As per our conversation"},
        ],
    },
    "bcs-s05-e01#509": {
        "phrase": "given out our last",
        "simpleEn": "Handed out the final one — we are completely out now.",
        "zh": "我们的最后一部手机已经发完了。",
        "variations": [
            {"scene": "Daily · 售罄/发完", "textEn": "Sorry, we just gave out our last free sample.", "highlight": "gave out our last"},
            {"scene": "Work · 分发资料", "textEn": "I'll give out the handouts right before we start.", "highlight": "give out"},
        ],
    },
}

OUT_PATH.write_text(json.dumps(NOTES, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"Wrote {len(NOTES)} curated speaking notes to {OUT_PATH}")
