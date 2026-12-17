# مسجّل الدورات (Course Recorder)

نظام يسجّل الدورات المباشرة (Zoom وWebex) وفيديوهات المواقع **لوحده**: تعطيه الموعد والرابط، فيدخل الاجتماع، يسجّل الصورة والصوت، يوقف لما ينتهي، ويحفظ الملف. وينبهك على تيليجرام لو صارت مشكلة.

> هذي نسخة من مشروع شخصي شغّال، منشورة للاستفادة من التجربة. تشتغل على **Linux** (ومعه Mac احتياطياً). **ما تشتغل على Windows كما هي** — شوف [دليل Windows](docs/windows.ar.md).

## كيف يشتغل

| الدور | وش يسوي | الاسم في الكود |
|---|---|---|
| العقل | يجدول، يتابع، وينبّه. ما يسجّل | `course-daemon` (خدمة systemd) |
| المسجّل الأساسي | جهاز Linux: شاشة وهمية + Chromium + ffmpeg | `HelpServer`، ونوصله بـ `ssh recorder` |
| المسجّل الاحتياطي (اختياري) | Mac فيه Zoom وChrome وOBS | `mac` |
| الأرشيف (اختياري، **ولازم** لتسجيل المواقع) | NAS عن طريق SFTP | `NAS_SSH` |

العقل والمسجّل ممكن يكونون جهاز واحد.

## المتطلبات

- **العقل:** Linux، Python 3.12+، [uv](https://docs.astral.sh/uv/)، `ffmpeg`، `ssh`.
- **المسجّل:** Linux، `chromium`، `ffmpeg`، `Xvfb`، PulseAudio (`pactl`)، `curl`.
- **بوت تيليجرام** من @BotFather.

**مهم للمسجّل:**
- رقم المستخدم لازم يكون `1000` (مكتوب في `helper.py`).
- أمر المتصفح اسمه `chromium`، و`ffprobe` موجود.
- PulseAudio أو PipeWire شغّال ويوصل له من SSH (جرّب `ssh recorder pactl info`). غالباً يحتاج `loginctl enable-linger` على المسجّل.
- ادخل عليه بـ `ssh recorder` مرة بيدك عشان يحفظ بصمة الجهاز.

## التثبيت

```sh
git clone https://github.com/junkpro518/Course-Recorder-Share.git ~/Documents/Proj/Course-Recorder
cd ~/Documents/Proj/Course-Recorder
uv sync
cp .env.example .env && chmod 600 .env      # ثم عبّي القيم
```

1. أضف في `~/.ssh/config` على العقل اسم `recorder` يشير لجهاز التسجيل، بمفتاح بدون كلمة مرور.
2. جهّز سكربت فحص الاتصال (**بدونه ما يسجّل شي**):
   ```sh
   mkdir -p ~/Documents/Proj/HelpServer/scripts
   cp scripts/available.sh.example ~/Documents/Proj/HelpServer/scripts/available.sh
   chmod +x ~/Documents/Proj/HelpServer/scripts/available.sh
   ```
3. أرسل `/start` لبوتك، ثم `uv run course telegram-init` وحط الناتج في `.env`.
4. شغّل الخدمة (المسار المفترض `~/Documents/Proj/Course-Recorder`، غيّره في ملف الخدمة لو مختلف):
   ```sh
   mkdir -p ~/.config/systemd/user
   cp deploy/course-recorder.service ~/.config/systemd/user/
   systemctl --user enable --now course-recorder
   loginctl enable-linger
   ```
5. تأكد: `uv run course setup-check` (يفحص كل شي، فتجاهل بنود الماك وNAS وWebex لو ما تستخدمها)
6. **تجربة قبل أي دورة حقيقية:** ابدأ اجتماع من جوالك وشغّل `uv run course dryrun --link "…" --minutes 3`.

## الأوامر

```sh
uv run course add --name "اسم الدورة" --start 2030-01-01T18:00 --link "…"
uv run course list
uv run course cancel <id>
uv run course status
uv run course web --url "…"      # تسجيل فيديوهات موقع ورا بعض
uv run course --help
```

## إعداد الـ NAS

لازم لتسجيل المواقع (`course web`)، واختياري للدورات.

1. على المسجّل: `ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_nas_recorder -N ""` وأضف المفتاح العام في الـ NAS (صلاحية SFTP).
2. في `.env`: `NAS_SSH=user@host:port` و`NAS_DIR=/path/to/folder`.
3. اقبل بصمة الـ NAS مرة، وتأكد إن `curl -V` يذكر `sftp` (بعض التوزيعات ما تدعمه).

## تعدّل على ذوقك (`src/course_recorder/config.py`)

- `TZ`: التوقيت (الافتراضي الرياض، ومكتوب كمان في `helper.py`).
- `DESTINATIONS`: المجلدات اللي تختار منها بعد كل تسجيل.
- المهلات: متى يفتح الرابط ومتى يبدأ التسجيل.

## اختيارية

- **Mac احتياطي:** [إعداد الماك](docs/mac-setup.ar.md). بدونه، لو فشل المسجّل الأساسي ما فيه بديل.
- **تسجيل موقع يحتاج دخول:** [الدخول على المسجّل](docs/signin-helpserver.ar.md). يحتاج أداة شاشة VNC (`hs-screen`) **غير مرفقة** هنا؛ تقدر تكتب بديلها: أمرين `start --minutes N` و`stop`، ملف PID في `~/.hs-screen/pids`، ملف المتصفح `~/.local/share/hs-screen-profile`، والشاشة `:99`. بدونها الدورات تشتغل عادي.
- **بوت تذكير** (`REMINDER_MCP_URL`): خدمة خاصة غير مرفقة. تجاهلها واستخدم `course add`.
- **Claude Code:** مهارة `.claude/skills/course-recorder` تخليك تجدول بالكلام.

## الاختبارات

```sh
uv run pytest
```

## تنبيهات

- سجّل بس اللي يحق لك تسجله، والتزم بشروط المنصة وصاحب المحتوى. ولا تنشر التسجيلات.
- `.env` و`data/` و`recordings/` فيها أسرارك وروابطك: لا ترفعها.
- مواصفات كل ميزة وخطتها في `specs/`، وهي أفضل مكان تفهم منه «ليش» الكود كذا.
- لو تستخدم Claude Code: `CLAUDE.md` يطلب أداة [Spec Kit](https://github.com/github/spec-kit)؛ ثبّتها أو احذف القسم.
- ما فيه ملف ترخيص. اسأل صاحب المشروع قبل ما تعيد نشره.
