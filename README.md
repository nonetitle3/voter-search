# ভোটার তালিকা সার্চ (সংস্করণ ৪ — পাসওয়ার্ডসহ)

## আপডেট
1. রিপোজিটরিতে **Add file ▸ Upload files** → জিপের সব ফাইল টেনে দিন → **Commit changes**।
2. Codespace Terminal-এ `git pull`, তারপর `pkill -f server.py`।

## অন্যদের সঙ্গে শেয়ার (পাসওয়ার্ডসহ)
দুটো আলাদা পাসওয়ার্ড (প্রতিটি কমপক্ষে ৮ অক্ষর):
- `VOTER_ADMIN_PASSWORD` — অ্যাডমিন: অনুসন্ধান + PDF আপলোড + মুছা + ব্যাকআপ + CSV
- `VOTER_VIEW_PASSWORD` — দর্শক: শুধু অনুসন্ধান (আপলোড/ব্যাকআপ/CSV নেই)

**Codespace-এ (স্থায়ীভাবে):** github.com/settings/codespaces → **New secret** → উপরের দুই নামে দুটো secret বানান, Repository access-এ আপনার রিপোজিটরি দিন। তারপর Codespace Rebuild/Restart করুন।
**অথবা শুধু এখনকার জন্য:**
```
export VOTER_ADMIN_PASSWORD='আপনার-শক্ত-পাসওয়ার্ড'
export VOTER_VIEW_PASSWORD='দর্শকদের-পাসওয়ার্ড'
python server.py --no-browser
```
তারপর Ports ট্যাবে 8765 → রাইট-ক্লিক → **Port Visibility ▸ Public**; লিংকটা ও **দর্শক পাসওয়ার্ড** ব্যক্তিদের দিন। অ্যাডমিন পাসওয়ার্ড কাউকে দেবেন না।

নিরাপত্তা:
- লগইন ছাড়া কোনো পেজ/ডেটা খোলে না; ৫ বার ভুল পাসওয়ার্ড দিলে ১০ মিনিট লক।
- পাসওয়ার্ড ছাড়া সার্ভার শুধু নিজের কম্পিউটারেই চলে (নেটওয়ার্কে খুলতে চাইলে চালুই হয় না)।
- Codespace বন্ধ থাকলে লিংকও বন্ধ। সবসময় চালু রাখতে স্থায়ী হোস্টিং লাগবে (`HOST=0.0.0.0` ও `PORT` দিয়ে চালান)।
- পাসওয়ার্ড বদলাতে/বন্ধ করতে secret বদলে Restart করুন; পুরোনো লগইন সেশন বন্ধ হয়ে যায়।

## Render-এ চালানো (স্থায়ী লিংক)
**সুপারিশ (ডেটা স্থায়ী থাকে):** repo-তে `render.yaml` আছে।
1. render.com-এ GitHub দিয়ে সাইন-আপ → **New + ▸ Blueprint** → আপনার (Private) রিপোজিটরি বেছে নিন।
2. `VOTER_ADMIN_PASSWORD` ও `VOTER_VIEW_PASSWORD` জানতে চাইলে দুটো আলাদা পাসওয়ার্ড দিন (কমপক্ষে ৮ অক্ষর) → **Apply**। (পেইড প্ল্যান + ১ GB ডিস্ক লাগে।)
3. ডিপ্লয় শেষে `https://…onrender.com` লিংকে গিয়ে অ্যাডমিন পাসওয়ার্ডে ঢুকে **PDF আপলোড** করুন, অথবা Codespace-এর ব্যাকআপ **“ব্যাকআপ ফেরত আনুন”** দিয়ে তুলুন।

**বিনামূল্যে (ডেটা স্থায়ী নয়):** New + ▸ Web Service → Free। Build: `pip install -r requirements.txt` · Start: `python server.py --no-browser` · Environment: `HOST=0.0.0.0`, `PYTHON_VERSION=3.12.7` এবং দুই পাসওয়ার্ড। ডিস্ক নেই, তাই প্রতি রিস্টার্ট/ডিপ্লয়/ঘুম ভাঙায় ডেটা মুছে যায় — প্রতিবার ব্যাকআপ ফেরত আনতে হবে।

## GitHub-এ স্থায়ী ব্যাকআপ (সুপারিশকৃত — কার্ড/Google Cloud লাগে না)
Render ফ্রি-তে রিস্টার্টে ডেটা মুছে যায়। এই ব্যবস্থায় প্রতিটি পরিবর্তনের ~২০ সেকেন্ড পর ডেটাবেস (gzip) আপনার **প্রাইভেট** GitHub রিপোজিটরিতে সেভ হয়; সার্ভার খালি ডিস্কে চালু হলে নিজে ফিরিয়ে আনে।

1. GitHub-এ **নতুন আলাদা রিপোজিটরি** বানান (যেমন `voter-backup`) — **Private** নিন, "Add a README" টিক দিন। কোডের রিপোজিটরি ব্যবহার করবেন না (না হলে প্রতি ব্যাকআপে Render নতুন করে ডিপ্লয় করবে)।
2. https://github.com/settings/personal-access-tokens/new → Repository access: **Only select repositories** → শুধু ওই রিপোজিটরি; Permissions → **Contents: Read and write**। মেয়াদের তারিখ মনে রাখুন (শেষ হলে নতুন টোকেন দিতে হবে)।
3. Render → Environment-এ দিন: `GITHUB_BACKUP_REPO` = `আপনার-ইউজার/voter-backup`, `GITHUB_BACKUP_TOKEN` = টোকেন।
4. নতুন ফাইলসহ কোড আপলোড করে Redeploy দিন।
5. `/upload` → "৪. ক্লাউড ব্যাকআপ" এ "চালু ✓" দেখুন।

নিরাপত্তা: রিপোজিটরি Public হলে সফটওয়্যার ব্যাকআপ করতে অস্বীকার করে। টোকেন কখনো কোডে/রিপোতে রাখবেন না। ঐচ্ছিক: `GITHUB_BACKUP_BRANCH`, `GITHUB_BACKUP_PATH`। GitHub ও Drive দুটোই দিলে GitHub অগ্রাধিকার পায়।

## (বিকল্প) Google Drive-এ স্থায়ী সেভ (Render ফ্রি-তে ডেটা না হারাতে)
ডেটা বদলালে সার্ভার নিজে Drive-এর একটা ফাইলে ব্যাকআপ রাখে; রিস্টার্টে ডেটা খালি পেলে সেখান থেকে ফিরিয়ে আনে। Drive-এ ফাইলটা আপনারই, শুধু একটা "রোবট অ্যাকাউন্ট"-কে সেটা এডিট করতে দেওয়া হয়।

**ক) রোবট অ্যাকাউন্ট (একবার)**
1. console.cloud.google.com → উপরে প্রজেক্ট বেছে **New Project** (যেমন `voter-search`)।
2. **APIs & Services ▸ Library** → "Google Drive API" খুঁজে **Enable**।
3. **IAM & Admin ▸ Service Accounts ▸ Create service account** → যেকোনো নাম → Create → Done।
4. বানানো অ্যাকাউন্টে ক্লিক → **Keys ▸ Add key ▸ Create new key ▸ JSON** → একটা `.json` ফাইল নামবে (এটা গোপন পাসওয়ার্ডের মতো, কাউকে দেবেন না, GitHub-এ তুলবেন না)।
5. অ্যাকাউন্টের ইমেইল (`…@…iam.gserviceaccount.com`) কপি করে রাখুন।

**খ) Drive-এ ফাইল (একবার)**
1. drive.google.com-এ নিজে একটা ছোট ফাইল আপলোড করুন, যেমন `voters-backup.db` নামে এক লাইনের টেক্সট ফাইল (ফাইলটা আপনারই বানানো হতে হবে)।
2. ফাইলে রাইট-ক্লিক → **Share** → ধাপ (ক)-৫-এর ইমেইল দিন → ভূমিকা **Editor** → Send।
3. ফাইল খুললে লিংকে `/d/` ও পরের `/`-এর মাঝের লম্বা অংশটাই **ফাইল ID**।

**গ) Render-এ (Environment ট্যাব)**
- `GDRIVE_FILE_ID` = ফাইল ID
- `GOOGLE_SERVICE_ACCOUNT_JSON` = JSON ফাইলটা নোটপ্যাডে খুলে **পুরোটা** কপি-পেস্ট
- Save → নতুন ডিপ্লয়। `/upload` পেজের নিচে "৪. Google Drive" প্যানেলে "চালু ✓" ও রোবটের ইমেইল দেখালে ঠিক আছে।

নিয়ম: ডেটা খালি থাকলে Drive-এর ব্যাকআপ কখনো মুছে/বদলানো হয় না। সব তালিকা মুছলে Drive-এ আগের ব্যাকআপ থেকে যায় (চাইলে Drive থেকে ফেরত আনা যায়)।

## পেজ
- `/` অনুসন্ধান · `/upload` PDF আপলোড ও ডেটা (শুধু অ্যাডমিন) · `/login`, `/logout`

## কমান্ড
- `python server.py` · `python import_pdfs.py` · `python import_pdfs.py --reparse`

**রিপোজিটরি Private রাখুন।**
