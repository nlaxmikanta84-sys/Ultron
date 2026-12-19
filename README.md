# ULTRON — tumhara personal AI voice assistant

Jarvis jaisa, par tumhare liye. Hinglish me baat karta hai, tumhe "boss" bolta hai, aur phone par app ki tarah install ho jata hai.

**Kya-kya kar sakta hai**

| # | Feature | Kaise use karein |
|---|---------|------------------|
| 1 | **Tasks** (`tasks.md`) | File me likho Ultron ko kya karna hai. Startup par wo padh leta hai. |
| 2 | **Voice** | Bada mic button dabao, bolo. Jawab bol kar milta hai. |
| 3 | **Brain** (Gemini 2.5 Flash) | Kuch bhi pucho. Chhote, friendly Hinglish jawab. |
| 4 | **Wake word** | `WAKE: ON` karo, bolo "Hey Ultron" → "Haan boss, boliye?" |
| 5 | **Tools** | Gmail, Calendar, YouTube, WhatsApp, Stocks, Weather, Morning Briefing |
| 6 | **Memory** | Bolo "yaad rakhna meri meeting Friday ko hai" → `memory.json` me save |

---

## 1. Local par chalao (laptop/PC)

**Chahiye:** Python 3.10 ya usse naya. (python.org se download karo.)

```bash
cd ultron
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Free Gemini API key lo

1. Jao **https://aistudio.google.com/apikey**
2. Google account se login karo.
3. **Create API key** dabao, key copy kar lo.

### `.env` banao

```bash
cp .env.example .env        # Windows: copy .env.example .env
```

`.env` kholo aur likho:

```
GEMINI_API_KEY=yahan_apni_key_paste_karo
```

(Key kabhi code me ya GitHub par mat daalna.)

### Run

```bash
python main.py
```

Browser me kholo: **http://localhost:8000** → **TAP TO INITIALIZE** dabao. Bas.

> Mic sirf **https** par ya **localhost** par chalta hai. Isliye phone par local network (`http://192.168...`) se mic nahi chalega. Phone ke liye neeche wala **Deploy** karo.

---

## 2. Kaise baat karein

- **Mic button:** ek baar dabao, bolo, ruk jao. Ultron khud sun kar jawab dega. Bolte waqt dobara dabao to wahin stop.
- **Type karna:** neeche wale box me likh ke Enter.
- **BRIEFING button:** weather + meetings + unread emails + stocks, ek spoken summary me.
- **Wake word:** `WAKE: ON`. "Hey Ultron" bolo. Ya seedha: "Hey Ultron, aaj ka weather batao".

Kuch examples:

- "Ultron, mere latest emails summarise karo"
- "Pehle email ka reply draft karo, bolo main kal tak bhej dunga"
- "Aaj meri meetings kya hain?" / "Kal shaam 5 baje Rahul ke saath meeting add karo"
- "Mere YouTube channel ke stats batao"
- "Mythobharat ke liye 3 viral Shorts ideas do"
- "Rahul ko WhatsApp par bolo main late aaunga" (button dikhega, tap karo)
- "Reliance ka price kya hai?" / "Apple stock?"
- "Yaad rakhna ki mujhe chai pasand hai"

### Wake word ki limits (sach batata hoon)

- Ye **browser ka speech recognition** use karta hai, isliye app **khula aur screen on** hona chahiye. Phone lock ho ya app background me ho to "Hey Ultron" nahi sunega.
- **Android Chrome / desktop Chrome** par best chalta hai. **iPhone** par wake word aur live mic kamzor hai. Wahan Settings me *"Mic ke liye Gemini STT"* ON rakho (mic button phir bhi chalega), par wake word iPhone par bharosemand nahi hai.
- Kabhi kabhi "Ultron" ko galat sun leta hai. Aisa ho to dobara bolo.

### Awaaz ki limit

Ultron ki awaaz **Gemini TTS** se aati hai. Free API key par TTS ki rate limit kaafi chhoti ho sakti hai. Limit lagne par app **apne aap browser ki awaaz** par chali jati hai, to kaam nahi rukta, bas awaaz thodi alag hogi. Limits Google badalta rehta hai: https://ai.google.dev/gemini-api/docs/rate-limits

---

## 3. Google connect karo (Gmail, Calendar, YouTube) — optional

Iske bina chat, voice, memory, stocks, weather, WhatsApp sab chalta hai. Gmail/Calendar/YouTube ke liye:

1. **https://console.cloud.google.com** → naya project banao.
2. **APIs & Services → Library** me ye 3 **Enable** karo: *Gmail API*, *Google Calendar API*, *YouTube Data API v3*.
3. **OAuth consent screen** → User type **External** → app name "ULTRON" → apna email daalo → **Test users** me apna Gmail add karo.
4. **Credentials → Create credentials → OAuth client ID** → type **Web application**.
   **Authorised redirect URIs** me daalo:
   - `http://localhost:8000/auth/callback`  (local ke liye)
   - `https://TUMHARI-SITE.onrender.com/auth/callback`  (deploy ke baad)
5. **Client ID** aur **Client secret** ko `.env` me (ya app ki Settings me) daalo.
6. App me **Settings → CONNECT GOOGLE** dabao, login karo, permissions allow karo.

Dhyan do:

- "Unverified app" ka warning aayega. Ye tumhara apna app hai, **Advanced → Go to ULTRON** dabao.
- Consent screen **Testing** mode me ho to login **7 din** baad expire hota hai (dobara Connect dabana padega). Lamba chalane ke liye consent screen ko **In production** kar do (personal use ke liye verification ki zaroorat nahi, bas warning aati rahegi).
- Ultron **email kabhi send nahi karta**, sirf **Drafts** me rakhta hai.
- **YouTube Shorts upload:** Ultron video **banata nahi**. Tum video file Settings → *Shorts Upload* se do, phir bolo "is video ko Shorts par upload karo". Ideas aur scripts wo de deta hai. Google ke naye API projects ke upload shuru me **private** lock ho sakte hain jab tak project ka audit na ho, isliye default privacy `private` hai.
- Roz Shorts ke liye: `tasks.md` me "Roz subah ek viral Shorts idea batao" likha hai, Ultron wo yaad rakhta hai. Automatic daily upload isme **nahi** hai (free hosting par scheduler nahi chalta).

---

## 4. Free me deploy karo (phone par chalane ke liye)

Pehle code **GitHub** par daalo (private repo rakho):

```bash
git init
git add .
git commit -m "ultron"
# GitHub par naya (private) repo banao, phir:
git remote add origin https://github.com/TUMHARA-NAAM/ultron.git
git push -u origin main
```

**Sirf Android phone hai to (laptop nahi):**
1. Files app me `ultron.zip` → **Extract**.
2. github.com par account banao, Chrome ⋮ → **Desktop site** ON.
3. **New repository** → naam `ultron` → **Private** → Create.
4. **Add file → Upload files** → extract kiye folder ki **root wali saari files** chuno (`main.py`, `ultron_*.py`, `requirements.txt`, `render.yaml`, `Procfile`, `tasks.md`, `README.md`, `.gitignore`) → **Commit changes**.
   (`.gitignore` aur `.env.example` hidden files hain; Files app me "Show hidden files" ON karo.)
5. Phir **Add file → Create new file**, naam me `static/x.txt` likho, kuch bhi content, **Commit**. Isse `static` folder ban jata hai.
6. `static` folder kholo → **Add file → Upload files** → `static` ki saari files chuno (`index.html`, `app.js`, `style.css`, `sw.js`, `manifest.json`, 4 `.png`) → Commit. Phir `x.txt` delete kar do.
7. `tests` folder upload karna zaroori nahi.

`.env` apne aap ignore hota hai (`.gitignore` me hai), to key upload nahi hogi.

### Option A: Render (sabse aasaan, free)

1. **https://render.com** par GitHub se sign up karo.
2. **New + → Web Service** → apna `ultron` repo chuno. (Ya **New + → Blueprint**, `render.yaml` apne aap settings bhar dega.)
3. Settings:
   - **Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python main.py`
   - **Instance type:** Free
4. **Environment Variables** me daalo:
   - `GEMINI_API_KEY` = tumhari key
   - `ULTRON_PIN` = koi bhi PIN (jaise 4829). **Zaroor daalo**, warna URL jiske paas ho wo tumhara Gmail/Calendar use kar sakta hai.
   - `PUBLIC_URL` = tumhari site ka URL (deploy ke baad pata chalega, phir daal ke save karo)
   - Google use karna ho to `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`
   - `PYTHON_VERSION` = `3.12.3`
5. **Create Web Service**. 2-3 minute me `https://ultron-xxxx.onrender.com` mil jayega.

Render free ki baatein (Render ke docs ke hisaab se):

- **15 minute** koi use na ho to service **so jati hai**; agli baar kholne par **~1 minute** lagta hai.
- Free par **file system permanent nahi hai**: restart/redeploy par `memory.json`, `settings.json`, `google_token.json` aur upload kiye videos **mit jate hain**.
  - Isliye keys **Environment Variables** me rakho (Settings panel me daali hui keys ud jayengi).
  - Google ke liye: pehle **laptop par** `localhost` se Connect karo, phir `google_token.json` me jo `refresh_token` hai usse Render me `GOOGLE_REFRESH_TOKEN` naam se daal do. Ab restart ke baad bhi login rahega.
  - Memory permanent chahiye to Railway ka volume (neeche) ya Render ki paid disk use karo.

### Option B: Railway

1. **https://railway.com** → GitHub se login → **New Project → Deploy from GitHub repo** → `ultron`.
2. **Variables** me wahi daalo (`GEMINI_API_KEY`, `ULTRON_PIN`, ...).
3. **Settings → Networking → Generate Domain** se URL milega. Wo URL `PUBLIC_URL` me daalo.
4. Start command na ho to `python main.py` set kar do.
5. Memory permanent chahiye to **Volume** add karo (mount path `/data`) aur variable `DATA_DIR=/data` daalo. Railway ke free plan me ek chhota volume milta hai.

Railway free plan me har mahine ka chhota usage credit hota hai aur service kuch der idle rahe to so jati hai. Abhi ki limits yahan dekho: https://docs.railway.com/pricing/free-plan

---

## 5. Phone par app ki tarah install karo

1. Phone ke browser me apni site kholo → PIN daalo (Settings me).
2. **Android (Chrome):** ⋮ menu → **Install app** (ya *Add to Home screen*).
3. **iPhone (Safari):** Share button → **Add to Home Screen**.
4. Home screen se **ULTRON** kholo → **TAP TO INITIALIZE** → mic permission **Allow**.

---

## 6. Settings panel (⚙)

Gemini key, awaaz ka naam (Kore, Puck, Charon, Fenrir, Zephyr... 30 voices), mic ki bhasha, Google keys, city, stock watchlist, YouTube handle, `tasks.md` editor, memory list (✕ se hata sakte ho), aur Shorts video upload.

---

## 7. Dikkat aaye to

| Problem | Hal |
|---------|-----|
| "GEMINI_API_KEY nahi mila" | `.env` me daalo ya Settings me paste karo, Save dabao |
| "PIN chahiye" | Settings me wahi PIN daalo jo server par `ULTRON_PIN` hai |
| Mic nahi chal raha | Site **https** par honi chahiye; browser me mic **Allow** karo |
| iPhone par suna nahi | Settings → "Mic ke liye Gemini STT" ON |
| Awaaz robot jaisi / alag | Gemini TTS ki limit lag gayi, 1 minute baad wapas Gemini voice |
| "Google connect nahi hai" | Section 3 follow karo; Redirect URI bilkul match honi chahiye |
| Pehla page 1 minute le raha | Render free service so rahi thi, thoda wait karo |
| 429 / quota error | Gemini free limit; thodi der baad try karo |

## 8. Safety

- API key / PIN / `.env` kisi ko mat bhejo. Agar key kahin share ho gayi ho (chat, screenshot), AI Studio me jaakar **nayi key banao aur purani delete karo**.
- Deploy karo to `ULTRON_PIN` zaroor lagao.
- Ultron email send nahi karta, sirf draft banata hai. Calendar me event tabhi add karta hai jab tum bolo.

## 9. Files

```
main.py                 server (python main.py)
ultron_*.py             backend: gemini, tools, google, memory, tasks, config
static/                 app ka UI (HUD, orb), PWA manifest, service worker, icons
tasks.md                Ultron ke kaam
memory.json             yaad ki hui baatein (apne aap banti hai)
.env.example            settings ka template
render.yaml, Procfile   deploy config
tests/                  tests (python -m unittest discover tests)
```

---

## 10. Mythobharat video factory (roz ek Short apne aap)

`ultron_factory.py` ek video banata hai: trending idea (Google Search se) -> Hindi script -> Gemini awaaz -> AI images
-> captions ke saath video -> YouTube par **unlisted** upload. Ye GitHub Actions par chalta hai (free), Render par nahi.

1. GitHub repo -> **Settings -> Secrets and variables -> Actions -> New repository secret**: `GEMINI_API_KEY`
   (upload ke liye baad me `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`; optional `PEXELS_API_KEY`).
2. Repo me `.github/workflows/daily.yml` file banao (Add file -> Create new file).
3. **Actions** tab -> **ULTRON daily short** -> **Run workflow** -> `dry_run = true` -> video **Artifacts** me download karo.
4. Video sahi lage to `dry_run = false` se ek baar upload test karo. Roz ka auto-upload chalu karne ke liye
   **Settings -> Secrets and variables -> Actions -> Variables** me `AUTO_UPLOAD` = `true` banao.

Dhyan: Google ke naye API projects ki upload ki hui videos audit tak private reh sakti hain. YouTube AI content ka
disclosure (`containsSyntheticMedia`) ye script khud lagati hai. Ek jaisi videos roz mat banwana, dekh kar publish karo.


## 11. About me note aur Spotify

- **About me:** Settings me **MERE BAARE MEIN** box me apne baare me likho. Ultron har jawab me dhyan rakhta hai.
  Render restart par ye mit sakta hai, isliye pakka rakhne ke liye Render **Environment** me `ABOUT_ME` naam ka variable banao aur wahi text value me daalo.
  Apni personal baatein public GitHub repo me mat rakho.
- **Spotify:** bolo "Arijit Singh ke gaane bajao". Ultron **Spotify kholo** button dikhata hai, tap karo aur gaana chalu karo.


## 12. Channel manager (comment reply + subscriber alert)

`ultron_channel.py` har 30 minute GitHub Actions par chalta hai (`.github/workflows/channel.yml`):
- **Naya subscriber** aaye to phone par notification (ntfy app).
- **Naye comments** ka chhota, friendly reply (comment ki hi bhasha me). Spam, links, gaali wale comments skip.
- Reply tabhi post hote hain jab GitHub repo variable `COMMENT_AUTO_REPLY` = `true` ho. Pehle dry run chalao.

Secrets: `GEMINI_API_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`, `NTFY_TOPIC`.
Comments ke liye Google dobara connect karna padta hai (nayi permission `youtube.force-ssl`).

## 13. SEO, 40-50 second Short, background music

- Har Short banne se pehle **SEO step** chalta hai: YouTube search-box ke asli suggestions dekhta hai, phir title, description, 15 tags aur 3-5 hashtags unhi searches ke hisaab se likhta hai. SEO fail ho jaye to script ka apna metadata use hota hai.
- Script **100-125 shabd** (40-50 second) ki hoti hai: pehle second mein hook, beech mein open loop, aakhir mein wapas shuruat se judta hai (loop).
- **Background music (optional):** repo mein `assets/bg.mp3` rakho. Wo awaaz ke neeche halka (12%) bajega. Sirf wahi music lagao jiska tumhe haq hai. Volume badalna ho to GitHub variable `BG_MUSIC_VOLUME` (jaise `0.08`).
- **Public upload:** GitHub → Settings → Variables → `YT_PRIVACY` = `public`. Jab tak Google audit na ho, API se upload kiye video private reh sakte hain.

## 14. Lambe videos (watch hours ke liye)

- `ultron_longform.py` 8-10 minute ka 16:9 video banata hai: 8 chapter, har chapter ke end par agla chapter dekhne ki wajah, beech mein twist, character dialogue, har beat ki 2 images, Hindi captions, thumbnail, aur description mein **YouTube chapters (timestamps)**.
- Workflow: `.github/workflows/long.yml` (Somvar, Budhvar, Shukravar dopahar 12 baje). Pehle **Run workflow** se `dry_run = true` chalao aur Artifacts se `long.mp4` aur `thumbnail.jpg` dekho.
- **Upload private hota hai** (GitHub variable `LONG_PRIVACY`, default `private`). Phone par ntfy alert aata hai, tum YouTube Studio me dekh ke **Public** dabate ho. Isse galat video public nahi jata aur API audit ki dikkat bhi nahi aati.
- Roz upload ke liye GitHub variable `LONG_AUTO_UPLOAD` = `true`.
- Sirf **public lambe videos** ka watch time 4,000 ghante me ginta hai. Shorts feed ka watch time nahi ginta.
