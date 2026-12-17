# تشغيله على Windows

> **ملاحظة صريحة:** المشروع ما جُرّب على Windows أبداً. اللي هنا مبني على قراءة الكود، مو على تجربة.

## وش اللي يمنعه يشتغل مباشرة

| المكان | السبب |
|---|---|
| `store.py` و`sequence.py` | تستخدم `fcntl` لقفل الملفات، وما هي موجودة على Windows (البرنامج ما يشتغل أصلاً) |
| `helper.py` | التسجيل بـ Xvfb + PulseAudio + `ffmpeg -f x11grab`، كلها Linux |
| `mac.py` | أوامر macOS (`osascript`، `caffeinate`، `open`) |
| `deploy/` و`course status` | يعتمدون على `systemd` |

## الطريق الأول (الأسهل): WSL2

تشغّل العقل والمسجّل داخل Ubuntu على نفس الكمبيوتر، بدون تعديل الكود.

1. `wsl --install -d Ubuntu`
2. فعّل systemd: في `/etc/wsl.conf` أضف `[boot]` ثم `systemd=true`، وأعد تشغيل WSL.
3. ثبّت: `ffmpeg chromium xvfb pulseaudio pulseaudio-utils openssh-server curl` و`uv`.
4. خل `ssh recorder` يدخل على نفس الجهاز (`HostName localhost` في `~/.ssh/config`).
5. كمّل خطوات [README](../README.md).

**انتبه لهذي:**
- الكود يفترض مستخدم المسجّل رقمه `1000` (`XDG_RUNTIME_DIR` في `helper.py`). أول مستخدم في Ubuntu غالباً كذا.
- `chromium` في Ubuntu حزمة snap وممكن تتعب في WSL. لو صار، ثبّت Chromium من مصدر ثاني وخل اسم الأمر `chromium`.
- ويندوز لا ينام وقت الدورة، وWSL لازم يبقى شغّال (ممكن يقفل لو ما فيه نافذة مفتوحة).
- أول شي جرّب `course dryrun` وتأكد إن **الصوت** متسجل.

بديل أضمن من WSL: جهاز Linux صغير أو سيرفر افتراضي، وWindows تتحكم فيه بـ SSH بس.

## الطريق الثاني: تحويل أصلي لـ Windows

يحتاج تعديل كود:

1. استبدال `fcntl.flock` بـ `msvcrt.locking` أو مكتبة `filelock`.
2. مسجّل جديد بدل `helper.py`: الأنسب **OBS** (ملف `obs.py` يتحكم فيه عن طريق WebSocket ويشتغل على Windows)، وفتح الاجتماع في Chrome مثل `webjoin.py`.
3. استبدال أوامر `mac.py` بمقابلها (منع النوم، فتح البرامج، قراءة نوافذ Zoom).
4. Task Scheduler بدل `systemd`.

نقطة البداية: `daemon.py` (دورة حياة التسجيل)، و`specs/001-course-audio-recorder/` و`specs/003-server-recording-fallback/`.
