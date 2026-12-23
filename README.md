# BETTER EMIRATES – اپلیکیشن بازاریابی اجتماعی

یک اپلیکیشن وب (Flask) برای ساخت و نشر تبلیغات Better Emirates در **Facebook**، **Instagram** و **TikTok**.

## امکانات

- ساخت تبلیغ با متن، عکس یا ویدیو (jpg, png, webp, mp4, mov, webm)
- ساخت متن حرفه‌ای برای هر شبکه در سه زبان: **دری**، **فارسی** و **English**
  - عنوان (headline)، کپشن، هشتگ، متن استوری، متن پست بلند، ایده‌های ویدیو
  - کپشن مخصوص هر شبکه (Facebook بلندتر، Instagram با ایموجی و هشتگ بیشتر، TikTok کوتاه و هوک‌محور)
- ویرایش دستی تمام متن‌ها و بازسازی آن‌ها
- مدیریت چند تبلیغ (فهرست، جستجوی دستی، حذف)
- دکمه‌ی نشر برای هر شبکه و هر زبان
- اتصال رسمی (OAuth) به Facebook Page، Instagram Business و TikTok
- داشبورد و گزارش بازدیدها (خواندن آمار از API هر شبکه)

## ورود مدیر

برای امنیت، ورود با نام کاربری و رمز عبور انجام می‌شود. هش رمز را بسازید:

```bash
python -c "from werkzeug.security import generate_password_hash as g; print(g('رمز-قوی-خود'))"
```

و مقدار را در `ADMIN_PASSWORD_HASH` بگذارید (`ADMIN_USERNAME` پیش‌فرض `admin` است). بدون این متغیر، ورود غیرفعال می‌ماند.

## انتشار آنلاین (Deploy)

این پروژه با `Dockerfile` و `render.yaml` آماده‌ی انتشار روی [Render](https://render.com) است:

1. کد را در یک مخزن GitHub خصوصی قرار دهید.
2. در Render گزینه‌ی **New → Blueprint** را بزنید و مخزن را انتخاب کنید (`render.yaml` خوانده می‌شود).
3. متغیرهای `ADMIN_PASSWORD_HASH`، `PUBLIC_BASE_URL`، کلیدهای Meta و TikTok را در داشبورد Render تنظیم کنید.
4. آدرس `https://<نام-سرویس>.onrender.com` را به‌عنوان `PUBLIC_BASE_URL` بگذارید و دوباره Deploy کنید.
5. آدرس‌های `https://PUBLIC_BASE_URL/connect/meta/callback` و `/connect/tiktok/callback` را در تنظیمات Meta و TikTok ثبت کنید.

> دیسک پایدار (`/data`) برای ذخیره‌ی پایگاه‌داده و عکس/ویدیوها لازم است و در پلن رایگان Render وجود ندارد.

## نصب و اجرا

```bash
cd better-emirates
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # سپس مقادیر را پر کنید
python app.py                      # http://127.0.0.1:5000
```

برای اجرای عمومی روی سرور:

```bash
gunicorn -w 2 -b 0.0.0.0:8000 app:app
```

> بدون تنظیم کلیدها، ساخت تبلیغ و متن‌ها کار می‌کند. فقط نشر و اتصال حساب‌ها به کلیدهای API نیاز دارند.

## راه‌اندازی اتصال شبکه‌ها

### 1) Facebook + Instagram
1. در https://developers.facebook.com یک App از نوع **Business** بسازید.
2. محصول **Facebook Login** و **Instagram Graph API** را اضافه کنید.
3. در تنظیمات Facebook Login، آدرس `https://YOUR-DOMAIN/connect/meta/callback` را به‌عنوان Valid OAuth Redirect URI ثبت کنید.
4. `META_APP_ID` و `META_APP_SECRET` را در `.env` بگذارید.
5. مجوزهای `pages_manage_posts`، `pages_read_engagement`، `instagram_basic` و `instagram_content_publish` برای نشر در صفحات و حساب‌های دیگران نیاز به **App Review** دارند. برای صفحات و حساب‌های خودتان می‌توانید در حالت Development با نقش Admin/Tester کار کنید.
6. حساب Instagram باید از نوع **Business یا Creator** باشد و به یک صفحه‌ی Facebook وصل باشد.

### 2) TikTok
1. در https://developers.tiktok.com یک App بسازید و محصول **Content Posting API** و **Login Kit** را فعال کنید.
2. Redirect URI را `https://YOUR-DOMAIN/connect/tiktok/callback` تنظیم کنید.
3. `TIKTOK_CLIENT_KEY` و `TIKTOK_CLIENT_SECRET` را در `.env` بگذارید.
4. تا زمانی که TikTok برنامه را تأیید نکرده، نشر فقط به‌صورت خصوصی انجام می‌شود (`TIKTOK_PRIVACY_LEVEL=SELF_ONLY`).
5. TikTok و Instagram فایل را از یک آدرس عمومی https می‌گیرند؛ `PUBLIC_BASE_URL` را روی دامنه‌ی واقعی بگذارید و دامنه را در تنظیمات TikTok تأیید کنید.

## ساختار پروژه

```
app.py                       # مسیرها، پایگاه‌داده (SQLite)، OAuth و نشر
services/copy_generator.py   # تولید متن‌ها (قالب‌ها + Claude اختیاری)
services/social.py           # API رسمی Facebook/Instagram/TikTok
templates/                   # صفحات HTML (فارسی/دری، RTL)
static/style.css             # طراحی: آبی تیره، طلایی، سفید
uploads/                     # عکس و ویدیوهای تبلیغات
better_emirates.db           # پایگاه‌داده (ساخته می‌شود)
```

## نکات امنیتی

- `SECRET_KEY` را حتماً تغییر دهید.
- توکن‌های دسترسی در پایگاه‌داده ذخیره می‌شوند؛ فایل `better_emirates.db` را خصوصی نگه دارید.
- این برنامه یک ورود کاربری ندارد؛ قبل از عمومی کردن، آن را پشت احراز هویت (مثلاً Basic Auth یا Nginx) قرار دهید.
- نشر خودکار فقط از طریق API رسمی و با اجازه‌ی صاحب حساب انجام می‌شود.

## محدودیت‌ها

- آمار بازدید به مجوزها و نوع پست بستگی دارد؛ بعضی شاخص‌ها ممکن است برای همه‌ی پست‌ها در دسترس نباشد.
- نشر زمان‌بندی‌شده (Scheduling) در نسخه‌ی فعلی وجود ندارد.
