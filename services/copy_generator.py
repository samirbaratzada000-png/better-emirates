"""Marketing copy generator for Better Emirates.

Produces platform-specific headline, caption, hashtags, story text, post text
and video ideas in Dari (دری), Farsi (فارسی) and English.

Works fully offline with built-in templates. If ANTHROPIC_API_KEY is set, the
template draft is refined by the Claude API for more natural wording; on any
failure the template draft is used.
"""
import json
import os
import re

import requests

BRAND = "Better Emirates"

LANG_NAMES = {
    "dr": "Dari (Afghan Persian, Perso-Arabic script, Afghan usage)",
    "fa": "Persian (Farsi, Iranian standard)",
    "en": "English",
}

HASHTAG_LIMITS = {"facebook": 5, "instagram": 15, "tiktok": 5}

SERVICES = {
    "flight": {
        "dr": {
            "name": "تکت طیاره",
            "hook": "سفر خود را با قیمت مناسب و خیال راحت شروع کنید!",
            "benefit": "بهترین نرخ‌های تکت طیاره را از Better Emirates بگیرید؛ رزرو سریع، مشاوره کامل و پشتیبانی تا زمان پرواز.",
            "ideas": [
                "ویدیوی ۱۵ ثانیه‌ای: مسافر بلیتش را باز می‌کند و با خوشحالی از فرودگاه بیرون می‌رود",
                "مقایسه‌ی قیمت: یک تکت ارزان Better Emirates در برابر قیمت‌های بالای بازار",
                "پشت صحنه: تیم مشاوره‌ی دفتر در حال رزرو تکت برای مشتری",
            ],
        },
        "fa": {
            "name": "بلیت هواپیما",
            "hook": "سفرتان را با قیمتی مناسب و خیال راحت آغاز کنید!",
            "benefit": "بهترین نرخ‌های بلیت هواپیما را از Better Emirates بگیرید؛ رزرو سریع، مشاوره کامل و پشتیبانی تا زمان پرواز.",
            "ideas": [
                "ویدیوی ۱۵ ثانیه‌ای: مسافر بلیتش را باز می‌کند و با لبخند به سمت گیت می‌رود",
                "مقایسه‌ی قیمت: یک بلیت ارزان در برابر قیمت‌های گران بازار",
                "پشت صحنه: تیم مشاوره در حال رزرو بلیت برای مشتری",
            ],
        },
        "en": {
            "name": "Flight tickets",
            "hook": "Start your journey at the best price!",
            "benefit": "Get the best airfare deals from Better Emirates: fast booking, full advice and support until you fly.",
            "ideas": [
                "15-second clip: a traveler opens the ticket and walks happily to the gate",
                "Price comparison: a cheap Better Emirates fare vs. inflated market prices",
                "Behind the scenes: our advisors booking a ticket for a client",
            ],
        },
    },
    "visa": {
        "dr": {
            "name": "خدمات ویزه",
            "hook": "ویزه‌تان را با اطمینان و بدون سردرگمی بگیرید!",
            "benefit": "مشاوره، آماده‌سازی مدارک و پیگیری ویزه با تیم باتجربه Better Emirates در کنار شماست.",
            "ideas": [
                "ویدیوی کوتاه: چک‌لیست مدارک ویزه در ۳۰ ثانیه",
                "شهادت مشتری: خانواده‌ای که ویزه‌شان تأیید شد",
                "آموزش: سه اشتباه رایج در درخواست ویزه و راه جلوگیری از آن",
            ],
        },
        "fa": {
            "name": "خدمات ویزا",
            "hook": "ویزایتان را با اطمینان و بدون دردسر دریافت کنید!",
            "benefit": "مشاوره، آماده‌سازی مدارک و پیگیری ویزا با تیم باتجربه Better Emirates.",
            "ideas": [
                "ویدیوی کوتاه: چک‌لیست مدارک ویزا در ۳۰ ثانیه",
                "تجربه‌ی مشتری: خانواده‌ای که ویزایشان تأیید شد",
                "آموزش: سه اشتباه رایج در درخواست ویزا و راه جلوگیری از آن",
            ],
        },
        "en": {
            "name": "Visa services",
            "hook": "Get your visa with confidence, zero stress!",
            "benefit": "Consultation, document preparation and visa follow-up by the experienced Better Emirates team.",
            "ideas": [
                "Short clip: visa document checklist in 30 seconds",
                "Client story: a family whose visa was approved",
                "Tutorial: three common visa application mistakes and how to avoid them",
            ],
        },
    },
    "tourism": {
        "dr": {
            "name": "خدمات سیاحتی",
            "hook": "سفر رویایی‌تان را با ما برنامه‌ریزی کنید!",
            "benefit": "تور، هتل و برنامه‌ی سفر مطابق بودجه و سلیقه‌ی شما؛ با Better Emirates تجربه‌ای فراموش‌نشدنی داشته باشید.",
            "ideas": [
                "تایم‌لپس: یک روز کامل از تور دبی یا استانبول",
                "معرفی مقصد: ۳ جای دیدنی که نباید از دست بدهید",
                "رقص و موسیقی محلی در یک گشت گروهی شاد",
            ],
        },
        "fa": {
            "name": "خدمات گردشگری",
            "hook": "سفر رویایی‌تان را با ما برنامه‌ریزی کنید!",
            "benefit": "تور، هتل و برنامه‌ی سفر مطابق بودجه و سلیقه‌ی شما؛ با Better Emirates تجربه‌ای فراموش‌نشدنی داشته باشید.",
            "ideas": [
                "تایم‌لپس: یک روز کامل از تور دبی یا استانبول",
                "معرفی مقصد: ۳ جاذبه‌ای که نباید از دست بدهید",
                "گشت گروهی شاد با موسیقی و فضای محلی",
            ],
        },
        "en": {
            "name": "Tourism services",
            "hook": "Plan your dream trip with us!",
            "benefit": "Tours, hotels and itineraries tailored to your budget and taste with Better Emirates.",
            "ideas": [
                "Timelapse: a full day on a Dubai or Istanbul tour",
                "Destination guide: 3 sights you should not miss",
                "Upbeat group tour with local music and atmosphere",
            ],
        },
    },
}

SERVICE_TAGS = {
    "flight": {"dr": ["#تکت_طیاره", "#سفر"], "fa": ["#بلیت_هواپیما", "#سفر"], "en": ["#FlightTickets", "#Flights"]},
    "visa": {"dr": ["#ویزا", "#خدمات_ویزه"], "fa": ["#ویزا", "#خدمات_ویزا"], "en": ["#Visa", "#VisaServices"]},
    "tourism": {"dr": ["#سیاحت", "#تور"], "fa": ["#گردشگری", "#تور"], "en": ["#Tourism", "#TravelTour"]},
}

COMMON = {
    "dr": {"cta": "همین حالا پیام بدهید یا تماس بگیرید!", "price": "قیمت", "contact": "تماس/واتساپ", "tags": ["#BetterEmirates", "#افغانستان", "#سفر"]},
    "fa": {"cta": "همین الان پیام بدهید یا تماس بگیرید!", "price": "قیمت", "contact": "تماس/واتساپ", "tags": ["#BetterEmirates", "#سفر", "#گردشگری"]},
    "en": {"cta": "Message or call us now!", "price": "Price", "contact": "Call/WhatsApp", "tags": ["#BetterEmirates", "#Travel", "#Afghanistan"]},
}


def _clean_tag(text):
    text = re.sub(r"[^\w\u0600-\u06FF]", "", text or "")
    return f"#{text}" if text else ""


def _unique(items):
    seen, out = set(), []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def build_template_copy(ad, platform, lang):
    """Build one platform/language draft from the built-in templates."""
    svc = SERVICES.get(ad.get("service"), SERVICES["flight"])[lang]
    common = COMMON[lang]
    dest = (ad.get("destination") or "").strip()
    phone = (ad.get("phone") or "").strip()
    price = (ad.get("price") or "").strip()
    body = (ad.get("base_text") or "").strip() or svc["benefit"]

    price_line = f"{common['price']}: {price}" if price else ""
    contact_line = f"{common['contact']}: {phone}" if phone else ""
    headline = f"{BRAND} | {svc['name']}" + (f" → {dest}" if dest else "")

    tags = _unique(
        SERVICE_TAGS[ad.get("service", "flight")][lang]
        + [common["tags"][0], common["tags"][1], _clean_tag(dest)]
    )
    tags = tags[: HASHTAG_LIMITS[platform]]

    if platform == "facebook":
        caption_lines = [headline, "", svc["hook"], body, "", price_line, contact_line, common["cta"], "", " ".join(tags)]
        post_text = f"{svc['hook']}\n\n{body}\n\n{svc['benefit']}"
    elif platform == "instagram":
        caption_lines = [
            f"✨ {svc['hook']}", "", body, "", price_line,
            f"📍 {dest}" if dest else "",
            f"📞 {phone}" if phone else "",
            f"👉 {common['cta']}", "", " ".join(tags),
        ]
        post_text = body
    else:  # tiktok: short, hook-first
        caption_lines = [f"{svc['hook']} {body[:120]}", " ".join(tags)]
        post_text = svc["hook"]

    caption = re.sub(r"\n{3,}", "\n\n", "\n".join(line for line in caption_lines if line is not None)).strip()
    story_text = "\n".join(x for x in [BRAND, svc["name"], dest, price_line, contact_line, common["cta"]] if x)

    return {
        "headline": headline,
        "caption": caption,
        "hashtags": tags,
        "story_text": story_text,
        "post_text": post_text,
        "video_ideas": list(svc["ideas"]),
    }


def _llm_refine(ad, platform, lang, draft):
    """Optionally refine a template draft with the Claude API. Returns dict or None."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    model = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
    prompt = (
        f"You are a professional social media copywriter for {BRAND}, a travel agency "
        f"that sells flight tickets, visa services and tourism packages (main audience: Afghanistan).\n"
        f"Write natural, persuasive, concise marketing copy for {platform} in {LANG_NAMES[lang]}.\n"
        f"Ad facts: service={ad.get('service')}, destination={ad.get('destination')}, "
        f"price={ad.get('price')}, phone={ad.get('phone')}, notes={ad.get('base_text')}\n"
        f"Draft to improve: {json.dumps(draft, ensure_ascii=False)}\n"
        "Return ONLY a JSON object with keys: headline (string), caption (string), "
        "hashtags (array of strings starting with #), story_text (string), post_text (string), "
        "video_ideas (array of exactly 3 strings). Do not invent prices or phone numbers."
    )
    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model, "max_tokens": 1200, "messages": [{"role": "user", "content": prompt}]},
            timeout=60,
        )
        resp.raise_for_status()
        text = "".join(b.get("text", "") for b in resp.json().get("content", []) if b.get("type") == "text")
        match = re.search(r"\{.*\}", text, re.S)
        data = json.loads(match.group(0)) if match else None
        if not isinstance(data, dict):
            return None
        refined = dict(draft)
        for key in ("headline", "caption", "story_text", "post_text"):
            if isinstance(data.get(key), str) and data[key].strip():
                refined[key] = data[key].strip()
        if isinstance(data.get("hashtags"), list):
            refined["hashtags"] = [h for h in data["hashtags"] if isinstance(h, str)][: HASHTAG_LIMITS[platform]]
        if isinstance(data.get("video_ideas"), list) and data["video_ideas"]:
            refined["video_ideas"] = [str(x) for x in data["video_ideas"]][:5]
        return refined
    except Exception:
        return None


def generate(ad, platform, lang):
    """Return copy for one platform and language (LLM-refined when configured)."""
    draft = build_template_copy(ad, platform, lang)
    return _llm_refine(ad, platform, lang, draft) or draft
