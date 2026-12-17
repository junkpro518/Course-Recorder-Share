# Telegram Messages Contract

All messages in simple Arabic, sent to `TELEGRAM_CHAT_ID` only. No course link in any message.

| Event | Text (template) | Buttons |
|---|---|---|
| Mac not ready | `⚠️ دورة «{name}» تبدأ {HH:MM}. الماك {problem}. {fix}` | — |
| Recovered | `✅ الماك صار جاهز. دورة «{name}» ماشية.` | — |
| Recording started | `🔴 بدأ تسجيل «{name}».` | — |
| Step failed | `❌ «{name}»: فشل {step}. {fix}` | — |
| Rejoined | `↩️ طلعت من اجتماع «{name}». دخلت من جديد من المتصفح المخفي، والتسجيل مستمر.` | — |
| Running late | photo + `⏰ «{name}» تأخرت عن موعدها، كمّلت التسجيل.` | — |
| Course ended | `🏁 المضيف أنهى «{name}». وقفت التسجيل.` | — |
| Health problem | photo + `⚠️ «{name}»: {problem}` | — |
| Unknown meeting state | photo + `❓ «{name}»: طلعت من الاجتماع وما عرفت السبب.` | `أوقف` (`stop:{id}`), `ادخل من جديد` (`rejoin:{id}`) |
| Ask stop/continue | photo + `⏱️ «{name}» صار لها {mins} دقيقة. أوقف التسجيل ولا أكمّل؟` | `أوقف` (`stop:{id}`), `كمّل` (`continue:{id}`) |
| Saved | `💾 انحفظ «{name}» ({duration}).` | — |

`{problem}` values: `ما يرد (نايم أو طافي)`, `الشاشة مقفلة`, `مو على الشاحن`, `المساحة قليلة`,
`OBS ما يستجيب`.
